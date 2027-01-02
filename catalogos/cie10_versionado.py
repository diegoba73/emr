"""
Aplicación y reversión transaccional de una edición de CIE-10-ES.

Solo se versionan las diferencias: las fichas anteriores conservan PK y contenido y
únicamente cambian ``activo``; cada alta o cambio es una fila nueva. Ninguna operación
borra fichas ni escribe en tablas clínicas.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from pathlib import Path

from django.db import connection, transaction
from django.utils import timezone

from auditoria.audit_service import log_event

from .models import DiagnosticoCIE10, EdicionCIE10

CAMPOS = ('descripcion', 'categoria', 'capitulo', 'enfermedad', 'tipo_enfermedad')
LOTE = 2000
ESTADO_BASE = 'BASE'


class VersionadoCIE10Error(Exception):
    """Algo no coincide exactamente con lo esperado: no se escribe nada."""


@dataclass(frozen=True)
class EspecificacionEdicion:
    version: str
    hoja: str
    sha256: str
    total: int
    fuente_url: str
    fuente_version: str
    fuente_fecha: date
    version_base: str
    base_hoja: str
    base_sha256: str
    base_total: int
    altas: int
    salen: int
    descripcion: int
    metadatos: int


ES2026 = EspecificacionEdicion(
    version='ES2026',
    hoja='ES2026 Completa + Marcadores',
    sha256='3695159d8f9a5a77e7ecdcee29657debbee4ed74b470a6d6143e99c80a5782fc',
    total=74260,
    fuente_url=(
        'https://www.sanidad.gob.es/estadEstudios/estadisticas/normalizacion/CIE10/2026/'
        'Diagnosticos_Tabla_Referencia_CIE10ES_2026.xlsx'
    ),
    fuente_version='1.0',
    fuente_fecha=date(2025, 5, 22),
    version_base='ES2024',
    base_hoja='ES2024 Completa + Marcadores',
    base_sha256='0ee804a4dee98c5dbd41eb3b96af2b4758d7363332b5dfa0f539aedde2b07587',
    base_total=73639,
    altas=689,
    salen=68,
    descripcion=292,
    metadatos=1047,
)


@dataclass(frozen=True)
class Plan:
    """Catálogos ``{codigo: campos}`` y su diferencia, ya validados contra la especificación."""

    spec: EspecificacionEdicion
    base: dict
    nueva: dict
    altas: tuple
    salen: tuple
    descripcion: tuple
    metadatos: tuple

    @property
    def insertar(self) -> tuple:
        return self.altas + self.descripcion + self.metadatos

    @property
    def desactivar(self) -> tuple:
        return self.salen + self.descripcion + self.metadatos

    def balance(self) -> dict:
        return {
            'base': len(self.base),
            'altas': len(self.altas),
            'salen': len(self.salen),
            'cambia_descripcion': len(self.descripcion),
            'solo_metadatos': len(self.metadatos),
            'filas_nuevas': len(self.insertar),
            'filas_desactivadas': len(self.desactivar),
            'activos_final': len(self.nueva),
        }


def leer_planilla(ruta, *, sha256: str, hoja: str, total: int) -> dict:
    """Valida el hash y lee los mismos bytes validados, con el parser del cargador 2024."""
    import openpyxl

    from .management.commands.poblar_cie10 import Command as Cargador2024

    try:
        contenido = Path(ruta).read_bytes()
    except OSError as exc:
        raise VersionadoCIE10Error(f'No se puede leer {ruta}: {exc}') from exc
    obtenido = hashlib.sha256(contenido).hexdigest()
    if obtenido != sha256:
        raise VersionadoCIE10Error(
            f'SHA-256 inesperado en {ruta}: {obtenido} (se esperaba {sha256}).'
        )
    try:
        registros = Cargador2024()._parse_xlsx(openpyxl, BytesIO(contenido), hoja)
    except SystemExit as exc:
        raise VersionadoCIE10Error(str(exc)) from exc
    catalogo = {r['codigo']: tuple(r[c] for c in CAMPOS) for r in registros}
    if len(catalogo) != len(registros):
        raise VersionadoCIE10Error(f'{ruta} tiene códigos repetidos.')
    if len(catalogo) != total:
        raise VersionadoCIE10Error(
            f'{ruta} tiene {len(catalogo)} códigos finales (se esperaban {total}).'
        )
    return catalogo


def preparar_plan(spec: EspecificacionEdicion, ruta_base, ruta_nueva) -> Plan:
    base = leer_planilla(
        ruta_base, sha256=spec.base_sha256, hoja=spec.base_hoja, total=spec.base_total
    )
    nueva = leer_planilla(ruta_nueva, sha256=spec.sha256, hoja=spec.hoja, total=spec.total)
    comunes = base.keys() & nueva.keys()
    plan = Plan(
        spec=spec,
        base=base,
        nueva=nueva,
        altas=tuple(sorted(nueva.keys() - base.keys())),
        salen=tuple(sorted(base.keys() - nueva.keys())),
        # CAMPOS[0] es la descripción.
        descripcion=tuple(sorted(c for c in comunes if base[c][0] != nueva[c][0])),
        metadatos=tuple(sorted(
            c for c in comunes if base[c][0] == nueva[c][0] and base[c] != nueva[c]
        )),
    )
    for nombre in ('altas', 'salen', 'descripcion', 'metadatos'):
        obtenido, esperado = len(getattr(plan, nombre)), getattr(spec, nombre)
        if obtenido != esperado:
            raise VersionadoCIE10Error(
                f'Balance inesperado en {nombre}: {obtenido} (se esperaban {esperado}).'
            )
    return plan


def huella(catalogo: dict) -> str:
    """Hash del contenido completo, independiente del orden y del formato del archivo."""
    digest = hashlib.sha256()
    for codigo in sorted(catalogo):
        fila = json.dumps([codigo, *catalogo[codigo]], ensure_ascii=False)
        digest.update(fila.encode('utf-8') + b'\n')
    return digest.hexdigest()


def _filas_esperadas(plan: Plan, estado: str) -> dict:
    """``{(version, codigo): (campos, activo)}`` de la tabla completa en ese estado."""
    aplicada = estado == EdicionCIE10.ESTADO_APLICADA
    inactivas = set(plan.desactivar) if aplicada else set()
    filas = {
        ('', codigo): (campos, codigo not in inactivas)
        for codigo, campos in plan.base.items()
    }
    if estado != ESTADO_BASE:
        for codigo in plan.insertar:
            filas[(plan.spec.version, codigo)] = (plan.nueva[codigo], aplicada)
    return filas


def _leer_tabla() -> tuple[dict, dict]:
    filas, pks = {}, {}
    consulta = DiagnosticoCIE10.objects.order_by().values_list(
        'pk', 'version', 'codigo', 'activo', *CAMPOS
    )
    for pk, version, codigo, activo, *campos in consulta.iterator(chunk_size=LOTE):
        filas[(version, codigo)] = (tuple(campos), activo)
        pks[(version, codigo)] = pk
    return filas, pks


def _exigir_filas(plan: Plan, estado: str) -> dict:
    """Compara toda la tabla con el estado esperado y devuelve las PK."""
    esperadas = _filas_esperadas(plan, estado)
    filas, pks = _leer_tabla()
    if filas != esperadas:
        faltan = esperadas.keys() - filas.keys()
        sobran = filas.keys() - esperadas.keys()
        difieren = {k for k in esperadas.keys() & filas.keys() if esperadas[k] != filas[k]}
        muestra = ', '.join(
            f'{codigo} [{version or plan.spec.version_base}]'
            for version, codigo in sorted(faltan | sobran | difieren)[:10]
        )
        raise VersionadoCIE10Error(
            f'El catálogo no coincide con el estado {estado}: faltan {len(faltan)}, '
            f'sobran {len(sobran)}, difieren {len(difieren)}. Ejemplos: {muestra}'
        )
    return pks


def _datos_edicion(plan: Plan) -> dict:
    spec = plan.spec
    return {
        'version_base': spec.version_base,
        'fuente_url': spec.fuente_url,
        'fuente_version': spec.fuente_version,
        'fuente_fecha': spec.fuente_fecha,
        'hoja': spec.hoja,
        'archivo_sha256': spec.sha256,
        'base_sha256': spec.base_sha256,
        'huella_base': huella(plan.base),
        'huella_final': huella(plan.nueva),
        'balance': plan.balance(),
    }


def verificar(plan: Plan) -> tuple[str, EdicionCIE10 | None, dict]:
    """Estado actual comprobado fila por fila. Solo lee; cualquier desvío es un error."""
    ediciones = list(EdicionCIE10.objects.all())
    if not ediciones:
        return ESTADO_BASE, None, _exigir_filas(plan, ESTADO_BASE)
    if len(ediciones) != 1 or ediciones[0].version != plan.spec.version:
        raise VersionadoCIE10Error(
            'Hay otras ediciones registradas: '
            + ', '.join(sorted(e.version for e in ediciones))
        )
    edicion = ediciones[0]
    distintos = [c for c, v in _datos_edicion(plan).items() if getattr(edicion, c) != v]
    if distintos:
        raise VersionadoCIE10Error(
            f'El registro de {edicion.version} no coincide en: {", ".join(distintos)}.'
        )
    return edicion.estado, edicion, _exigir_filas(plan, edicion.estado)


def _bloquear_catalogo() -> None:
    """
    Serializa comandos y escrituras del catálogo; las lecturas siguen.

    Tampoco frena a los registros clínicos: el ``FOR KEY SHARE`` de sus FK es
    compatible con este bloqueo y con el cambio de ``activo``.
    """
    if connection.vendor != 'postgresql':
        return
    tablas = ', '.join(
        connection.ops.quote_name(m._meta.db_table) for m in (DiagnosticoCIE10, EdicionCIE10)
    )
    with connection.cursor() as cursor:
        cursor.execute(f'LOCK TABLE {tablas} IN SHARE ROW EXCLUSIVE MODE')


def _cambiar_activo(version: str, codigos: tuple, activo: bool) -> None:
    # ``_base_manager`` evita a propósito la protección de ``DiagnosticoCIE10.objects``.
    cambiadas = 0
    for i in range(0, len(codigos), LOTE):
        cambiadas += DiagnosticoCIE10._base_manager.filter(
            version=version, codigo__in=codigos[i:i + LOTE], activo=not activo
        ).update(activo=activo)
    if cambiadas != len(codigos):
        raise VersionadoCIE10Error(
            f'Se esperaba cambiar {len(codigos)} fichas y cambiaron {cambiadas}.'
        )


def _cerrar(plan: Plan, edicion: EdicionCIE10, accion: str, pks_antes: dict) -> None:
    """Registra la operación y vuelve a comprobar la tabla completa antes del commit."""
    ahora = timezone.now()
    edicion.historial = [*edicion.historial, {'accion': accion, 'fecha': ahora.isoformat()}]
    if edicion.estado == EdicionCIE10.ESTADO_APLICADA:
        edicion.aplicada_en = ahora
    else:
        edicion.revertida_en = ahora
    edicion.save()
    pks = _exigir_filas(plan, edicion.estado)
    if any(pks.get(clave) != pk for clave, pk in pks_antes.items()):
        raise VersionadoCIE10Error('Cambió la PK de una ficha existente.')
    log_event(
        action='UPDATE',
        entity=edicion,
        module='catalogos',
        metadata={
            'accion': accion,
            'edicion': edicion.version,
            'archivo_sha256': edicion.archivo_sha256,
            'balance': edicion.balance,
        },
    )


@transaction.atomic
def aplicar(plan: Plan) -> bool:
    """Aplica o reaplica la edición. ``False`` si ya estaba aplicada."""
    _bloquear_catalogo()
    estado, edicion, pks = verificar(plan)
    if estado == EdicionCIE10.ESTADO_APLICADA:
        return False
    # Primero se desactiva: la unicidad por código activo se controla en cada sentencia.
    _cambiar_activo('', plan.desactivar, False)
    if edicion is None:
        DiagnosticoCIE10._base_manager.bulk_create(
            [
                DiagnosticoCIE10(
                    codigo=codigo,
                    version=plan.spec.version,
                    activo=True,
                    **dict(zip(CAMPOS, plan.nueva[codigo])),
                )
                for codigo in plan.insertar
            ],
            batch_size=LOTE,
        )
        edicion = EdicionCIE10(version=plan.spec.version, **_datos_edicion(plan))
        accion = 'APLICAR'
    else:
        _cambiar_activo(plan.spec.version, plan.insertar, True)
        accion = 'REAPLICAR'
    edicion.estado = EdicionCIE10.ESTADO_APLICADA
    _cerrar(plan, edicion, accion, pks)
    return True


@transaction.atomic
def revertir(plan: Plan) -> bool:
    """
    Vuelve a ofrecer la edición base. ``False`` si ya estaba revertida.

    Las fichas nuevas quedan inactivas, no se borran: los registros que ya las usan
    conservan su FK.
    """
    _bloquear_catalogo()
    estado, edicion, pks = verificar(plan)
    if estado == ESTADO_BASE:
        raise VersionadoCIE10Error(f'{plan.spec.version} nunca se aplicó: no hay qué revertir.')
    if estado == EdicionCIE10.ESTADO_REVERTIDA:
        return False
    _cambiar_activo(plan.spec.version, plan.insertar, False)
    _cambiar_activo('', plan.desactivar, True)
    edicion.estado = EdicionCIE10.ESTADO_REVERTIDA
    _cerrar(plan, edicion, 'REVERTIR', pks)
    return True
