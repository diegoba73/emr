"""TURNOS-M09a2b1: protección del vínculo dinero ↔ prestación al operar agenda.

Módulo de solo lectura y verificación (no mueve dinero, no crea cuentas, no autoriza
nada: nunca sustituye la autorización de la caja). Lo usan la agenda (API y admin),
recepción y estudios ANTES de alterar un turno.

Compromiso financiero de un turno (se busca en TODA su cadena, nunca solo el primer
antecesor ni truncando):
- Cadena: componente conexo del turno por ``HistorialReprogramacionTurno`` (antecesores
  y sucesores de consulta) más el historial real de SU sesión
  (``HistorialTurnoSesionActividad`` + ``SesionActividad.turno``). Nunca se recorren otras
  sesiones de la misma orden ni el espejo ``EstudioComplementario.turno``.
- Dinero: ``PagoReservaTurno`` PAGADO, ``RetencionTurnoCBU`` CONFIRMADA, cualquier
  ``MovimientoCaja`` o ``CobroPrestacionCaja`` de la cadena, o una ``CuentaPrestacionCaja``
  del turno raíz o de la sesión con condiciones pactadas (valor fijado o garantía).
- Coherencia: ramas, ciclos, un turno en dos sesiones, cuentas contradictorias o una
  cadena que supera el límite técnico se detectan ANTES de alterar vínculos. Con dinero
  (o sin poder descartarlo) → rechazo ``inconsistencia``; sin dinero → sin cambios de
  comportamiento.

Sin compromiso: nada cambia (reasignaciones y prestaciones legítimas siguen igual).
Mensajes aptos para el usuario: sin importes, datos personales ni detalles técnicos.
Cerrojos (los toma el llamador): estudio → sesión → turno → paciente → médico →
recurso → cuenta. ``bloquear_previos`` toma estudio → sesión antes del turno.
"""
from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Q

LIMITE_CADENA = 500  # por turno; superarlo rechaza (nunca se trunca)

MSG_PAGO_APP = (
    'Este turno tiene un pago registrado desde la app: no se puede pasar a otro paciente '
    'ni a otro profesional. Comunicate con administración.'
)
MSG_COBERTURA_APP = (
    'Este turno tiene un pago registrado desde la app: la cobertura '
    'no se puede cambiar. Comunicate con administración.'
)
MSG = {
    'pago_app': MSG_PAGO_APP,
    'cobertura_app': MSG_COBERTURA_APP,
    'compromiso': (
        'Este turno tiene un pago o una cuenta de caja asociada: no se puede cambiar el '
        'paciente, el profesional, el horario, la sede, la cobertura, el origen ni el estado '
        'por edición directa. Usá las acciones del turno o comunicate con administración.'
    ),
    'recurso': (
        'El horario elegido no corresponde al mismo tipo de prestación, a un recurso '
        'habilitado o a la sede acordada para el cobro. Elegí otro horario.'
    ),
    'recurso_en_uso': (
        'Este recurso tiene turnos con pagos o cuentas de caja: no se puede cambiar su sede '
        'ni su tipo, ni eliminarlo. Podés darlo de baja.'
    ),
    'historial': (
        'Este turno pertenece a una cadena con pagos o cuentas de caja: su historial no se '
        'modifica manualmente.'
    ),
    'inconsistencia': (
        'El historial de este turno necesita revisión antes de modificarlo. '
        'Comunicate con administración.'
    ),
}


class CompromisoAgendaError(Exception):
    """Rechazo con mensaje apto para el usuario y el campo afectado (si aplica)."""

    def __init__(self, code: str = 'inconsistencia', campo: str | None = None):
        self.code = code if code in MSG else 'inconsistencia'
        self.message = MSG[self.code]
        self.campo = campo
        super().__init__(self.message)


class _Incoherente(Exception):
    pass


@dataclass(frozen=True)
class Compromiso:
    turnos: frozenset
    sesiones: frozenset
    app: bool  # pago PAGADO o retención CBU confirmada en la cadena
    ventanilla: bool  # cuenta pactada, cobro o asiento de caja en la cadena
    cuenta: tuple | None  # (medico_id, paciente_id, sede, modalidad) de la cuenta pactada
    identidad: tuple | None = None  # (medico_id, paciente_id) del pago/retención originales
    tipo_estudio: int | None = None  # práctica de la sesión (si la cadena es de estudio)


