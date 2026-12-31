"""
Impresión desde la bandeja de órdenes LIMS (no muta estado).

- Listado de órdenes del día (A4 apaisado).
- Pedidos en formato papel institucional:
  - clínico: lista solo los paneles/exámenes solicitados + Observaciones + Firma/Fecha;
  - microbiología: formulario de cultivos con cruz en los pedidos (incluye Obs./Firma).
  Un pedido por orden clínica y uno por paciente para microbiología
  (todos sus cultivos de la selección en el mismo pedido); 2 pedidos por hoja A4 apaisada.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime
from io import BytesIO
from typing import Iterable

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from auditoria.audit_service import log_event
from laboratorio.informe_pdf_config import INFORME_LAB_CONFIG, LABORATORIO_STATIC
from laboratorio.models import SolicitudExamen
from laboratorio.models_microbiologia import EstudioMicrobiologia
from laboratorio.pdf_logos import draw_logo_cehta, draw_logo_icpl
from laboratorio.resena_pedido import (
    ContextoResena,
    componentes_paneles_basicos,
    construir_resena_reglas,
    examenes_que_requieren_resena,
    recortar_antecedentes,
    sugerir_resenas,
)
from laboratorio.talon_pedido_pdf import (
    CODIGO_IONOGRAMA,
    CODIGOS_CUBIERTOS_POR_IONOGRAMA,
    LINEAS_FORMULARIO_CON_PANEL,
    presentacion_eab,
    _fmt_medico,
    _fmt_paciente,
)

TIPO_LAB = "LAB_CLINICO"
TIPO_MICRO = "MICROBIOLOGIA"
MAX_ITEMS_IMPRESION = 300

# --- Formulario clínico (columna izquierda | derecha), textos tal cual el papel ---
# (etiqueta, tipo, código). tipo: "panel" | "examen" | None (sin casilla mapeada).
FORM_CLINICO_IZQ: list[tuple[str, str | None, str | None]] = [
    ("Hemograma", "panel", "PAN_HEMO"),
    ("Hemoglobina glicosilada (HbA1c)", "examen", "HBA1C"),
    ("Glucemia", "examen", "GLU"),
    ("Curva de tolerancia a la glucosa (CTOG)", "panel", "PAN_CTOG"),
    ("Uremia", "examen", "UREA"),
    ("Creatininemia", "examen", "CREATI"),
    ("Uricemia", "examen", "AU"),
    ("Calcemia", "examen", "CA"),
    ("Magnesemia", "examen", "MG"),
    ("Fosfatemia", "examen", "P"),
    ("Ferremia", "examen", "FERR"),
    ("Ionograma plasmático", "panel", "PAN_IONO"),
    ("Cloro", "examen", "CL"),
    ("Calcio iónico", "examen", "CA_ION"),
    ("Perfil lipoprotéico", "panel", "PAN_LIP"),
    ("Hepatograma", "panel", "PAN_HEP"),
    ("Proteinemia", "examen", "PROT_T"),
    ("Albuminemia", "examen", "ALB"),
    ("Coagulograma Básico", "panel", "PAN_COAG"),
    ("R.I.N.", "examen", "INR"),
    ("Eritrosedimentación", "examen", "VSG"),
    ("Proteína C reactiva ultrasensible", "examen", "PCR_US"),
    ("Amilasa", "examen", "AMIL"),
    ("Lipasa", "examen", "LIP"),
    ("GGT", "examen", "GGT"),
    ("LDH", "examen", "LDH"),
    ("Test rápido HBsAg (Hepatitis B)", "examen", "HBVAGS"),
    ("Test rápido Hepatitis C", "examen", "HCVG"),
    ("Test rápido HIV", "examen", "HIVAC"),
    ("VDRL", "examen", "VDRL"),
    ("Grupo sanguíneo", "examen", "GRUPO"),
    ("Perfil Férrico", "panel", "PAN_FERR"),
]
FORM_CLINICO_DER: list[tuple[str, str | None, str | None]] = [
    ("CPK", "examen", "CPK"),
    ("CPK-MB", "examen", "CPK_MB"),
    ("Troponina I", "examen", "TROP_I"),
    ("Mioglobina", "examen", "MIOG"),
    ("Troponina I ultrasensible", "examen", "TROP_US"),
    ("Pro-BNP", "examen", "PROBNP"),
    ("Dimero D", "examen", "DDIM"),
    ("Orina Completa", "panel", "PAN_ORI"),
    ("Clearance de creatinina", "panel", "PAN_CLEAR"),
    ("Ionograma urinario 24hs", "panel", "PAN_IONO_U24"),
    ("Ionograma urinario al azar", "panel", "PAN_IONO_U"),
    ("Proteinuria 24hs", "panel", "PAN_PROT24"),
    ("Proteinuria al azar", "examen", "PROT_U_AZ"),
    ("Microalbuminuria 24hs", "panel", "PAN_MALB24"),
    ("Microalbuminuria al azar", "panel", "PAN_MALB_AZ"),
    ("Calciuria 24hs", "panel", "PAN_CA_U24"),
    ("Magnesuria 24hs", "panel", "PAN_MG_U24"),
    ("Fosfaturia 24hs", "panel", "PAN_P_U24"),
    ("Uricuria 24hs", "panel", "PAN_AU_U24"),
    ("Urea urinaria 24hs", "panel", "PAN_UREA_U24"),
    ("Creatininuria 24hs", "panel", "PAN_CREA_U24"),
    ("Proteinograma electroforético", "panel", "PAN_ELP"),
    ("Lipoproteína A", "examen", "LPA"),
    ("PSA", "examen", "PSA"),
    ("TSH", "examen", "TSH"),
    ("T3", "examen", "T3"),
    ("T4", "examen", "T4"),
    ("T4L", "examen", "T4L"),
    ("Vitamina B12", "examen", "B12"),
    ("Vitamina D", "examen", "VITD"),
    ("EAB Arterial", "panel", "PAN_EAB_ART"),
    ("EAB Venoso", "panel", "PAN_EAB_VEN"),
    ("EAB Arterial quirófano", "panel", "PAN_EAB_Q_ART"),
    ("EAB Venoso quirófano", "panel", "PAN_EAB_Q_VEN"),
    ("Ácido láctico / Lactato", "examen", "LACT"),
]

# Si el panel está pedido, estas casillas del papel también se marcan
# (aunque el analito no figure suelto fuera del panel). Con EAB, CL/CA_ION/LACT no
# van acá: solo se marcan si están en tipos_examen (ver presentacion_eab).
_MARCAS_EXTRA_POR_PANEL: dict[str, frozenset[str]] = {
    codigo: frozenset(extras) for codigo, extras in LINEAS_FORMULARIO_CON_PANEL.items()
}

# --- Formulario microbiología: (etiqueta, códigos de TipoCultivoMicrobiologia) ---
MICRO_CULTIVO_DE = "__CULTIVO_DE__"
FORM_MICRO_IZQ: list[tuple[str, frozenset[str]]] = [
    ("Hemocultivo", frozenset({"HEMOCULTIVO"})),
    ("Cultivo Líquido pericárdico", frozenset({"LIQUIDO_PERICARDICO"})),
    ("Cultivo Líquido Mediastinal", frozenset()),
    ("Cultivo de líquido cefalorraquídeo", frozenset({"LCR"})),
    ("Cultivo de punta de catéter", frozenset({"CATETER"})),
    ("Retrocultivo", frozenset({"PUNTA_CATETER"})),
    ("Cultivo líquido pleural", frozenset({"LIQUIDO_PLEURAL"})),
    ("Cultivo de Líquido ascítico o peritoneal", frozenset({"LIQUIDO_PERITONEAL"})),
    ("Cultivo Líquido articular o sinovial", frozenset({"LIQUIDO_SINOVIAL"})),
    ("Cultivo muestras osteoarticulares", frozenset({"OSEO"})),
    ("Cultivo Aspirado Bronquial/Traqueal", frozenset({"ASPIRADO_TRAQUEAL_BRONQUIAL"})),
    ("Cultivo Lavados broncoalveolares", frozenset({"MINI_BAL"})),
    ("Cultivo Piel/Partes Blandas y Abscesos", frozenset({"PIEL_PARTES_BLANDAS", "HERIDA_ABSCESO"})),
    ("Cultivo Punción transtraqueal", frozenset()),
    ("Cultivo de:", frozenset({MICRO_CULTIVO_DE})),
]
FORM_MICRO_DER: list[tuple[str, frozenset[str]]] = [
    ("Urocultivo", frozenset({"UROCULTIVO"})),
    ("Esputo", frozenset({"ESPUTO"})),
    ("Baciloscopía de Esputo", frozenset()),
    ("Exudado de fauces", frozenset()),
    ("Exudado vaginal", frozenset({"VAGINAL", "SGB"})),
    ("Coprocultivo", frozenset({"COPROCULTIVO"})),
    ("Cultivo Hisopado Anal", frozenset({"HISOPADO_ANAL"})),
    ("Coproparasitológico", frozenset()),
    ("Antibiograma", frozenset()),
    ("Test Rápido HIV", frozenset()),
    ("Test Rápido HBsAg", frozenset()),
    ("Test Rápido COVID", frozenset()),
    ("Anticuerpos de:", frozenset()),
    ("PCR de:", frozenset()),
    ("Carga Viral de:", frozenset()),
]
_MICRO_CODIGOS_MAPEADOS = frozenset(
    c for _, cods in (*FORM_MICRO_IZQ, *FORM_MICRO_DER) for c in cods if c != MICRO_CULTIVO_DE
)


class ImpresionOrdenesError(ValueError):
    """Parámetros inválidos para impresión de órdenes."""


@dataclass
class ItemImpresion:
    tipo: str
    id: int


@dataclass
class DatosPedidoPapel:
    """Datos de cabecera comunes a ambos formularios."""

    paciente: str = ""
    dni: str = ""
    obra_social: str = ""
    afiliado: str = ""
    diagnostico: str = ""
    medico: str = ""
    fecha: str = ""
    numero: str = ""
    observaciones: str = ""
    sexo: str = ""
    edad: int | None = None
    antecedentes: str = ""
    # Solo se completa para atención de guardia (obra social / elevación).
    atencion: str = ""
    # Ruta local de firma digital del médico (si tiene ImageField cargado).
    firma_path: str | None = None


@dataclass
class PedidoClinicoPapel:
    datos: DatosPedidoPapel
    marcados: set[str] = field(default_factory=set)
    otros: list[str] = field(default_factory=list)
    # Nombres de paneles/exámenes sueltos solicitados (para el cuerpo del PDF).
    solicitados: list[str] = field(default_factory=list)
    solicitud_id: int | None = None
    resena_examenes: list[tuple[str, str]] = field(default_factory=list)
    # Texto del formulario de justificación Pro-BNP (dx + labs previos).
    justificacion_probnp: str = ""

    @property
    def incluye_probnp(self) -> bool:
        return "PROBNP" in self.marcados


@dataclass
class PedidoMicroPapel:
    datos: DatosPedidoPapel
    marcados: set[str] = field(default_factory=set)
    cultivo_de: list[str] = field(default_factory=list)
    otros: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Parseo / carga
# ---------------------------------------------------------------------------


def parsear_items(raw) -> list[ItemImpresion]:
    if not isinstance(raw, list) or not raw:
        raise ImpresionOrdenesError("Seleccioná al menos una orden para imprimir.")
    if len(raw) > MAX_ITEMS_IMPRESION:
        raise ImpresionOrdenesError(
            f"Máximo {MAX_ITEMS_IMPRESION} órdenes por impresión."
        )
    items: list[ItemImpresion] = []
    seen: set[tuple[str, int]] = set()
    for it in raw:
        if not isinstance(it, dict):
            raise ImpresionOrdenesError("Formato de órdenes inválido.")
        tipo = str(it.get("tipo") or "").strip().upper()
        if tipo not in (TIPO_LAB, TIPO_MICRO):
            raise ImpresionOrdenesError("Tipo de orden inválido.")
        try:
            pk = int(it.get("id"))
        except (TypeError, ValueError):
            raise ImpresionOrdenesError("Identificador de orden inválido.") from None
        if pk <= 0:
            raise ImpresionOrdenesError("Identificador de orden inválido.")
        key = (tipo, pk)
        if key in seen:
            continue
        seen.add(key)
        items.append(ItemImpresion(tipo=tipo, id=pk))
    return items


def _cargar_objetos(
    items: list[ItemImpresion],
) -> list[SolicitudExamen | EstudioMicrobiologia]:
    lab_ids = [i.id for i in items if i.tipo == TIPO_LAB]
    micro_ids = [i.id for i in items if i.tipo == TIPO_MICRO]
    labs = {
        s.pk: s
        for s in SolicitudExamen.objects.filter(pk__in=lab_ids)
        .select_related(
            "paciente",
            "medico_interno",
            "consulta_hc",
        )
        .prefetch_related(
            "tipos_examen",
            "paneles__tipos_examen",
            "consulta_hc__diagnosticos",
        )
    }
    micros = {
        e.pk: e
        for e in EstudioMicrobiologia.objects.filter(pk__in=micro_ids)
        .select_related(
            "paciente",
            "medico_interno",
            "tipo_cultivo",
            "tipo_muestra_micro",
            "consulta_hc",
            "solicitud__consulta_hc",
        )
        .prefetch_related("consulta_hc__diagnosticos")
    }
    out: list[SolicitudExamen | EstudioMicrobiologia] = []
    for it in items:
        obj = labs.get(it.id) if it.tipo == TIPO_LAB else micros.get(it.id)
        if obj is not None:
            out.append(obj)
    if not out:
        raise ImpresionOrdenesError("No se encontraron las órdenes seleccionadas.")
    return out


# ---------------------------------------------------------------------------
# Helpers de datos
# ---------------------------------------------------------------------------


def _fecha_corta(dt: datetime | date | None) -> str:
    if dt is None:
        return ""
    if isinstance(dt, datetime):
        dt = timezone.localtime(dt).date() if timezone.is_aware(dt) else dt.date()
    return dt.strftime("%d/%m/%Y")


def _fecha_extraccion_estudio(estudio: EstudioMicrobiologia) -> datetime | date | None:
    """Fecha de extracción/toma para un estudio micro (no la de creación del pedido)."""
    from laboratorio.orden_cabecera import fecha_extraccion_dt

    muestra = getattr(estudio, "muestra", None)
    if muestra is not None and getattr(muestra, "fecha_toma", None):
        return muestra.fecha_toma
    if getattr(estudio, "fecha_inicio", None):
        return estudio.fecha_inicio
    prog = getattr(estudio, "fecha_programada_toma", None)
    if prog:
        return prog
    sol = getattr(estudio, "solicitud", None)
    if sol is not None:
        return fecha_extraccion_dt(sol)
    return None


def _atencion_para_impresion(obj) -> str:
    """
    Texto de atención para el pedido papel.

    Solo se imprime cuando el pedido es de GUARDIA (necesario al elevar a obra social).
    """
    from laboratorio.origen_solicitud import GUARDIA, _consulta_es_guardia

    origen = (getattr(obj, "origen_solicitud", None) or "").strip()
    if origen == GUARDIA:
        return "GUARDIA"

    sol = getattr(obj, "solicitud", None)
    if sol is not None:
        origen_sol = (getattr(sol, "origen_solicitud", None) or "").strip()
        if origen_sol == GUARDIA:
            return "GUARDIA"

    consulta = getattr(obj, "consulta_hc", None)
    if consulta is None and sol is not None:
        consulta = getattr(sol, "consulta_hc", None)
    if _consulta_es_guardia(consulta):
        return "GUARDIA"
    return ""


def _firma_path_medico(medico) -> str | None:
    """Ruta de archivo de firma digital del médico, si existe en disco."""
    if medico is None:
        return None
    firma = getattr(medico, "firma", None)
    if not firma:
        return None
    try:
        name = getattr(firma, "name", None) or ""
        if not name:
            return None
        path = firma.path
    except Exception:
        return None
    return path if os.path.isfile(path) else None


def _datos_cabecera(obj, *, medico_externo: str = "") -> DatosPedidoPapel:
    paciente = getattr(obj, "paciente", None)
    medico_obj = getattr(obj, "medico_interno", None)
    nombre, dni = _fmt_paciente(paciente)
    medico = _fmt_medico(medico_obj, medico_externo)
    from laboratorio.obra_social import obra_social_efectiva

    os_txt, afil_txt = obra_social_efectiva(obj)
    return DatosPedidoPapel(
        paciente=nombre if nombre != "—" else "",
        dni=dni if dni != "—" else "",
        obra_social=os_txt,
        afiliado=afil_txt,
        medico=medico if medico != "—" else "",
        numero=(getattr(obj, "numero", None) or "").strip(),
        observaciones=(getattr(obj, "observaciones", None) or "").strip(),
        sexo=(getattr(paciente, "sexo", None) or "").strip().upper(),
        edad=getattr(paciente, "edad", None) if paciente is not None else None,
        antecedentes=(getattr(paciente, "antecedentes_personales", None) or "").strip(),
        atencion=_atencion_para_impresion(obj),
        firma_path=_firma_path_medico(medico_obj),
    )


def _nombre_item(obj) -> str:
    return (getattr(obj, "nombre", None) or getattr(obj, "codigo", None) or "").strip()


def construir_pedido_clinico(
    sol: SolicitudExamen, *, componentes_basicos: set[str] | None = None
) -> PedidoClinicoPapel:
    from laboratorio.talon_pedido_pdf import _examenes_solicitud

    from laboratorio.orden_cabecera import diagnostico_para_impresion, fecha_extraccion_dt

    datos = _datos_cabecera(sol, medico_externo=sol.medico_externo_nombre or "")
    datos.diagnostico = diagnostico_para_impresion(sol)
    # Pie "Fecha:" = extracción/toma (o programada), no la fecha del pedido.
    datos.fecha = _fecha_corta(fecha_extraccion_dt(sol))

    codigos_form = {c for _, _, c in (*FORM_CLINICO_IZQ, *FORM_CLINICO_DER) if c}
    paneles = list(sol.paneles.all())
    componentes_panel: set[int] = set()
    for pan in paneles:
        componentes_panel.update(te.pk for te in pan.tipos_examen.all())
    tipos_sol = sorted(sol.tipos_examen.all(), key=lambda t: (t.nombre or ""))
    # Con EAB, CL/CA_ION/LACT se marcan solo si la orden los tiene; ionograma por trío.
    extras_si_solicitados, ionograma_eab = presentacion_eab(
        (p.codigo for p in paneles), (te.codigo for te in tipos_sol)
    )

    marcados: set[str] = {CODIGO_IONOGRAMA} if ionograma_eab else set()
    otros: list[str] = []
    for pan in sorted(paneles, key=lambda p: (p.nombre or "")):
        if pan.codigo in codigos_form:
            marcados.add(pan.codigo)
            marcados.update(
                _MARCAS_EXTRA_POR_PANEL.get(pan.codigo, frozenset()) - extras_si_solicitados
            )
        else:
            n = _nombre_item(pan)
            if n:
                otros.append(n)
    for te in tipos_sol:
        if te.pk in componentes_panel and te.codigo not in extras_si_solicitados:
            continue
        if ionograma_eab and te.codigo in CODIGOS_CUBIERTOS_POR_IONOGRAMA:
            continue
        if te.codigo in codigos_form:
            marcados.add(te.codigo)
        else:
            n = _nombre_item(te)
            if n and n not in otros:
                otros.append(n)
    justificacion = ""
    if "PROBNP" in marcados and sol.paciente_id:
        justificacion = construir_texto_justificacion_probnp(
            diagnostico=datos.diagnostico,
            marcadores=marcadores_previos_para_justificacion_probnp(
                sol.paciente_id, excluir_solicitud_id=sol.pk
            ),
        )
    return PedidoClinicoPapel(
        datos=datos,
        marcados=marcados,
        otros=otros,
        solicitados=_examenes_solicitud(sol),
        solicitud_id=sol.pk,
        resena_examenes=examenes_que_requieren_resena(sol, componentes_basicos=componentes_basicos),
        justificacion_probnp=justificacion,
    )


def _sin_prefijo_cultivo(nombre: str) -> str:
    n = (nombre or "").strip()
    for pref in ("Cultivo de ", "Cultivo "):
        if n.lower().startswith(pref.lower()):
            return n[len(pref):].strip()
    return n


def construir_pedido_micro(estudios: list[EstudioMicrobiologia]) -> PedidoMicroPapel:
    """Una hoja por paciente con todos sus cultivos seleccionados."""
    from laboratorio.orden_cabecera import diagnostico_para_impresion

    base = estudios[0]
    datos = _datos_cabecera(base, medico_externo=base.medico_externo_nombre or "")
    datos.diagnostico = diagnostico_para_impresion(base)
    fechas_ext = [f for e in estudios if (f := _fecha_extraccion_estudio(e)) is not None]
    datos.fecha = _fecha_corta(min(fechas_ext) if fechas_ext else None)
    numeros = [e.numero for e in estudios if e.numero]
    datos.numero = " / ".join(numeros)
    obs = []
    for e in estudios:
        o = (e.observaciones or "").strip()
        if o and o not in obs:
            obs.append(o)
    datos.observaciones = "\n".join(obs)

    marcados: set[str] = set()
    cultivo_de: list[str] = []
    otros: list[str] = []
    for e in estudios:
        tc = e.tipo_cultivo if e.tipo_cultivo_id else None
        if tc is not None:
            if tc.codigo in _MICRO_CODIGOS_MAPEADOS:
                marcados.add(tc.codigo)
            else:
                n = _sin_prefijo_cultivo(tc.nombre or tc.codigo)
                if n and n not in cultivo_de:
                    cultivo_de.append(n)
            continue
        libre = (e.tipo_estudio or "").strip()
        if libre and libre not in otros:
            otros.append(libre)
    if cultivo_de:
        marcados.add(MICRO_CULTIVO_DE)
    return PedidoMicroPapel(datos=datos, marcados=marcados, cultivo_de=cultivo_de, otros=otros)


def _pedidos_en_orden(objs) -> list[PedidoClinicoPapel | PedidoMicroPapel]:
    """Respeta el orden de la selección; micro se agrupa por paciente."""
    pedidos: list[PedidoClinicoPapel | PedidoMicroPapel] = []
    componentes_basicos = (
        componentes_paneles_basicos() if any(isinstance(o, SolicitudExamen) for o in objs) else set()
    )
    micro_por_paciente: dict[int, list[EstudioMicrobiologia]] = {}
    slots: list[tuple[str, object]] = []
    for obj in objs:
        if isinstance(obj, SolicitudExamen):
            slots.append(("lab", obj))
        else:
            grupo = micro_por_paciente.get(obj.paciente_id)
            if grupo is None:
                grupo = []
                micro_por_paciente[obj.paciente_id] = grupo
                slots.append(("micro", grupo))
            grupo.append(obj)
    for kind, val in slots:
        if kind == "lab":
            pedidos.append(
                construir_pedido_clinico(val, componentes_basicos=componentes_basicos)  # type: ignore[arg-type]
            )
        else:
            pedidos.append(construir_pedido_micro(val))  # type: ignore[arg-type]
    return pedidos


def _contexto_resena(ped: PedidoClinicoPapel) -> ContextoResena:
    d = ped.datos
    return ContextoResena(
        sexo=d.sexo if d.sexo in ("M", "F") else "",
        edad=d.edad,
        antecedentes=d.antecedentes,
        diagnostico=d.diagnostico,
        examenes=list(ped.resena_examenes),
    )


def resenas_sugeridas(items: list[ItemImpresion], *, prefer_medgemma: bool = True) -> list[dict]:
    """Sugerencias de reseña para las órdenes clínicas que la requieren (no persiste)."""
    pedidos = [
        p for p in _pedidos_en_orden(_cargar_objetos(items))
        if isinstance(p, PedidoClinicoPapel) and p.resena_examenes
    ]
    sugerencias = sugerir_resenas(
        [_contexto_resena(p) for p in pedidos], prefer_medgemma=prefer_medgemma
    )
    return [
        {
            "solicitud_id": p.solicitud_id,
            "numero": p.datos.numero,
            "paciente": p.datos.paciente,
            "examenes": [n for _, n in p.resena_examenes],
            "texto": s["texto"],
            "fuente": s["fuente"],
        }
        for p, s in zip(pedidos, sugerencias)
    ]


MAX_LARGO_RESENA = 2000


def parsear_resenas(raw) -> dict[int, str]:
    """{solicitud_id: texto} editado por el operador. Ausente => se usa la plantilla."""
    if raw in (None, ""):
        return {}
    if not isinstance(raw, list):
        raise ImpresionOrdenesError("Formato de reseñas inválido.")
    out: dict[int, str] = {}
    for it in raw:
        if not isinstance(it, dict):
            raise ImpresionOrdenesError("Formato de reseñas inválido.")
        try:
            pk = int(it.get("solicitud_id"))
        except (TypeError, ValueError):
            raise ImpresionOrdenesError("Reseña con orden inválida.") from None
        texto = str(it.get("texto") or "").strip()
        if len(texto) > MAX_LARGO_RESENA:
            raise ImpresionOrdenesError(f"La reseña supera los {MAX_LARGO_RESENA} caracteres.")
        out[pk] = texto
    return out


# ---------------------------------------------------------------------------
# Dibujo del formulario papel
# ---------------------------------------------------------------------------

PAGE_W, PAGE_H = A4
FONT = "Helvetica"
FONT_B = "Helvetica-Bold"
COLOR_TEXTO = colors.black
COLOR_DATO = colors.HexColor("#0B2E6F")
COLOR_CRUZ = colors.HexColor("#0B2E6F")
MARGEN_X = 14 * mm
DERECHA_X = PAGE_W - 14 * mm


def _y(top_mm: float) -> float:
    """Convierte distancia desde el borde superior (mm) a coordenada ReportLab."""
    return PAGE_H - top_mm * mm


def _ajustar_texto(c: rl_canvas.Canvas, texto: str, font: str, size: float, max_w: float) -> str:
    t = (texto or "").strip()
    if c.stringWidth(t, font, size) <= max_w:
        return t
    while t and c.stringWidth(t + "…", font, size) > max_w:
        t = t[:-1]
    return (t + "…") if t else ""


def _partir_lineas(c: rl_canvas.Canvas, texto: str, font: str, size: float, max_w: float) -> list[str]:
    lineas: list[str] = []
    for parrafo in (texto or "").splitlines():
        palabras = parrafo.split()
        actual = ""
        for p in palabras:
            prueba = f"{actual} {p}".strip()
            if c.stringWidth(prueba, font, size) <= max_w:
                actual = prueba
            else:
                if actual:
                    lineas.append(actual)
                actual = p
        if actual:
            lineas.append(actual)
    return lineas


def _linea_punteada(c: rl_canvas.Canvas, x1: float, x2: float, y: float) -> None:
    c.saveState()
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.5)
    c.setDash(0.6, 1.2)
    c.line(x1, y, x2, y)
    c.restoreState()


def _dibujar_logo_icpl(
    c: rl_canvas.Canvas, x: float, top_mm: float, w: float, h: float, *, anchor: str = "w"
) -> None:
    draw_logo_icpl(c, x, _y(top_mm) - h, w, h, anchor=anchor)


def _dibujar_logo_cehta(c: rl_canvas.Canvas, right_x: float, top_mm: float, w: float, h: float) -> None:
    draw_logo_cehta(c, right_x, _y(top_mm) - h, w, h)


def _encabezado(c: rl_canvas.Canvas, subtitulo: str | None, numero: str) -> None:
    _dibujar_logo_icpl(c, MARGEN_X, 6, 42 * mm, 17 * mm)
    _dibujar_logo_cehta(c, DERECHA_X, 7.5, 46 * mm, 15 * mm)

    cx = PAGE_W / 2
    c.setFillColor(COLOR_TEXTO)
    c.setFont(FONT_B, 13)
    titulo = "LABORATORIO"
    y_t = _y(16)
    c.drawCentredString(cx, y_t, titulo)
    tw = c.stringWidth(titulo, FONT_B, 13)
    c.setLineWidth(0.9)
    c.line(cx - tw / 2, y_t - 1.3, cx + tw / 2, y_t - 1.3)
    if subtitulo:
        c.setFont(FONT_B, 9)
        y_s = _y(21.5)
        c.drawCentredString(cx, y_s, subtitulo)
        sw = c.stringWidth(subtitulo, FONT_B, 9)
        c.setLineWidth(0.7)
        c.line(cx - sw / 2, y_s - 1.1, cx + sw / 2, y_s - 1.1)
    if numero:
        c.setFont(FONT, 7)
        c.setFillColor(colors.HexColor("#555555"))
        c.drawCentredString(cx, _y(25.5 if subtitulo else 21), f"Pedido {numero}")
        c.setFillColor(COLOR_TEXTO)


def _campo(c: rl_canvas.Canvas, x: float, top_mm: float, etiqueta: str, valor: str, max_x: float) -> None:
    size = 11.5
    y = _y(top_mm)
    c.setFillColor(COLOR_TEXTO)
    c.setFont(FONT, size)
    c.drawString(x, y, etiqueta)
    if valor:
        vx = x + c.stringWidth(etiqueta, FONT, size) + 2 * mm
        c.setFillColor(COLOR_DATO)
        c.setFont(FONT_B, 10.5)
        c.drawString(vx, y, _ajustar_texto(c, valor, FONT_B, 10.5, max_x - vx - 1 * mm))
        c.setFillColor(COLOR_TEXTO)


def _cruz(c: rl_canvas.Canvas, x: float, y_bottom: float, w: float, h: float) -> None:
    inset_x = w * 0.2
    inset_y = h * 0.16
    c.saveState()
    c.setStrokeColor(COLOR_CRUZ)
    c.setLineWidth(1.7)
    c.setLineCap(1)
    c.line(x + inset_x, y_bottom + inset_y, x + w - inset_x, y_bottom + h - inset_y)
    c.line(x + inset_x, y_bottom + h - inset_y, x + w - inset_x, y_bottom + inset_y)
    c.restoreState()


def _columna_items(
    c: rl_canvas.Canvas,
    *,
    filas: list[tuple[str, bool, str]],
    label_x: float,
    box_x: float,
    box_w: float,
    top_mm: float,
    row_h_mm: float,
    size: float,
) -> None:
    """filas: (etiqueta, marcado, texto adicional escrito a mano)."""
    row_h = row_h_mm * mm
    for i, (etiqueta, marcado, extra) in enumerate(filas):
        top = _y(top_mm + i * row_h_mm)
        bottom = top - row_h
        base = bottom + row_h * 0.27
        c.setFillColor(COLOR_TEXTO)
        c.setFont(FONT, size)
        texto = f"- {etiqueta}"
        c.drawString(label_x, base, texto)
        if extra:
            ex = label_x + c.stringWidth(texto, FONT, size) + 1.5 * mm
            c.setFillColor(COLOR_DATO)
            c.setFont(FONT_B, size - 1.5)
            c.drawString(ex, base, _ajustar_texto(c, extra, FONT_B, size - 1.5, box_x - ex - 1 * mm))
            c.setFillColor(COLOR_TEXTO)
        _linea_punteada(c, label_x, box_x, bottom)
        c.setLineWidth(0.9)
        c.setStrokeColor(colors.black)
        c.rect(box_x, bottom, box_w, row_h, stroke=1, fill=0)
        if marcado:
            _cruz(c, box_x, bottom, box_w, row_h)


# ---------------------------------------------------------------------------
# Firma digital homogénea (política fija para cualquier médico futuro)
# ---------------------------------------------------------------------------
# Pipeline único (no cover: deformaba/cortaba sellos y tapaba el nombre):
#   1) recorte de márgenes transparentes/claros
#   2) trazo reforzado a negro opaco sobre blanco
#   3) letterbox centrado en caja fija (sin deformar ni recortar el trazo)
# La caja y el tratamiento son iguales para todas; firmas muy verticales
# ocupan menos ancho (esperado). Caja: +10 % sobre 78×28.
FIRMA_PEDIDO_W = 85.8 * mm
FIRMA_PEDIDO_H = 30.8 * mm
FIRMA_ADJ_W = 121 * mm
FIRMA_ADJ_H = 26.4 * mm
# Alias retrocompatibles (misma caja objetivo).
FIRMA_PEDIDO_MAX_W = FIRMA_PEDIDO_W
FIRMA_PEDIDO_MAX_H = FIRMA_PEDIDO_H
FIRMA_ADJ_MAX_W = FIRMA_ADJ_W
FIRMA_ADJ_MAX_H = FIRMA_ADJ_H
# Hueco entre base de la imagen y línea del nombre (evita solapado).
FIRMA_PEDIDO_GAP_NOMBRE = 6 * mm
_FIRMA_TRIM_PAD_PX = 8
_FIRMA_RENDER_DPI = 200.0
_FIRMA_ALPHA_INK_MIN = 18
_FIRMA_ALPHA_BOOST = 1.85


def _firma_mask_tinta(im):
    """
    Máscara de tinta visible: luminosidad oscura ∩ alfa suficiente.

    - Blanco opaco → no tinta (aunque alfa=255).
    - RGB negro con alfa 0 → no tinta (nunca convertir transparente en trazo).
    - Trazo oscuro opaco o semitransparente → tinta.
    - JPG/PNG opacos: alfa constante 255; manda la luminosidad.
    """
    from PIL import ImageChops

    im = im.convert("RGBA")
    alpha = im.getchannel("A")
    # Cualquier canal oscuro cuenta (sellos/tintado), no solo gris.
    lum = None
    for band in im.convert("RGB").split():
        m = band.point(lambda p: 0 if p >= 245 else min(255, int((255 - p) * 1.2)))
        lum = m if lum is None else ImageChops.lighter(lum, m)

    def _alpha_gate(p: int) -> int:
        if p < _FIRMA_ALPHA_INK_MIN:
            return 0
        return 255 if p >= 220 else min(255, int(p * _FIRMA_ALPHA_BOOST))

    gate = alpha.point(_alpha_gate)
    # multiply: hace falta oscuridad y cobertura; transparente anula RGB.
    return ImageChops.multiply(lum, gate)


def _firma_trim_rgba(im):
    """Recorta márgenes sin tinta (misma máscara que el aplanado)."""
    im = im.convert("RGBA")
    mask = _firma_mask_tinta(im)
    bbox = mask.getbbox() if mask is not None else None
    if bbox is None:
        return im
    x0, y0, x1, y1 = bbox
    pad = _FIRMA_TRIM_PAD_PX
    return im.crop(
        (
            max(0, x0 - pad),
            max(0, y0 - pad),
            min(im.width, x1 + pad),
            min(im.height, y1 + pad),
        )
    )


def _firma_opacar_trazo(im):
    """Aplana sobre blanco: trazo oscuro; fondo claro (opaco o transparente)."""
    from PIL import Image

    im = im.convert("RGBA")
    mask = _firma_mask_tinta(im)
    ink = Image.new("RGB", im.size, (20, 20, 20))
    bg = Image.new("RGB", im.size, (255, 255, 255))
    return Image.composite(ink, bg, mask)


def _firma_reader_caja(path: str, target_w: float, target_h: float) -> ImageReader | None:
    """Trim + opacar + letterbox; PNG RGB exacto target_w×target_h."""
    try:
        from PIL import Image

        with Image.open(path) as src:
            im = _firma_opacar_trazo(_firma_trim_rgba(src.convert("RGBA")))
    except Exception:
        return None
    if im.width <= 0 or im.height <= 0 or target_w <= 0 or target_h <= 0:
        return None

    out_w = max(1, int(round(target_w * _FIRMA_RENDER_DPI / 25.4)))
    out_h = max(1, int(round(target_h * _FIRMA_RENDER_DPI / 25.4)))
    # Letterbox: entra completa, sin deformar ni cortar sello/MP.
    scale = min(out_w / float(im.width), out_h / float(im.height))
    rw = max(1, int(round(im.width * scale)))
    rh = max(1, int(round(im.height * scale)))
    try:
        resized = im.resize((rw, rh), Image.Resampling.LANCZOS)
    except AttributeError:
        resized = im.resize((rw, rh), Image.LANCZOS)
    canvas = Image.new("RGB", (out_w, out_h), (255, 255, 255))
    canvas.paste(resized, ((out_w - rw) // 2, (out_h - rh) // 2))

    buf = BytesIO()
    canvas.save(buf, format="PNG")
    buf.seek(0)
    return ImageReader(buf)


def _dibujar_firma_medico(
    c: rl_canvas.Canvas,
    *,
    path: str,
    cx: float,
    bottom: float,
    target_w: float,
    target_h: float,
) -> None:
    """Dibuja la firma en caja fija (cx, bottom = centro-x / base de la caja)."""
    reader = _firma_reader_caja(path, target_w, target_h)
    if reader is None:
        return
    x = cx - target_w / 2.0
    c.drawImage(
        reader,
        x,
        bottom,
        width=target_w,
        height=target_h,
        preserveAspectRatio=False,
    )


def _pie_firma(
    c: rl_canvas.Canvas,
    top_mm: float,
    medico: str,
    fecha: str,
    firma_path: str | None = None,
) -> None:
    y = _y(top_mm)
    firma_cx = MARGEN_X + 38 * mm
    if firma_path:
        # Base de la caja por encima del nombre (evita solapado con MP/apellido).
        _dibujar_firma_medico(
            c,
            path=firma_path,
            cx=firma_cx,
            bottom=y + 5.5 * mm + FIRMA_PEDIDO_GAP_NOMBRE,
            target_w=FIRMA_PEDIDO_W,
            target_h=FIRMA_PEDIDO_H,
        )
    if medico:
        c.setFillColor(COLOR_DATO)
        c.setFont(FONT_B, 9.5)
        c.drawCentredString(firma_cx, y + 5.5 * mm, _ajustar_texto(c, medico, FONT_B, 9.5, 80 * mm))
    c.setFillColor(COLOR_TEXTO)
    c.setFont(FONT, 11.5)
    c.drawCentredString(firma_cx, y, "Firma/Sello")
    fx = MARGEN_X + 92 * mm
    c.drawString(fx, y, "Fecha:")
    if fecha:
        c.setFillColor(COLOR_DATO)
        c.setFont(FONT_B, 10.5)
        c.drawString(fx + c.stringWidth("Fecha:", FONT, 11.5) + 2 * mm, y, fecha)
        c.setFillColor(COLOR_TEXTO)


def _dibujar_atencion_si_guardia(
    c: rl_canvas.Canvas, d: DatosPedidoPapel, *, x: float, top_mm: float, max_x: float
) -> None:
    """Imprime Atención: GUARDIA solo cuando corresponde (obra social)."""
    if not (d.atencion or "").strip():
        return
    _campo(c, x, top_mm, "Atención:", d.atencion, max_x)


def _dibujar_pedido_clinico(c: rl_canvas.Canvas, ped: PedidoClinicoPapel) -> None:
    """Lista solo lo solicitado; reserva Observaciones + Firma/Fecha abajo."""
    d = ped.datos
    _encabezado(c, None, d.numero)
    col2 = MARGEN_X + 92 * mm
    _campo(c, MARGEN_X, 33, "Paciente:", d.paciente, col2 - 2 * mm)
    _campo(c, col2, 33, "DNI:", d.dni, DERECHA_X)
    _campo(c, MARGEN_X, 45, "Obra Social:", d.obra_social, col2 - 2 * mm)
    _campo(c, col2, 45, "N°Afiliado:", d.afiliado, DERECHA_X)
    dx_max = col2 - 2 * mm if (d.atencion or "").strip() else DERECHA_X
    _campo(c, MARGEN_X, 51, "Diagnóstico:", d.diagnostico, dx_max)
    _dibujar_atencion_si_guardia(c, d, x=col2, top_mm=51, max_x=DERECHA_X)

    # Zonas fijas (mm desde arriba): lista → observaciones (2 renglones) → firma.
    # Aire extra para firma digital más grande (+50 %) sin tapar observaciones.
    firma_top = 268.0
    obs_top = firma_top - 62.0
    titulo_top = 58.0
    lista_top = 66.0

    c.setFillColor(COLOR_TEXTO)
    c.setFont(FONT_B, 11.5)
    c.drawString(MARGEN_X, _y(titulo_top), "Exámenes solicitados:")

    items = list(ped.solicitados)
    if not items:
        c.setFont(FONT, 10.5)
        c.setFillColor(COLOR_DATO)
        c.drawString(MARGEN_X, _y(lista_top), "— Sin exámenes —")
        c.setFillColor(COLOR_TEXTO)
    else:
        max_h = max(obs_top - lista_top - 4.0, 24.0)
        rows_per_col = (len(items) + 1) // 2
        row_h = min(7.2, max(4.0, max_h / max(rows_per_col, 1)))
        if row_h >= 6.2:
            size = 11.0
        elif row_h >= 5.0:
            size = 10.0
        else:
            size = 9.0
        col_w = (DERECHA_X - MARGEN_X) / 2 - 2 * mm
        row_h_pt = row_h * mm
        for i, nombre in enumerate(items):
            col = 0 if i < rows_per_col else 1
            row = i if col == 0 else i - rows_per_col
            x = MARGEN_X if col == 0 else col2
            top = _y(lista_top + row * row_h)
            base = top - row_h_pt + row_h_pt * 0.27
            c.setFillColor(COLOR_TEXTO)
            c.setFont(FONT, size)
            etiqueta = f"- {_ajustar_texto(c, nombre, FONT, size, col_w)}"
            c.drawString(x, base, etiqueta)

    c.setFillColor(COLOR_TEXTO)
    c.setFont(FONT, 11.5)
    c.drawString(MARGEN_X, _y(obs_top), "Observaciones:")
    lineas_obs = [obs_top + 7 + i * 6.5 for i in range(2)]
    if d.observaciones:
        c.setFillColor(COLOR_DATO)
        c.setFont(FONT_B, 10)
        for i, txt in enumerate(
            _partir_lineas(c, d.observaciones, FONT_B, 10, DERECHA_X - MARGEN_X)[:2]
        ):
            c.drawString(MARGEN_X, _y(lineas_obs[i]) + 1.2 * mm, txt)
        c.setFillColor(COLOR_TEXTO)
    for y_mm in lineas_obs:
        _linea_punteada(c, MARGEN_X, DERECHA_X, _y(y_mm))

    _pie_firma(c, firma_top, d.medico, d.fecha, d.firma_path)


def _dibujar_pedido_micro(c: rl_canvas.Canvas, ped: PedidoMicroPapel) -> None:
    d = ped.datos
    _encabezado(c, "MICROBIOLOGÍA", d.numero)
    col2 = MARGEN_X + 92 * mm
    col3 = MARGEN_X + 131 * mm
    _campo(c, MARGEN_X, 36, "Paciente:", d.paciente, col2 - 2 * mm)
    _campo(c, col2, 36, "DNI:", d.dni, col3 - 2 * mm)
    _campo(c, col3, 36, "N° Afiliado:", d.afiliado, DERECHA_X)
    _campo(c, MARGEN_X, 49, "Obra Social:", d.obra_social, col2 - 2 * mm)
    if (d.atencion or "").strip():
        _campo(c, col2, 49, "Diagnóstico:", d.diagnostico, col3 - 2 * mm)
        _dibujar_atencion_si_guardia(c, d, x=col3, top_mm=49, max_x=DERECHA_X)
    else:
        _campo(c, col2, 49, "Diagnóstico:", d.diagnostico, DERECHA_X)
    _campo(c, MARGEN_X, 63, "Tratamiento iniciado: Si / No", "", DERECHA_X)
    _campo(c, MARGEN_X, 77, "Antibióticos:", "", DERECHA_X)

    top = 85.0
    row_h = 6.75
    size = 11.0
    box_w = 8.5 * mm
    cultivo_de_txt = ", ".join(ped.cultivo_de)
    izq = []
    for lbl, cods in FORM_MICRO_IZQ:
        marcado = any(cd in ped.marcados for cd in cods)
        extra = cultivo_de_txt if MICRO_CULTIVO_DE in cods else ""
        izq.append((lbl, marcado, extra))
    der = [(lbl, any(cd in ped.marcados for cd in cods), "") for lbl, cods in FORM_MICRO_DER]
    box_izq = MARGEN_X + 90 * mm
    col_der = box_izq + box_w + 5 * mm
    _columna_items(
        c, filas=izq, label_x=MARGEN_X, box_x=box_izq, box_w=box_w,
        top_mm=top, row_h_mm=row_h, size=size,
    )
    _columna_items(
        c, filas=der, label_x=col_der, box_x=DERECHA_X - box_w, box_w=box_w,
        top_mm=top, row_h_mm=row_h, size=size,
    )

    fin = top + row_h * len(izq)
    y_otro = fin + row_h
    c.setFillColor(COLOR_TEXTO)
    c.setFont(FONT, size)
    c.drawString(MARGEN_X, _y(y_otro) + row_h * mm * 0.27, "- Otro:")
    _linea_punteada(c, MARGEN_X, DERECHA_X, _y(y_otro))
    otros_txt = ", ".join(ped.otros)
    lineas_extra = [y_otro + 7, y_otro + 14]
    if otros_txt:
        c.setFillColor(COLOR_DATO)
        c.setFont(FONT_B, 10)
        primera_x = MARGEN_X + c.stringWidth("- Otro:", FONT, size) + 2 * mm
        lineas = _partir_lineas(c, otros_txt, FONT_B, 10, DERECHA_X - primera_x - 1 * mm)
        if lineas:
            c.drawString(primera_x, _y(y_otro) + row_h * mm * 0.27, lineas[0])
        for y_mm, txt in zip(lineas_extra, lineas[1:]):
            c.drawString(MARGEN_X + 1 * mm, _y(y_mm) + 1.2 * mm, txt)
        c.setFillColor(COLOR_TEXTO)
    for y_mm in lineas_extra:
        _linea_punteada(c, MARGEN_X, DERECHA_X, _y(y_mm))

    y_obs = y_otro + 27
    c.setFillColor(COLOR_TEXTO)
    c.setFont(FONT, 11.5)
    c.drawString(MARGEN_X, _y(y_obs), "Observaciones:")
    # Solo 2 renglones: deja aire para la firma digital más grande.
    lineas_obs_micro = [y_obs + 7 + i * 6.5 for i in range(2)]
    if d.observaciones:
        c.setFillColor(COLOR_DATO)
        c.setFont(FONT_B, 10)
        lineas = _partir_lineas(c, d.observaciones, FONT_B, 10, DERECHA_X - MARGEN_X)
        for i, txt in enumerate(lineas[:2]):
            c.drawString(MARGEN_X, _y(lineas_obs_micro[i]) + 1.2 * mm, txt)
        c.setFillColor(COLOR_TEXTO)
    for y_mm in lineas_obs_micro:
        _linea_punteada(c, MARGEN_X, DERECHA_X, _y(y_mm))

    _pie_firma(c, y_obs + 48, d.medico, d.fecha, d.firma_path)


PEDIDOS_POR_HOJA = 2


def _linea_corte(c: rl_canvas.Canvas, x: float, alto: float) -> None:
    c.saveState()
    c.setStrokeColor(colors.HexColor("#9AA0A6"))
    c.setLineWidth(0.4)
    c.setDash(2, 2.5)
    c.line(x, 4 * mm, x, alto - 4 * mm)
    c.restoreState()


# --- Formularios adjuntos (proBNP y reseña). Coordenadas A4 vertical; se imprimen
# reducidos a A5, por eso los cuerpos de letra son mayores que en el pedido. ---

FS_ADJ = 16.5
FS_ADJ_DATO = 15.5
ADJ_X = 24 * mm
ADJ_DERECHA = PAGE_W - 24 * mm
TEXTO_PROBNP_JUSTIFICACION = (
    "Ingresa a internación con signos de congestión al examen físico. Ante la sospecha "
    "de Insuficiencia Cardíaca Descompensada se solicita PRO BNP"
)
# Analitos previos usados solo para clasificar el perfil (no se imprimen valores).
CODIGOS_MARCADORES_PROBNP_JUSTIF = (
    "PROBNP",
    "TROP_US",
    "TROP_I",
    "CPK_MB",
    "CPK",
    "MIOG",
)
_CODIGOS_DANIO_MIOCARDICO = frozenset({"TROP_US", "TROP_I", "MIOG"})
_CODIGOS_ENZIMAS = frozenset({"CPK", "CPK_MB"})


@dataclass(frozen=True)
class MarcadorPrevioJustif:
    codigo: str
    alterado: bool


def _marcador_previo_esta_alterado(res) -> bool:
    """True si el resultado previo se considera patológico/fuera de rango."""
    if getattr(res, "es_patologico", False):
        return True
    if getattr(res, "es_critico", False):
        return True
    from decimal import Decimal, InvalidOperation

    from laboratorio.catalogo_referencias_clinicas import REFERENCIAS_POR_CODIGO

    codigo = (getattr(getattr(res, "tipo_examen", None), "codigo", None) or "").strip().upper()
    ref = REFERENCIAS_POR_CODIGO.get(codigo) or {}
    rmax = ref.get("rango_max")
    if rmax is None:
        return False
    raw = res.valor_numerico
    if raw is None:
        try:
            raw = Decimal(str(res.valor_obtenido).replace(",", ".").strip())
        except (InvalidOperation, AttributeError, TypeError, ValueError):
            return False
    try:
        return Decimal(str(raw)) > Decimal(str(rmax))
    except (InvalidOperation, TypeError, ValueError):
        return False


def marcadores_previos_para_justificacion_probnp(
    paciente_id: int, *, excluir_solicitud_id: int | None = None
) -> list[MarcadorPrevioJustif]:
    """
    Último valor informado por marcador cardíaco relevante del paciente.
    Solo para evaluación interna (alterado / no); no se imprime el valor.
    """
    from laboratorio.analisis_longitudinal import ESTADOS_HISTORIAL_VALIDOS
    from laboratorio.models import ResultadoExamen

    qs = (
        ResultadoExamen.objects.filter(
            solicitud__paciente_id=paciente_id,
            tipo_examen__codigo__in=CODIGOS_MARCADORES_PROBNP_JUSTIF,
            solicitud__estado__in=ESTADOS_HISTORIAL_VALIDOS,
        )
        .exclude(valor_obtenido="")
        .select_related("solicitud", "tipo_examen")
        .order_by("-solicitud__fecha_solicitud", "-fecha_validacion", "-id")
    )
    if excluir_solicitud_id is not None:
        qs = qs.exclude(solicitud_id=excluir_solicitud_id)

    por_codigo: dict[str, MarcadorPrevioJustif] = {}
    for res in qs:
        codigo = (res.tipo_examen.codigo or "").strip().upper()
        if not codigo or codigo in por_codigo:
            continue
        if not (res.valor_obtenido or "").strip():
            continue
        por_codigo[codigo] = MarcadorPrevioJustif(
            codigo=codigo,
            alterado=_marcador_previo_esta_alterado(res),
        )

    return [
        por_codigo[c]
        for c in CODIGOS_MARCADORES_PROBNP_JUSTIF
        if c in por_codigo
    ]


def _perfil_labs_justificacion_probnp(
    marcadores: list[MarcadorPrevioJustif],
) -> str:
    """
    Clasifica el perfil analítico previo (uso interno).
    Retornos: sin_previos | probnp_alto | dano_miocardico | enzimas |
    mixto_alterado | previos_en_rango
    """
    if not marcadores:
        return "sin_previos"
    alterados = {m.codigo for m in marcadores if m.alterado}
    if not alterados:
        return "previos_en_rango"
    tiene_probnp = "PROBNP" in alterados
    tiene_dano = bool(alterados & _CODIGOS_DANIO_MIOCARDICO)
    tiene_enz = bool(alterados & _CODIGOS_ENZIMAS)
    n_familias = sum((tiene_probnp, tiene_dano, tiene_enz))
    if n_familias >= 2:
        return "mixto_alterado"
    if tiene_probnp:
        return "probnp_alto"
    if tiene_dano:
        return "dano_miocardico"
    return "enzimas"


def _dx_sugiere_insuficiencia_cardiaca(diagnostico: str) -> bool:
    """True si el dx ya nombra IC/congestión (evita repetir la misma idea)."""
    d = (diagnostico or "").casefold()
    claves = (
        "insuficiencia card",
        "insuf. card",
        "insuf card",
        "falla card",
        "fallo card",
        "ic descompens",
        "icc ",
        "icc,",
        "icc.",
        "congesti",
        "probnp",
        "pro-bnp",
        "pro bnp",
        "péptido natriurético",
        "peptido natriuretico",
    )
    if "icc" in d.split() or d.strip() in {"icc", "ic"}:
        return True
    return any(k in d for k in claves)


def construir_texto_justificacion_probnp(
    *,
    diagnostico: str = "",
    marcadores: list[MarcadorPrevioJustif] | None = None,
) -> str:
    """
    Justificación de Pro-BNP basada en diagnóstico; el perfil de labs previos
    solo varía la redacción (sin valores ni listas de analitos en el texto).

    Con diagnóstico: una sola oración (no concatena “Ante dx…” + “Ingresa…”).
    """
    dx = " ".join((diagnostico or "").split()).rstrip(".")
    perfil = _perfil_labs_justificacion_probnp(list(marcadores or []))

    if not dx and perfil == "sin_previos":
        return TEXTO_PROBNP_JUSTIFICACION

    # Sin diagnóstico: variantes completas (contexto clínico genérico).
    if not dx:
        variantes_sin_dx = {
            "probnp_alto": (
                "Ingresa a internación con signos de congestión. Por elevación previa "
                "del péptido natriurético se solicita Pro-BNP para reevaluación del "
                "estado congestivo."
            ),
            "dano_miocardico": (
                "Ingresa a internación con signos de congestión y controles previos con "
                "marcadores de daño miocárdico alterados; se solicita Pro-BNP para "
                "discriminar el componente congestivo."
            ),
            "enzimas": (
                "Ingresa a internación con signos de congestión y enzimas cardíacas "
                "previamente alteradas; se solicita Pro-BNP para orientar el "
                "componente congestivo."
            ),
            "mixto_alterado": (
                "Ingresa a internación con signos de congestión y perfil cardíaco previo "
                "alterado; se solicita Pro-BNP para reevaluación integral del estado "
                "congestivo."
            ),
            "previos_en_rango": (
                "Ingresa a internación con signos de congestión pese a controles "
                "cardíacos previos dentro de rango; se solicita Pro-BNP ante nueva "
                "sospecha de descompensación."
            ),
            "sin_previos": TEXTO_PROBNP_JUSTIFICACION,
        }
        return variantes_sin_dx.get(perfil, TEXTO_PROBNP_JUSTIFICACION)

    # Con diagnóstico: no repetir “Ingresa…” ni “sospecha de IC” si el dx ya lo dice.
    dx_ya_ic = _dx_sugiere_insuficiencia_cardiaca(dx)
    motivos = {
        "sin_previos": (
            ""
            if dx_ya_ic
            else (
                ", con signos de congestión al examen físico, ante sospecha de "
                "insuficiencia cardíaca descompensada"
            )
        ),
        "probnp_alto": (
            " por elevación previa del péptido natriurético, para reevaluación "
            "del estado congestivo"
        ),
        "dano_miocardico": (
            " para discriminar el componente congestivo ante marcadores de daño "
            "miocárdico previos alterados"
        ),
        "enzimas": (
            " para orientar el componente congestivo ante enzimas cardíacas "
            "previamente alteradas"
        ),
        "mixto_alterado": (
            " para reevaluación integral del estado congestivo ante perfil "
            "cardíaco previo alterado"
        ),
        "previos_en_rango": (
            " ante nueva sospecha de descompensación pese a controles cardíacos "
            "previos dentro de rango"
        ),
    }
    motivo = motivos.get(perfil, motivos["sin_previos"])
    return f"Ante diagnóstico de {dx}{motivo} se solicita Pro-BNP."


def _marco(c: rl_canvas.Canvas) -> None:
    c.saveState()
    c.setStrokeColor(colors.black)
    c.setLineWidth(1.1)
    c.rect(12 * mm, 12 * mm, PAGE_W - 24 * mm, PAGE_H - 24 * mm, stroke=1, fill=0)
    c.restoreState()


def _logo_centrado(c: rl_canvas.Canvas, top_mm: float) -> None:
    w, h = 110 * mm, 46 * mm
    _dibujar_logo_icpl(c, (PAGE_W - w) / 2, top_mm, w, h, anchor="c")


def _campo_adj(c: rl_canvas.Canvas, top_mm: float, etiqueta: str, valor: str, *, x: float = ADJ_X) -> None:
    y = _y(top_mm)
    c.setFillColor(COLOR_TEXTO)
    c.setFont(FONT, FS_ADJ)
    c.drawString(x, y, etiqueta)
    if valor:
        vx = x + c.stringWidth(etiqueta, FONT, FS_ADJ) + 2.5 * mm
        c.setFillColor(COLOR_DATO)
        c.setFont(FONT_B, FS_ADJ_DATO)
        c.drawString(vx, y, _ajustar_texto(c, valor, FONT_B, FS_ADJ_DATO, ADJ_DERECHA - vx))
        c.setFillColor(COLOR_TEXTO)


def _firma_y_sello_adj(
    c: rl_canvas.Canvas,
    top_mm: float,
    firma_path: str | None = None,
    medico: str = "",
) -> None:
    y = _y(top_mm)
    etiqueta = "Firma y sello:"
    c.setFillColor(COLOR_TEXTO)
    c.setFont(FONT, FS_ADJ)
    c.drawString(ADJ_X, y, etiqueta)
    x0 = ADJ_X + c.stringWidth(etiqueta, FONT, FS_ADJ) + 2 * mm
    if firma_path:
        _dibujar_firma_medico(
            c,
            path=firma_path,
            cx=x0 + 45 * mm,
            bottom=y + 4 * mm,
            target_w=FIRMA_ADJ_W,
            target_h=FIRMA_ADJ_H,
        )
    else:
        c.setLineWidth(0.8)
        c.line(x0, y - 1, x0 + 85 * mm, y - 1)
    if medico:
        c.setFillColor(COLOR_DATO)
        c.setFont(FONT_B, FS_ADJ_DATO)
        c.drawString(
            ADJ_X,
            y - 5 * mm,
            _ajustar_texto(c, medico, FONT_B, FS_ADJ_DATO, ADJ_DERECHA - ADJ_X),
        )
        c.setFillColor(COLOR_TEXTO)


def _fecha_adj(c: rl_canvas.Canvas, top_mm: float, fecha: str) -> None:
    _campo_adj(c, top_mm, "Fecha:", fecha)


def _dibujar_probnp_solicitud(c: rl_canvas.Canvas, d: DatosPedidoPapel) -> None:
    _marco(c)
    _logo_centrado(c, 24)
    _campo_adj(c, 92, "Nombre y apellido:", d.paciente)
    _campo_adj(c, 105, "DNI:", d.dni)
    _campo_adj(c, 118, "OS:", d.obra_social)
    if (d.atencion or "").strip():
        _campo_adj(c, 129, "Atención:", d.atencion)
    c.setFont(FONT_B, 19)
    c.drawCentredString(PAGE_W / 2, _y(142), "SOLICITO proBNP")
    _firma_y_sello_adj(c, 182, d.firma_path, d.medico)
    _fecha_adj(c, 199, d.fecha)
    _campo_adj(c, 226, "Dx:", d.diagnostico)


def _dibujar_probnp_justificacion(
    c: rl_canvas.Canvas, d: DatosPedidoPapel, texto: str | None = None
) -> None:
    _marco(c)
    _logo_centrado(c, 20)
    _campo_adj(c, 86, "Nombre y apellido:", d.paciente)
    _campo_adj(c, 99, "DNI:", d.dni)
    _campo_adj(c, 112, "OS:", d.obra_social)
    if (d.atencion or "").strip():
        _campo_adj(c, 122, "Atención:", d.atencion)

    y = _y(129)
    piezas = [("Paciente ", ""), ("femenina", "F"), ("/", ""), ("masculino", "M"),
              (" con antecedentes de", "")]
    x = ADJ_X
    c.setFont(FONT, FS_ADJ)
    c.setFillColor(COLOR_TEXTO)
    for txt, sexo in piezas:
        c.drawString(x, y, txt)
        w = c.stringWidth(txt, FONT, FS_ADJ)
        if sexo and sexo == d.sexo:
            c.setStrokeColor(COLOR_DATO)
            c.setLineWidth(1.3)
            c.line(x, y - 2, x + w, y - 2)
            c.setStrokeColor(colors.black)
        x += w

    # Una línea corta para antecedentes (después de "con antecedentes de").
    y_ant_mm = 141.0
    antecedentes = recortar_antecedentes(d.antecedentes, max_len=90)
    if antecedentes:
        c.setFillColor(COLOR_DATO)
        c.setFont(FONT_B, FS_ADJ_DATO - 1)
        partes = _partir_lineas(
            c, antecedentes, FONT_B, FS_ADJ_DATO - 1, ADJ_DERECHA - ADJ_X - 2 * mm
        )
        if partes:
            c.drawString(ADJ_X + 1 * mm, _y(y_ant_mm) + 1.5 * mm, partes[0])
        c.setFillColor(COLOR_TEXTO)
    _linea_punteada(c, ADJ_X, ADJ_DERECHA, _y(y_ant_mm))

    # Justificación automática primero; debajo, renglones para agregar a mano.
    cuerpo = (texto or "").strip() or TEXTO_PROBNP_JUSTIFICACION
    c.setFont(FONT, FS_ADJ)
    top_just_mm = 154.0
    leading_just = 8.2
    max_just_lineas = 4
    lineas_just = _partir_lineas(c, cuerpo, FONT, FS_ADJ, ADJ_DERECHA - ADJ_X)[
        :max_just_lineas
    ]
    for i, txt in enumerate(lineas_just):
        c.drawString(ADJ_X, _y(top_just_mm + i * leading_just), txt)

    # Espacio manuscrito debajo del texto armado (no arriba).
    n_usadas = len(lineas_just)
    top_mano_mm = top_just_mm + max(n_usadas, 1) * leading_just + 4.0
    for i in range(3):
        _linea_punteada(c, ADJ_X, ADJ_DERECHA, _y(top_mano_mm + i * 9.0))

    _firma_y_sello_adj(c, 228, d.firma_path, d.medico)
    _fecha_adj(c, 245, d.fecha)
    _campo_adj(c, 262, "Dx:", d.diagnostico)


def _dibujar_resena(c: rl_canvas.Canvas, ped: PedidoClinicoPapel, texto: str) -> None:
    d = ped.datos
    _encabezado(c, "RESEÑA CLÍNICA", d.numero)
    col2 = MARGEN_X + 92 * mm
    _campo(c, MARGEN_X, 38, "Paciente:", d.paciente, col2 - 2 * mm)
    _campo(c, col2, 38, "DNI:", d.dni, DERECHA_X)
    _campo(c, MARGEN_X, 50, "Obra Social:", d.obra_social, col2 - 2 * mm)
    _campo(c, col2, 50, "N°Afiliado:", d.afiliado, DERECHA_X)
    dx_max = col2 - 2 * mm if (d.atencion or "").strip() else DERECHA_X
    _campo(c, MARGEN_X, 62, "Diagnóstico:", d.diagnostico, dx_max)
    _dibujar_atencion_si_guardia(c, d, x=col2, top_mm=62, max_x=DERECHA_X)

    c.setFillColor(COLOR_TEXTO)
    c.setFont(FONT, 11.5)
    etiqueta = "Estudios solicitados:"
    c.drawString(MARGEN_X, _y(74), etiqueta)
    estudios = ", ".join(n for _, n in ped.resena_examenes)
    c.setFillColor(COLOR_DATO)
    c.setFont(FONT_B, 10.5)
    ex = MARGEN_X + c.stringWidth(etiqueta, FONT, 11.5) + 2 * mm
    lineas_est = _partir_lineas(c, estudios, FONT_B, 10.5, DERECHA_X - ex)
    for i, txt in enumerate(lineas_est[:2]):
        c.drawString(ex, _y(74 + i * 5.5), txt)

    top_texto = 92.0
    leading = 7.2
    # Deja aire inferior para firma digital del médico (+50 % otra vez).
    max_lineas = 16
    c.setFillColor(COLOR_TEXTO)
    c.setFont(FONT_B, 11.5)
    c.drawString(MARGEN_X, _y(top_texto - 6), "Reseña:")
    lineas = _partir_lineas(c, texto, FONT, 12.5, DERECHA_X - MARGEN_X)[:max_lineas]
    if lineas:
        c.setFillColor(COLOR_DATO)
        c.setFont(FONT, 12.5)
        for i, txt in enumerate(lineas):
            c.drawString(MARGEN_X, _y(top_texto + 2 + i * leading), txt)
        c.setFillColor(COLOR_TEXTO)
    else:
        for i in range(10):
            _linea_punteada(c, MARGEN_X, DERECHA_X, _y(top_texto + 4 + i * 9))

    # Reseña firmada por el médico solicitante (nombre + imagen si hay firma).
    _pie_firma(c, 268, d.medico, d.fecha, d.firma_path)
    if not d.firma_path:
        c.setLineWidth(0.8)
        c.setStrokeColor(colors.black)
        firma_cx = MARGEN_X + 38 * mm
        c.line(firma_cx - 32 * mm, _y(268) + 5 * mm, firma_cx + 32 * mm, _y(268) + 5 * mm)


def _armar_slots(
    pedidos: list[PedidoClinicoPapel | PedidoMicroPapel], resenas: dict[int, str]
) -> list:
    """Formularios en orden de impresión; None = mitad de hoja vacía."""
    slots: list = []
    for ped in pedidos:
        if isinstance(ped, PedidoMicroPapel):
            slots.append(lambda c, p=ped: _dibujar_pedido_micro(c, p))
            continue
        slots.append(lambda c, p=ped: _dibujar_pedido_clinico(c, p))
        if ped.resena_examenes:
            if ped.solicitud_id in resenas:
                texto = resenas[ped.solicitud_id]
            else:
                texto = construir_resena_reglas(_contexto_resena(ped))
            slots.append(lambda c, p=ped, t=texto: _dibujar_resena(c, p, t))
        if ped.incluye_probnp:
            if len(slots) % PEDIDOS_POR_HOJA:
                slots.append(None)
            slots.append(lambda c, d=ped.datos: _dibujar_probnp_solicitud(c, d))
            justif = ped.justificacion_probnp or TEXTO_PROBNP_JUSTIFICACION
            slots.append(
                lambda c, d=ped.datos, t=justif: _dibujar_probnp_justificacion(c, d, t)
            )
    return slots


def generar_pedidos_papel_pdf_bytes(
    items: list[ItemImpresion], resenas: dict[int, str] | None = None
) -> tuple[bytes, int]:
    """
    PDF A4 apaisado con 2 formularios por hoja (cada uno a tamaño A5): pedido,
    reseña si corresponde y los 2 formularios de proBNP juntos en una misma hoja.
    ``resenas``: {solicitud_id: texto revisado}; si falta, se usa la plantilla.
    Devuelve (bytes, cantidad de pedidos).
    """
    objs = _cargar_objetos(items)
    pedidos = _pedidos_en_orden(objs)
    slots = _armar_slots(pedidos, resenas or {})
    buf = BytesIO()
    hoja_w, hoja_h = landscape(A4)
    escala = (hoja_w / PEDIDOS_POR_HOJA) / PAGE_W
    c = rl_canvas.Canvas(buf, pagesize=(hoja_w, hoja_h))
    c.setTitle("Pedidos de laboratorio")
    for i, dibujar in enumerate(slots):
        pos = i % PEDIDOS_POR_HOJA
        if pos == 0 and i > 0:
            c.showPage()
        if dibujar is None:
            continue
        nombre_form = f"pedido_{i}"
        c.beginForm(nombre_form, 0, 0, PAGE_W, PAGE_H)
        dibujar(c)
        c.endForm()
        c.saveState()
        c.translate(pos * hoja_w / PEDIDOS_POR_HOJA, hoja_h - PAGE_H * escala)
        c.scale(escala, escala)
        c.doForm(nombre_form)
        c.restoreState()
        if pos == 0 and i + 1 < len(slots) and slots[i + 1] is not None:
            _linea_corte(c, hoja_w / PEDIDOS_POR_HOJA, hoja_h)
    c.save()
    return buf.getvalue(), len(pedidos)


# ---------------------------------------------------------------------------
# Listado del día
# ---------------------------------------------------------------------------


def _estudios_texto_lab(sol: SolicitudExamen) -> str:
    ped = construir_pedido_clinico(sol, componentes_basicos=set())
    nombres = [
        lbl
        for lbl, _, cod in (*FORM_CLINICO_IZQ, *FORM_CLINICO_DER)
        if cod and cod in ped.marcados
    ]
    nombres.extend(ped.otros)
    return ", ".join(nombres) or "—"


def _estudios_texto_micro(est: EstudioMicrobiologia) -> str:
    partes = []
    if est.tipo_cultivo_id and est.tipo_cultivo:
        partes.append(est.tipo_cultivo.nombre or est.tipo_cultivo.codigo)
    elif (est.tipo_estudio or "").strip():
        partes.append(est.tipo_estudio.strip())
    if est.tipo_muestra_micro_id and est.tipo_muestra_micro:
        partes.append(f"Muestra: {est.tipo_muestra_micro.nombre}")
    return " · ".join(p for p in partes if p) or "—"


def _origen_extraccion_listado(obj: SolicitudExamen | EstudioMicrobiologia) -> str:
    """Lugar / procedencia de extracción para la columna Origen del listado."""
    if isinstance(obj, SolicitudExamen):
        from laboratorio.models_catalog import Muestra
        from laboratorio.services_etiqueta_muestra import (
            resolver_lugar_etiqueta_desde_solicitud,
        )

        for lugar in (
            Muestra.objects.filter(solicitud_id=obj.pk)
            .exclude(lugar_extraccion__isnull=True)
            .exclude(lugar_extraccion="")
            .values_list("lugar_extraccion", flat=True)[:1]
        ):
            if (lugar or "").strip():
                return lugar.strip()
        return resolver_lugar_etiqueta_desde_solicitud(obj) or "—"

    from laboratorio.services_etiqueta_microbiologia import resolver_lugar_etiqueta_estudio

    return (resolver_lugar_etiqueta_estudio(obj) or "").strip() or "—"


def generar_listado_ordenes_dia_pdf_bytes(
    items: list[ItemImpresion], fecha_label: str = ""
) -> tuple[bytes, int]:
    objs = [obj for obj in _cargar_objetos(items) if getattr(obj, "estado", None) != "CANCELADO"]
    if not objs:
        raise ImpresionOrdenesError("No hay órdenes para imprimir.")
    buf = BytesIO()
    page = landscape(A4)
    doc = SimpleDocTemplate(
        buf,
        pagesize=page,
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=24 * mm,
        bottomMargin=12 * mm,
        title="Órdenes del día",
    )
    st_h = ParagraphStyle("h", fontName=FONT_B, fontSize=8, leading=10, textColor=colors.white)
    st_c = ParagraphStyle("c", fontName=FONT, fontSize=8, leading=10)
    st_cb = ParagraphStyle("cb", parent=st_c, fontName=FONT_B)

    def P(text: str, style=st_c) -> Paragraph:
        t = (text or "—").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return Paragraph(t, style)

    header = [
        P("Pedido", st_h), P("Paciente", st_h),
        P("DNI", st_h), P("Obra social", st_h), P("Origen", st_h), P("Médico", st_h),
        P("Estudios solicitados", st_h),
    ]
    rows = [header]
    from laboratorio.obra_social import obra_social_efectiva

    for idx, obj in enumerate(objs, start=1):
        nombre, dni = _fmt_paciente(obj.paciente)
        os_txt, afil = obra_social_efectiva(obj)
        if afil:
            os_txt = f"{os_txt} · {afil}" if os_txt else afil
        origen = _origen_extraccion_listado(obj)
        if isinstance(obj, SolicitudExamen):
            medico = _fmt_medico(obj.medico_interno, obj.medico_externo_nombre or "")
            estudios = _estudios_texto_lab(obj)
        else:
            medico = _fmt_medico(obj.medico_interno, obj.medico_externo_nombre or "")
            estudios = _estudios_texto_micro(obj)
        # Índice del día como ayuda visual delante del número (sin columna aparte).
        pedido_txt = f"{idx} · {obj.numero or f'#{obj.pk}'}"
        rows.append([
            P(pedido_txt, st_cb), P(nombre, st_cb),
            P(dni), P(os_txt or "—"), P(origen), P(medico), P(estudios),
        ])
    # Sin columna "#"; el índice va en Pedido. Origen antes de Médico (~277 mm).
    widths = [34, 48, 20, 34, 32, 36, 73]
    table = Table(rows, colWidths=[w * mm for w in widths], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3A6E")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F5F9")]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#C9CED8")),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]))

    generado = timezone.localtime(timezone.now()).strftime("%d/%m/%Y %H:%M")
    titulo = "Órdenes del día" + (f" — {fecha_label}" if fecha_label else "")
    total = len(objs)

    def _decorar(cv: rl_canvas.Canvas, _doc) -> None:
        w, h = page
        cv.saveState()
        path = LABORATORIO_STATIC / (INFORME_LAB_CONFIG.get("logo") or "icpl_logo.png")
        if path.is_file():
            try:
                cv.drawImage(
                    ImageReader(str(path)), 10 * mm, h - 20 * mm, width=34 * mm,
                    height=14 * mm, preserveAspectRatio=True, anchor="w", mask="auto",
                )
            except Exception:
                pass
        cv.setFont(FONT_B, 13)
        cv.drawCentredString(w / 2, h - 12 * mm, titulo)
        cv.setFont(FONT, 8.5)
        cv.setFillColor(colors.HexColor("#555555"))
        cv.drawCentredString(w / 2, h - 17 * mm, f"{INFORME_LAB_CONFIG.get('titulo', '')} · {total} orden(es)")
        cv.drawString(10 * mm, 6 * mm, f"Generado: {generado}")
        cv.drawRightString(w - 10 * mm, 6 * mm, f"Página {cv.getPageNumber()}")
        cv.restoreState()

    doc.build([Spacer(1, 1 * mm), table], onFirstPage=_decorar, onLaterPages=_decorar)
    return buf.getvalue(), total


def auditar_impresion_ordenes(
    *, actor, accion: str, items: Iterable[ItemImpresion], view: str, extra: dict | None = None
) -> None:
    items = list(items)
    log_event(
        action="UPDATE",
        actor=actor,
        entity_type="laboratorio.ImpresionOrdenes",
        entity_repr="laboratorio.ImpresionOrdenes",
        after=None,
        module="laboratorio",
        metadata={
            "accion": accion,
            "solicitud_ids": [i.id for i in items if i.tipo == TIPO_LAB],
            "estudio_micro_ids": [i.id for i in items if i.tipo == TIPO_MICRO],
            "view": view,
            **(extra or {}),
        },
    )
