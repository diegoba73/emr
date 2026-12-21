"""Fusión de fichas de paciente duplicadas (invariante P5).

Un operador autorizado elige la ficha que **se conserva** y la **duplicada**.
Todos los registros que apuntan a la duplicada pasan a la conservada en una
sola transacción; después la duplicada se elimina (ya sin relaciones) y queda
un evento de auditoría con los IDs movidos.

Reglas:
- Las relaciones con ``Paciente`` se recorren desde ``_meta``: si mañana se
  agrega un modelo con FK a ``Paciente``, también se mueve (y se cuenta).
- Historia clínica (1:1): si ambas fichas tienen, las consultas de la
  duplicada pasan a la HC conservada; si solo la duplicada tiene, la HC pasa
  entera.
- Afiliación / problema clínico principal: si la conservada ya tiene uno
  principal activo, los de la duplicada dejan de ser principales.
- Bloqueos (no se fusiona): misma ficha, dos cuentas de usuario, otra
  relación 1:1 en ambas, u órdenes LIMS abiertas que chocan en
  día + material (invariante O6).
- Datos demográficos: quedan los de la conservada; opcionalmente se completan
  los vacíos con los de la duplicada y se puede adoptar el DNI de la duplicada.
- Las actualizaciones usan ``QuerySet.update`` sobre ``paciente_id``: no
  disparan máquinas de estado ni cambian estados de órdenes/resultados.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from django.db import models, transaction

from .models import Paciente, PacienteAfiliacion, ProblemaClinico

# Campos demográficos que se pueden completar desde la duplicada si en la
# conservada están vacíos. No incluye DNI (opción aparte) ni auditoría.
CAMPOS_COMPLETABLES: tuple[str, ...] = (
    "nombre",
    "apellido",
    "fecha_nacimiento",
    "sexo",
    "estado_civil",
    "telefono",
    "email",
    "direccion",
    "obra_social",
    "numero_afiliado",
    "plan_obra_social",
    "familiar_nombre",
    "familiar_telefono",
    "observaciones",
    "antecedentes_personales",
    "antecedentes_familiares",
)

ESTADOS_ORDEN_BLOQUEANTES: tuple[str, ...] = ("PENDIENTE", "EN_PROCESO", "LISTO_PARA_VALIDAR")

# Relación 1:1 que se resuelve uniendo contenido (no bloquea).
_ACCESOR_HC = "historiaclinica"


class FusionPacienteError(Exception):
    """La fusión no puede hacerse; ``bloqueos`` explica por qué."""

    def __init__(self, bloqueos: list[str]):
        self.bloqueos = bloqueos
        super().__init__("; ".join(bloqueos))


@dataclass
class RelacionPaciente:
    clave: str
    etiqueta: str
    modelo: type[models.Model]
    campo: str
    uno_a_uno: bool


@dataclass
class PlanFusion:
    conservar: Paciente
    duplicado: Paciente
    conteos: dict[str, dict[str, Any]] = field(default_factory=dict)
    campos_completables: list[str] = field(default_factory=list)
    bloqueos: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)

    @property
    def puede_fusionar(self) -> bool:
        return not self.bloqueos


def relaciones_paciente() -> list[RelacionPaciente]:
    """Todas las relaciones inversas hacia ``Paciente`` (FK y 1:1)."""
    out: list[RelacionPaciente] = []
    for rel in Paciente._meta.related_objects:
        if not (rel.one_to_many or rel.one_to_one):
            continue
        modelo = rel.related_model
        out.append(
            RelacionPaciente(
                clave=modelo._meta.label_lower,
                etiqueta=str(modelo._meta.verbose_name_plural),
                modelo=modelo,
                campo=rel.field.name,
                uno_a_uno=bool(rel.one_to_one),
            )
        )
    return out


def _vacio(valor: Any) -> bool:
    return valor is None or (isinstance(valor, str) and not valor.strip())


def _campos_completables(conservar: Paciente, duplicado: Paciente) -> list[str]:
    campos = []
    for nombre in CAMPOS_COMPLETABLES:
        attr = f"{nombre}_id" if nombre == "obra_social" else nombre
        if _vacio(getattr(conservar, attr)) and not _vacio(getattr(duplicado, attr)):
            campos.append(nombre)
    return campos


def _choques_ordenes_lims(conservar_id: int, duplicado_id: int) -> list[str]:
    """Órdenes abiertas de ambos en el mismo día de toma y material (O6)."""
    from laboratorio.models import SolicitudExamen

    def _abiertas(pid: int):
        return SolicitudExamen.objects.filter(
            paciente_id=pid, estado__in=ESTADOS_ORDEN_BLOQUEANTES
        ).values("numero", "id", "fecha_programada_toma", "material_pedido")

    claves_conservar = {
        (r["fecha_programada_toma"], (r["material_pedido"] or "").strip().upper()): r
        for r in _abiertas(conservar_id)
    }
    choques = []
    for r in _abiertas(duplicado_id):
        clave = (r["fecha_programada_toma"], (r["material_pedido"] or "").strip().upper())
        otra = claves_conservar.get(clave)
        if otra is None:
            continue
        fecha = r["fecha_programada_toma"].strftime("%d/%m/%Y") if r["fecha_programada_toma"] else "sin fecha"
        material = clave[1] or "sin material"
        choques.append(
            f"Órdenes abiertas el mismo día ({fecha}, {material}): "
            f"{r['numero'] or '#' + str(r['id'])} (duplicado) y "
            f"{otra['numero'] or '#' + str(otra['id'])} (conservado). "
            "Cerrá o cancelá una antes de fusionar."
        )
    return choques


def planificar_fusion(conservar: Paciente, duplicado: Paciente) -> PlanFusion:
    """Cuenta lo que se movería y detecta bloqueos. No escribe nada."""
    plan = PlanFusion(conservar=conservar, duplicado=duplicado)
    if conservar.pk == duplicado.pk:
        plan.bloqueos.append("Elegí dos fichas distintas.")
        return plan
    if conservar.es_control_ambiental != duplicado.es_control_ambiental:
        plan.bloqueos.append("No se puede fusionar una persona con un sitio de control ambiental.")
        return plan

    for rel in relaciones_paciente():
        manager = rel.modelo._base_manager
        n_dup = manager.filter(**{rel.campo: duplicado}).count()
        n_cons = manager.filter(**{rel.campo: conservar}).count()
        if not (n_dup or n_cons):
            continue
        plan.conteos[rel.clave] = {
            "etiqueta": rel.etiqueta,
            "duplicado": n_dup,
            "conservar": n_cons,
        }
        if rel.uno_a_uno and n_dup and n_cons:
            if rel.campo == "paciente" and rel.modelo is _modelo_hc():
                plan.avisos.append(
                    "Las dos fichas tienen historia clínica: las consultas de la "
                    "duplicada se pasan a la historia clínica conservada."
                )
            else:
                plan.bloqueos.append(
                    f"Las dos fichas tienen {rel.etiqueta}: no se pueden unir automáticamente."
                )

    if conservar.user_id and duplicado.user_id:
        plan.bloqueos.append(
            "Las dos fichas tienen cuenta de usuario (app de pacientes). "
            "Desvinculá una cuenta antes de fusionar."
        )
    elif duplicado.user_id:
        plan.avisos.append("La cuenta de usuario de la duplicada pasa a la ficha conservada.")

    plan.bloqueos.extend(_choques_ordenes_lims(conservar.pk, duplicado.pk))
    plan.campos_completables = _campos_completables(conservar, duplicado)
    return plan


def _modelo_hc():
    from historias_clinicas.models import HistoriaClinica

    return HistoriaClinica


def _ids_por_relacion(duplicado: Paciente) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for rel in relaciones_paciente():
        ids = list(
            rel.modelo._base_manager.filter(**{rel.campo: duplicado})
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        if ids:
            out[rel.clave] = ids
    return out


def ejecutar_fusion(
    *,
    conservar_id: int,
    duplicado_id: int,
    actor=None,
    completar_datos: bool = True,
    usar_dni_duplicado: bool = False,
) -> dict[str, Any]:
    """Fusiona ``duplicado`` en ``conservar`` y elimina la ficha duplicada.

    Todo ocurre en una transacción: si algo falla no cambia nada.
    Lanza ``FusionPacienteError`` si hay bloqueos.
    """
    from auditoria.audit_service import log_event

    with transaction.atomic():
        pacientes = {
            p.pk: p
            for p in Paciente.objects.select_for_update().filter(pk__in=[conservar_id, duplicado_id])
        }
        if conservar_id == duplicado_id:
            raise FusionPacienteError(["Elegí dos fichas distintas."])
        if conservar_id not in pacientes or duplicado_id not in pacientes:
            raise FusionPacienteError(["Alguna de las fichas no existe."])
        conservar = pacientes[conservar_id]
        duplicado = pacientes[duplicado_id]

        plan = planificar_fusion(conservar, duplicado)
        if plan.bloqueos:
            raise FusionPacienteError(plan.bloqueos)

        movidos = _ids_por_relacion(duplicado)
        dni_duplicado = duplicado.dni

        # Un solo principal activo por paciente (constraints de BD).
        if PacienteAfiliacion.objects.filter(paciente=conservar, activo=True, es_principal=True).exists():
            PacienteAfiliacion.objects.filter(paciente=duplicado, es_principal=True).update(es_principal=False)
        if ProblemaClinico.objects.filter(paciente=conservar, estado="ACTIVO", es_principal=True).exists():
            ProblemaClinico.objects.filter(paciente=duplicado, es_principal=True).update(es_principal=False)

        # Historia clínica 1:1: unir consultas o pasar la HC entera.
        HistoriaClinica = _modelo_hc()
        hc_dup = HistoriaClinica.objects.filter(paciente=duplicado).first()
        consultas_movidas: list[int] = []
        if hc_dup is not None:
            # La PK de HistoriaClinica es el paciente: no se puede "reasignar";
            # se usa (o crea) la HC conservada y se mueven las consultas.
            from historias_clinicas.models import Consulta

            hc_cons, creada = HistoriaClinica.objects.get_or_create(paciente=conservar)
            if creada or (hc_dup.fecha_creacion and hc_dup.fecha_creacion < hc_cons.fecha_creacion):
                HistoriaClinica._base_manager.filter(pk=hc_cons.pk).update(
                    fecha_creacion=hc_dup.fecha_creacion
                )
            consultas_movidas = list(
                Consulta._base_manager.filter(historia_clinica=hc_dup).values_list("pk", flat=True)
            )
            Consulta._base_manager.filter(historia_clinica=hc_dup).update(historia_clinica=hc_cons)
            HistoriaClinica._base_manager.filter(pk=hc_dup.pk).delete()

        # Resto de relaciones: reasignar FK.
        for rel in relaciones_paciente():
            if rel.modelo is HistoriaClinica:
                continue
            rel.modelo._base_manager.filter(**{rel.campo: duplicado}).update(**{rel.campo: conservar})

        # Verificación: la duplicada no debe tener nada colgando antes de borrarla.
        restantes = [
            rel.etiqueta
            for rel in relaciones_paciente()
            if rel.modelo._base_manager.filter(**{rel.campo: duplicado}).exists()
        ]
        if restantes:
            raise FusionPacienteError(
                [f"Quedaron registros sin mover ({', '.join(restantes)}). No se fusionó nada."]
            )

        campos_completados: list[str] = []
        if completar_datos:
            for nombre in plan.campos_completables:
                attr = f"{nombre}_id" if nombre == "obra_social" else nombre
                setattr(conservar, attr, getattr(duplicado, attr))
                campos_completados.append(nombre)

        user_movido = None
        if duplicado.user_id and not conservar.user_id:
            user_movido = duplicado.user_id
            Paciente.objects.filter(pk=duplicado.pk).update(user=None)

        Paciente.objects.filter(pk=duplicado.pk).delete()

        if user_movido is not None:
            conservar.user_id = user_movido
        dni_cambiado = False
        if usar_dni_duplicado and dni_duplicado and dni_duplicado != conservar.dni:
            conservar.dni = dni_duplicado
            dni_cambiado = True
        if actor is not None and getattr(actor, "is_authenticated", False):
            conservar.modificado_por = actor
        conservar.save()

        # Auditoría: solo IDs y nombres de campos (sin PHI).
        metadata = {
            "evento": "fusion_paciente",
            "paciente_conservado_id": conservar.pk,
            "paciente_eliminado_id": duplicado_id,
            "registros_movidos": movidos,
            "consultas_hc_movidas": consultas_movidas,
            "campos_completados": campos_completados,
            "dni_reemplazado_por_el_del_duplicado": dni_cambiado,
            "cuenta_usuario_movida": user_movido is not None,
        }
        log_event(
            action="UPDATE",
            actor=actor,
            entity=conservar,
            module="pacientes.fusion",
            metadata=metadata,
        )
        log_event(
            action="DELETE",
            actor=actor,
            entity_type="pacientes.paciente",
            entity_id=duplicado_id,
            entity_repr=f"Paciente #{duplicado_id} (fusionado en #{conservar.pk})",
            module="pacientes.fusion",
            metadata=metadata,
        )

    return {
        "paciente_conservado_id": conservar.pk,
        "paciente_eliminado_id": duplicado_id,
        "registros_movidos": {k: len(v) for k, v in movidos.items()},
        "consultas_hc_movidas": len(consultas_movidas),
        "campos_completados": campos_completados,
        "dni_reemplazado": dni_cambiado,
        "cuenta_usuario_movida": user_movido is not None,
    }


def grupos_sospechosos(queryset, *, limite: int = 200) -> list[list[Paciente]]:
    """Fichas con mismo apellido + nombre (ya normalizados en mayúsculas)."""
    repetidos = (
        queryset.exclude(apellido__isnull=True)
        .exclude(apellido="")
        .exclude(nombre__isnull=True)
        .exclude(nombre="")
        .values("apellido", "nombre")
        .annotate(n=models.Count("id"))
        .filter(n__gt=1)
        .order_by("apellido", "nombre")[:limite]
    )
    grupos: list[list[Paciente]] = []
    for fila in repetidos:
        grupos.append(
            list(
                queryset.filter(apellido=fila["apellido"], nombre=fila["nombre"]).order_by("id")
            )
        )
    return grupos