# ------------------------------------------------------------------ cerrojos

def _entero(valor) -> int | None:
    if isinstance(valor, bool):
        return None
    try:
        valor = int(valor)
    except (TypeError, ValueError):
        return None
    return valor if valor > 0 else None


def bloquear_previos(turno_id) -> None:
    """Estudio → sesión del turno (si es de una sesión), antes del cerrojo del turno."""
    from estudios.models import EstudioComplementario, SesionActividad

    from .retenciones import bloquear_fila

    tid = _entero(turno_id)
    if tid is None:
        return
    fila = SesionActividad.objects.filter(turno_id=tid).values('pk', 'estudio_id').order_by('pk').first()
    if fila is None:
        return
    bloquear_fila(EstudioComplementario, fila['estudio_id'])
    bloquear_fila(SesionActividad, fila['pk'])


def bloquear_turno(turno_id) -> None:
    """Estudio → sesión → turno (orden global)."""
    from turnos.models import Turno

    from .retenciones import bloquear_fila

    tid = _entero(turno_id)
    if tid is None:
        return
    bloquear_previos(tid)
    bloquear_fila(Turno, tid)


# ------------------------------------------------------------------ cadena

def _componente(iniciales, limite: int):
    """Turnos conectados (consulta en ambos sentidos + historial de su sesión).

    Devuelve (turnos, sesiones, coherente, info). Supera el límite → ``_Incoherente``.
    """
    from estudios.models import HistorialTurnoSesionActividad as HS, SesionActividad
    from turnos.models import HistorialReprogramacionTurno as H

    ids = {i for i in iniciales if i}
    frontera, sesiones = set(ids), set()
    aristas: set[tuple[int, int]] = set()
    sesiones_de: dict[int, set] = {}
    info: dict[int, dict] = {}
    while frontera:
        lote = list(frontera)
        frontera = set()
        filas = H.objects.filter(Q(turno_anterior_id__in=lote) | Q(turno_nuevo_id__in=lote)).values_list(
            'pk', 'turno_anterior_id', 'turno_nuevo_id',
        )
        nuevos = set()
        for pk, ant, nue in filas:
            aristas.add((pk, ant, nue))
            nuevos.update((ant, nue))
        # Sesión del turno: la vigente y la del historial (nunca otras sesiones de la orden).
        for sid, tid in SesionActividad.objects.filter(turno_id__in=lote).values_list('pk', 'turno_id'):
            sesiones_de.setdefault(tid, set()).add(sid)
        for sid, ant, nue in HS.objects.filter(
            Q(turno_anterior_id__in=lote) | Q(turno_nuevo_id__in=lote),
        ).values_list('sesion_id', 'turno_anterior_id', 'turno_nuevo_id'):
            for t in (ant, nue):
                if t in lote:
                    sesiones_de.setdefault(t, set()).add(sid)
        sesiones_nuevas = set().union(*sesiones_de.values()) - sesiones if sesiones_de else set()
        if sesiones_nuevas:
            sesiones |= sesiones_nuevas
            lista_s = list(sesiones_nuevas)
            for pk, tid, est in SesionActividad.objects.filter(pk__in=lista_s).values_list(
                'pk', 'turno_id', 'estudio__tipo_estudio_id',
            ):
                info[pk] = {'turno': tid, 'tipo_estudio': est, 'filas': []}
                if tid:
                    nuevos.add(tid)
            for sid, ant, nue in HS.objects.filter(sesion_id__in=lista_s).values_list(
                'sesion_id', 'turno_anterior_id', 'turno_nuevo_id',
            ):
                if sid in info:
                    info[sid]['filas'].append((ant, nue))
                nuevos.update(t for t in (ant, nue) if t)
        nuevos.discard(None)
        frontera = nuevos - ids
        ids |= frontera
        if len(ids) > limite or len(aristas) > limite:
            raise _Incoherente()
    return frozenset(ids), frozenset(sesiones), _coherente(aristas, sesiones_de, info, sesiones), info


def _sesion_lineal(turno_actual, filas) -> bool:
    """Historial de una sesión = UNA cadena lineal completa que termina en su turno vigente
    (mismos criterios que ``caja_presencial._historial_sesion``)."""
    if turno_actual is None:
        return not filas  # historial sin final real
    if not filas:
        return True
    nuevos = [n for _, n in filas]
    anteriores = [a for a, _ in filas if a is not None]
    if (
        None in nuevos or len(set(nuevos)) != len(nuevos)
        or len(set(anteriores)) != len(anteriores) or turno_actual in anteriores
    ):
        return False
    previo_de = {n: a for a, n in filas}
    visto, actual, recorridas = {turno_actual}, turno_actual, 0
    while actual in previo_de:
        anterior = previo_de[actual]
        recorridas += 1
        if anterior is None:
            break  # alta inicial: primer eslabón
        if anterior in visto:
            return False  # ciclo
        visto.add(anterior)
        actual = anterior
    return recorridas == len(filas)  # filas fuera de la cadena = ciclo o secuencia ajena


def _coherente(aristas, sesiones_de, info, sesiones) -> bool:
    """Consulta: a lo sumo un anterior y un sucesor por turno y sin ciclos. Sesión: una
    sola cadena completa con final real; nunca mezcla consulta con estudio ni dos
    sesiones / un turno en dos sesiones."""
    if any(len(s) > 1 for s in sesiones_de.values()) or len(sesiones) > 1:
        return False
    if set(sesiones) != set(info):
        return False
    siguiente, previo = {}, {}
    for _, ant, nue in aristas:
        if ant == nue or ant in siguiente or nue in previo:
            return False
        siguiente[ant], previo[nue] = nue, ant
    visto = set()
    for inicio in [t for t in siguiente if t not in previo]:
        actual = inicio
        while actual is not None and actual not in visto:
            visto.add(actual)
            actual = siguiente.get(actual)
    if not all(t in visto for t in siguiente):  # lo no alcanzado desde una raíz es un ciclo
        return False
    turnos_consulta = {t for _, a, n in aristas for t in (a, n)}
    for d in info.values():
        if not _sesion_lineal(d['turno'], d['filas']):
            return False
        de_sesion = {d['turno']} | {t for par in d['filas'] for t in par if t}
        if de_sesion & turnos_consulta:
            return False  # consulta y estudio mezclados en la misma cadena
    return True


def _origenes_efectivos(lista) -> set:
    """Origen de los asientos de los turnos, resolviendo las correcciones.

    Una corrección contable (incluido ajuste sobre ajuste) hereda el circuito del asiento
    ORIGINAL al que se remonta su cadena ``corrige``: nunca cambia el canal del turno.
    """
    from .models import MovimientoCaja

    corr = MovimientoCaja.Origen.CORRECCION
    filas = {
        pk: (origen, corrige)
        for pk, origen, corrige in MovimientoCaja.objects.filter(turno_id_origen__in=lista)
        .values_list('pk', 'origen', 'corrige_id')
    }
    resultado = set()
    for pk, (origen, corrige) in list(filas.items()):
        pasos = 0
        while origen == corr:
            pasos += 1
            if corrige is None or pasos > LIMITE_CADENA:
                raise _Incoherente()  # corrección sin original resoluble
            if corrige not in filas:
                fila = MovimientoCaja.objects.filter(pk=corrige).values_list('origen', 'corrige_id').first()
                if fila is None:
                    raise _Incoherente()
                filas[corrige] = fila
            origen, corrige = filas[corrige]
        resultado.add(origen)
    return resultado


def _dinero(ids: frozenset, sesiones: frozenset, info=None) -> Compromiso | None:
    from turnos.models import Turno

    from .models import (
        CobroPrestacionCaja,
        CuentaPrestacionCaja,
        MovimientoCaja,
        PagoReservaTurno,
        RetencionTurnoCBU,
    )

    lista = list(ids)
    pagos = list(
        PagoReservaTurno.objects.filter(turno_id__in=lista, estado=PagoReservaTurno.Estado.PAGADO)
        .values_list('turno_id', 'paciente_id')
    )
    rets = list(
        RetencionTurnoCBU.objects.filter(turno_id__in=lista, estado='CONFIRMADA')
        .values_list('turno_id', 'paciente_id', 'medico_id')
    )
    origenes = _origenes_efectivos(lista)
    # El asiento de una transferencia CBU confirmada (o su backfill) es de la app: no
    # convierte al turno en presencial. Solo los asientos de caja/corrección lo hacen.
    de_app = {
        MovimientoCaja.Origen.RETENCION_CBU, MovimientoCaja.Origen.BACKFILL_M09A1,
        MovimientoCaja.Origen.DEVOLUCION_CBU,
    }
    asiento_app = bool(origenes & de_app)
    asiento_caja = bool(origenes - de_app)
    app = bool(pagos or rets or asiento_app)
    filtro = Q(turno_raiz_id__in=lista)
    if sesiones:
        filtro |= Q(sesion_id__in=list(sesiones))
    cuentas = list(
        CuentaPrestacionCaja.objects.filter(filtro).values(
            'pk', 'medico_id', 'paciente_id', 'sede', 'modalidad', 'importe_total', 'garantia_estado',
        )
    )
    con_cobros = set(
        CobroPrestacionCaja.objects.filter(cuenta_id__in=[c['pk'] for c in cuentas])
        .values_list('cuenta_id', flat=True)
    )
    pactadas = [
        c for c in cuentas
        if c['pk'] in con_cobros or c['importe_total'] is not None
        or c['garantia_estado'] != CuentaPrestacionCaja.EstadoGarantia.NO_APLICA
    ]
    asientos = asiento_caja or CobroPrestacionCaja.objects.filter(turno_id_origen__in=lista).exists()
    if not (app or pactadas or asientos):
        return None
    datos = {(c['medico_id'], c['paciente_id'], c['sede'], c['modalidad']) for c in pactadas}
    if len(datos) > 1:
        raise _Incoherente()  # dos cuentas pactadas contradictorias en la misma cadena
    # Identidad del pago de la app: la del turno ORIGINAL pagado y su retención, nunca la
    # del sucesor actual (que puede estar contradictoria). La fusión de pacientes
    # reapunta pago y turno juntos, por lo que sigue coincidiendo.
    identidades = set()
    pagados = {t for t, _ in pagos} | {t for t, _, _ in rets}
    if pagados:
        actuales = {
            pk: (m, p) for pk, m, p in Turno.objects.filter(pk__in=list(pagados))
            .values_list('pk', 'medico_id', 'paciente_id')
        }
        for t, pac in pagos:
            m, p = actuales.get(t, (None, None))
            if p is not None and p != pac:
                raise _Incoherente()
            identidades.add((m, pac))
        for t, pac, med in rets:
            m, p = actuales.get(t, (None, None))
            if (p is not None and p != pac) or (m is not None and m != med):
                raise _Incoherente()
            identidades.add((med, pac))
        if len(identidades) > 1:
            raise _Incoherente()
    identidad = next(iter(identidades)) if identidades else None
    if identidad is not None and datos:
        c = next(iter(datos))
        if (c[0], c[1]) != identidad:
            raise _Incoherente()  # pago de la app y cuenta de ventanilla de otra identidad
    tipo_estudio = next(iter(info.values()))['tipo_estudio'] if info else None
    return Compromiso(
        turnos=ids, sesiones=sesiones, app=app, ventanilla=bool(pactadas or asientos),
        cuenta=next(iter(datos)) if datos else None, identidad=identidad, tipo_estudio=tipo_estudio,
    )


def compromiso(turno_id) -> Compromiso | None:
    """Compromiso financiero del turno (o ``None``). Incoherencia con dinero → rechazo."""
    tid = _entero(turno_id)
    if tid is None:
        return None
    try:
        ids, sesiones, coherente, info = _componente([tid], LIMITE_CADENA)
        comp = _dinero(ids, sesiones, info)
    except _Incoherente:
        raise CompromisoAgendaError('inconsistencia') from None
    if comp is not None and not coherente:
        raise CompromisoAgendaError('inconsistencia')
    return comp


def tiene_compromiso(turno_id) -> bool:
    """Para decisiones automáticas (p. ej. recepción): ante la duda, protege."""
    try:
        return compromiso(turno_id) is not None
    except CompromisoAgendaError:
        return True


# ------------------------------------------------------------------ verificaciones

def _recurso(recurso_id):
    from turnos.models import Recurso

    if recurso_id is None:
        return None
    return Recurso.objects.filter(pk=recurso_id).values('ubicacion', 'tipo_recurso', 'activo').first()


def _recurso_compatible(comp: Compromiso, recurso_actual_id, recurso_nuevo_id, medico_id=None) -> bool:
    actual, nuevo = _recurso(recurso_actual_id), _recurso(recurso_nuevo_id)
    if actual is None or nuevo is None or not nuevo['activo']:
        return False
    if nuevo['tipo_recurso'] != actual['tipo_recurso']:
        return False
    if comp.ventanilla:
        sede = comp.cuenta[2] if comp.cuenta else actual['ubicacion']
        if nuevo['ubicacion'] != sede:
            return False
    if comp.tipo_estudio is not None and recurso_nuevo_id != recurso_actual_id:
        # Estudio: la sala debe estar habilitada para la práctica y el prestador debe
        # poder hacerla (lo mismo que exige la caja para operar la cuenta).
        from estudios.models import MedicoTipoEstudio, TipoEstudioSala

        if not TipoEstudioSala.objects.filter(
            tipo_estudio_id=comp.tipo_estudio, recurso_id=recurso_nuevo_id,
        ).exists():
            return False
        if medico_id is not None and not MedicoTipoEstudio.objects.filter(
            medico_id=medico_id, tipo_estudio_id=comp.tipo_estudio,
        ).exists():
            return False
    return True


def _contradice_identidad(comp: Compromiso, turno) -> bool:
    """El turno vigente no coincide con el médico/titular del pago original."""
    from turnos.models import Turno

    if comp.identidad is None or turno.estado in (Turno.Estado.CANCELADO, Turno.Estado.DISPONIBLE):
        return False
    medico, paciente = comp.identidad
    return (
        (medico is not None and turno.medico_id != medico)
        or (paciente is not None and turno.paciente_id != paciente)
    )


CAMPOS_EDICION = (
    'paciente', 'medico', 'origen', 'modalidad_cobertura', 'fecha_hora_inicio',
    'fecha_hora_fin', 'recurso', 'estado',
)


def verificar_edicion_directa(turno, cambios: dict, persistido: dict | None = None) -> Compromiso | None:
    """Edición directa (API/admin) de un turno ya bloqueado.

    ``cambios``: solo los campos que cambian (``paciente``/``medico``/``recurso`` como
    ids). Sin compromiso → no hace nada. Con compromiso: paciente, médico, origen,
    cobertura, franja y estado quedan fijos (se usan las acciones del turno); el recurso
    solo puede pasar a otro habilitado del mismo tipo y de la sede acordada.
    """
    cambios = {k: v for k, v in cambios.items() if k in CAMPOS_EDICION}
    if not cambios:
        return None
    if persistido is not None:
        # Valores releídos tras el cerrojo (la instancia en memoria puede estar mutada).
        from types import SimpleNamespace

        turno = SimpleNamespace(pk=turno.pk, **{k: persistido.get(k) for k in (
            'estado', 'paciente_id', 'medico_id', 'recurso_id',
        )})
    comp = compromiso(turno.pk)
    if comp is None:
        return None
    for campo in ('paciente', 'medico'):
        if campo in cambios:
            raise CompromisoAgendaError('pago_app' if comp.app else 'compromiso', f'{campo}_id')
    if _contradice_identidad(comp, turno):
        raise CompromisoAgendaError('inconsistencia')  # sucesor ya contradictorio: no se toca
    if 'modalidad_cobertura' in cambios:
        raise CompromisoAgendaError('cobertura_app' if comp.app else 'compromiso', 'modalidad_cobertura')
    for campo in ('origen', 'fecha_hora_inicio', 'fecha_hora_fin', 'estado'):
        if campo in cambios:
            raise CompromisoAgendaError('compromiso', campo)
    if 'recurso' in cambios and not _recurso_compatible(
        comp, turno.recurso_id, cambios['recurso'], turno.medico_id,
    ):
        raise CompromisoAgendaError('recurso', 'recurso_id')
    return comp


def verificar_reagenda(turno, *, medico_id, paciente_id, recurso_id, origen, modalidad) -> Compromiso | None:
    """Reagenda por acción de negocio (consulta o estudio) desde ``turno``.

    Con compromiso: mismo profesional y titular, mismo origen y cobertura, recurso
    destino habilitado y del mismo tipo de prestación y, si hay cuenta de ventanilla, la
    sede y el médico pactados. El dinero no se mueve: el pago de la app sigue en el turno
    original y la cuenta de ventanilla se reencuentra por la cadena.
    """
    comp = compromiso(turno.pk)
    if comp is None:
        return None
    if _contradice_identidad(comp, turno):
        raise CompromisoAgendaError('inconsistencia')  # el turno actual ya contradice el pago original
    # Se compara contra el turno vigente Y contra la identidad del pago original.
    ref_medico = comp.identidad[0] if comp.identidad and comp.identidad[0] is not None else turno.medico_id
    ref_paciente = comp.identidad[1] if comp.identidad and comp.identidad[1] is not None else turno.paciente_id
    if medico_id != turno.medico_id or medico_id != ref_medico:
        raise CompromisoAgendaError('pago_app' if comp.app else 'compromiso', 'medico_id')
    if paciente_id != turno.paciente_id or paciente_id != ref_paciente:
        raise CompromisoAgendaError('pago_app' if comp.app else 'compromiso', 'paciente_id')
    if (origen or '') != (turno.origen or '') or (modalidad or '') != (turno.modalidad_cobertura or ''):
        raise CompromisoAgendaError('compromiso', 'modalidad_cobertura')
    if comp.cuenta is not None:
        c_medico, c_paciente, _, c_modalidad = comp.cuenta
        if c_medico != medico_id or c_modalidad != (modalidad or ''):
            raise CompromisoAgendaError('compromiso', 'medico_id')
        if c_paciente != paciente_id:
            # La fusión de pacientes reapunta cuenta y turno juntos: una diferencia acá
            # es una incoherencia, nunca un traslado legítimo.
            raise CompromisoAgendaError('inconsistencia')
    if not _recurso_compatible(comp, turno.recurso_id, recurso_id, medico_id):
        raise CompromisoAgendaError('recurso', 'recurso_id')
    return comp


LOTE_BUSQUEDA = 500  # turnos por consulta al buscar vínculos (acota variables SQL y memoria)


def _con_vinculos(lote) -> set:
    """Turnos del lote con algún vínculo posible (historial, sesión, pago o asiento).

    Prefiltración conservadora: un turno sin ninguno no puede tener cadena ni dinero, así
    que no hace falta recorrer su cadena.
    """
    from estudios.models import HistorialTurnoSesionActividad as HS, SesionActividad
    from turnos.models import HistorialReprogramacionTurno as H

    from .models import (
        CobroPrestacionCaja,
        CuentaPrestacionCaja,
        MovimientoCaja,
        PagoReservaTurno,
        RetencionTurnoCBU,
    )

    lote = list(lote)
    vinc: set = set()
    for modelo, campo in (
        (H, 'turno_anterior_id'), (H, 'turno_nuevo_id'),
        (HS, 'turno_anterior_id'), (HS, 'turno_nuevo_id'),
        (SesionActividad, 'turno_id'),
        (PagoReservaTurno, 'turno_id'), (RetencionTurnoCBU, 'turno_id'),
        (MovimientoCaja, 'turno_id_origen'), (CobroPrestacionCaja, 'turno_id_origen'),
        (CuentaPrestacionCaja, 'turno_raiz_id'),
    ):
        vinc.update(modelo.objects.filter(**{f'{campo}__in': lote}).values_list(campo, flat=True))
    vinc.discard(None)
    return vinc & set(lote)


def compromiso_en_turnos(turno_ids) -> bool:
    """Algún turno del lote (p. ej. los de un recurso) está en una cadena con dinero.

    Cada cadena se evalúa POR SEPARADO (nunca se mezclan las historias de pacientes
    distintos) y TODOS los turnos del lote se procesan, en lotes acotados. Una cadena
    realmente ambigua (límite, ciclo, contradicción con dinero) protege.
    """
    ids = sorted({i for i in turno_ids if i})
    vistos: set = set()
    for i in range(0, len(ids), LOTE_BUSQUEDA):
        for t in sorted(_con_vinculos(ids[i:i + LOTE_BUSQUEDA])):
            if t in vistos:
                continue
            try:
                comp_ids, sesiones, _, info = _componente([t], LIMITE_CADENA)
                vistos |= comp_ids
                comp = _dinero(comp_ids, sesiones, info)
            except _Incoherente:
                return True  # sin poder descartarlo, protege
            if comp is not None:
                return True
    return False


def recurso_comprometido(recurso_id, *, incluir_historicos: bool = False) -> bool:
    """Turnos del recurso en cadenas con dinero.

    Por defecto, los vigentes (no cancelados ni libres): cambiar sede o tipo del recurso
    los alteraría. ``incluir_historicos`` (borrado físico, que arrastra en cascada a
    todos sus turnos): también cancelados y libres. Se recorre TODO el recurso por lotes
    paginados por pk: el volumen por sí solo no compromete a un recurso.
    """
    from turnos.models import Turno

    rid = _entero(recurso_id)
    if rid is None:
        return False
    qs = Turno.objects.filter(recurso_id=rid)
    if not incluir_historicos:
        qs = qs.exclude(estado__in=(Turno.Estado.CANCELADO, Turno.Estado.DISPONIBLE))
    ultimo = 0
    while True:
        lote = list(qs.filter(pk__gt=ultimo).order_by('pk').values_list('pk', flat=True)[:LOTE_BUSQUEDA])
        if not lote:
            return False
        if compromiso_en_turnos(lote):
            return True
        ultimo = lote[-1]


_CAMPOS_TURNO = (
    'estado', 'paciente_id', 'medico_id', 'recurso_id', 'origen', 'modalidad_cobertura',
    'fecha_hora_inicio', 'fecha_hora_fin',
)


def _id_de(valor):
    return getattr(valor, 'pk', valor)


def proteger_edicion_turno(turno_pk, data) -> dict | None:
    """Regla ÚNICA de edición directa de un turno (API, serializer y admin).

    Toma los cerrojos en orden estudio → sesión → turno → pacientes → médicos → recursos
    (varios del mismo tipo, ordenados por pk), relee el turno PERSISTIDO bajo cerrojo,
    calcula qué cambia realmente contra esa lectura y verifica. Devuelve los valores
    persistidos (o ``None`` si nada cambia). Un guardado inocuo (mismos valores, o solo
    el nombre) nunca se bloquea. Debe llamarse dentro de ``transaction.atomic()``.
    """
    from django.db import transaction

    from medicos.models import Medico
    from pacientes.models import Paciente
    from turnos.models import Recurso, Turno

    from .retenciones import bloquear_fila

    # Fuera de una transacción (p. ej. validar un formulario) no hay cerrojo que sostener.
    bloquea = transaction.get_connection().in_atomic_block
    if bloquea:
        bloquear_turno(turno_pk)
    persistido = Turno.objects.filter(pk=turno_pk).values(*_CAMPOS_TURNO).first()
    if persistido is None:
        return None
    cambios = {}
    for campo in ('paciente', 'medico', 'recurso'):
        if campo in data:
            nuevo = _id_de(data[campo])
            if nuevo != persistido[f'{campo}_id']:
                cambios[campo] = nuevo
    for campo in ('origen', 'modalidad_cobertura'):
        if campo in data and (data[campo] or '') != (persistido[campo] or ''):
            cambios[campo] = data[campo]
    for campo in ('fecha_hora_inicio', 'fecha_hora_fin', 'estado'):
        if campo in data and data[campo] != persistido[campo]:
            cambios[campo] = data[campo]
    if not cambios:
        return None
    if bloquea:
        for pid in sorted({persistido['paciente_id'], cambios.get('paciente')} - {None}):
            bloquear_fila(Paciente, pid)
        for mid in sorted({persistido['medico_id'], cambios.get('medico')} - {None}):
            bloquear_fila(Medico, mid)
        if 'recurso' in cambios:
            for rid in sorted({persistido['recurso_id'], cambios['recurso']} - {None}):
                bloquear_fila(Recurso, rid)
    from types import SimpleNamespace

    verificar_edicion_directa(SimpleNamespace(pk=turno_pk), cambios, persistido=persistido)
    return persistido


def proteger_cambio_recurso(recurso_pk, data) -> bool:
    """Sede/tipo de un recurso con turnos en cadenas con dinero no se modifican.

    Bloquea y relee el recurso (los cobros lo toman después del turno: sin inversión).
    Devuelve ``True`` si el recurso quedó bloqueado y verificado. Solo ``ubicacion`` y
    ``tipo_recurso`` realmente distintos de lo persistido se consideran cambio.
    """
    from turnos.models import Recurso

    from .retenciones import bloquear_fila

    if not any(k in data for k in ('ubicacion', 'tipo_recurso')):
        return False
    bloquear_fila(Recurso, recurso_pk)
    actual = Recurso.objects.filter(pk=recurso_pk).values('ubicacion', 'tipo_recurso').first() or {}
    if any(k in data and data[k] != actual.get(k) for k in ('ubicacion', 'tipo_recurso')):
        if recurso_comprometido(recurso_pk):
            raise CompromisoAgendaError('recurso_en_uso')
    return True


def turnos_protegidos(turno_ids) -> list[int]:
    """Subconjunto del lote con compromiso (o incoherente con dinero)."""
    return [t for t in turno_ids if tiene_compromiso(t)]
