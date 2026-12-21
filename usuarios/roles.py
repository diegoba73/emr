"""Constantes de roles de aplicación — fuente única para permisos EMR."""

from __future__ import annotations

ROLES_ESTUDIO_COMPLEMENTARIO = frozenset({
    'kinesiologo',
    'radiologo',
    'ecografista',
    'fonoaudiologo',
})

# Operadores LIMS: técnico (laboratorio) y bioquímico.
# Misma capacidad operativa; la única diferencia es validar (ver ROLES_LIMS_VALIDAR).
ROLES_LIMS_OPERADOR = frozenset({
    'laboratorio',
    'bioquimico',
})

# Secretaría institucional (EMR agenda/recepción/guardia) vs secretaría laboratorio.
ROLES_SECRETARIA_INSTITUCIONAL = frozenset({
    'secretaria',
})

# Secretaría de laboratorio: menú LIMS + Estadísticas; permisos = secretaría EMR + LIMS write.
ROLES_SECRETARIA_LAB = frozenset({
    'secretaria_lab',
})

# Ambas secretarías: pacientes/médicos/profesionales y capacidades EMR compartidas en API.
ROLES_SECRETARIA_EMR = frozenset({
    *ROLES_SECRETARIA_INSTITUCIONAL,
    *ROLES_SECRETARIA_LAB,
})

# Escritura operativa LIMS (toma, carga, recepción, catálogos editables).
# Incluye técnico, bioquímico y secretaría lab (sin validar).
ROLES_LIMS_WRITE = frozenset({
    'admin',
    *ROLES_LIMS_OPERADOR,
    *ROLES_SECRETARIA_LAB,
})

# Liberación clínica de resultados / informe (Fase A).
# Única diferencia vs técnico laboratorio: solo bioquímico (+ admin) valida.
ROLES_LIMS_VALIDAR = frozenset({
    'admin',
    'bioquimico',
})

# Ambas secretarías: ver/bajar/enviar informes LIMS/micro cuando están liberados (FINALIZADO / VALIDADO).
ROLES_SECRETARIA_ENTREGA_INFORME = frozenset({
    *ROLES_SECRETARIA_EMR,
})

# Fusión de fichas de paciente duplicadas (mueve todos los registros y borra la copia).
ROLES_FUSION_PACIENTES = frozenset({
    'admin',
    *ROLES_SECRETARIA_LAB,
})

# Lectura operativa de pacientes y agenda (sin acceso clínico EMR completo).
ROLES_LECTURA_OPERATIVA = frozenset({
    *ROLES_LIMS_OPERADOR,
    *ROLES_ESTUDIO_COMPLEMENTARIO,
})

ROLES_AGENDA_TURNOS_LECTURA = frozenset({
    'enfermeria',
    *ROLES_LECTURA_OPERATIVA,
})

# Lectura de catálogos LIMS (exámenes, tipos de muestra, micro catálogos).
ROLES_LIMS_CATALOG_READ = frozenset({
    'admin',
    *ROLES_LIMS_OPERADOR,
    'medico',
    *ROLES_SECRETARIA_LAB,
    'enfermeria',
})

# Enfermería: lectura operativa limitada de órdenes LIMS (secretaría lab ya es LIMS write).
ROLES_LIMS_OPERATIVA_LIMITADA = frozenset({
    'enfermeria',
})

# Legacy: estados que antes limitaban listados de secretaría/enfermería.
ESTADOS_LIMS_OPERATIVA_LIMITADA = frozenset({
    'PENDIENTE',
    'FINALIZADO',
})

# Roles que no deben escalar a PHI EMR global aunque tengan is_staff=True.
ROLES_SIN_BYPASS_EMR_STAFF = frozenset({
    *ROLES_LIMS_OPERADOR,
    *ROLES_ESTUDIO_COMPLEMENTARIO,
})

# Internación: lectura (incluye kinesiólogo y operadores LIMS: ven camas, no admiten ni dan alta).
ROLES_INTERNACION = frozenset({
    'admin',
    'medico',
    'enfermeria',
    *ROLES_SECRETARIA_EMR,
    'kinesiologo',
    *ROLES_LIMS_OPERADOR,
})

# Carga de hojas médicas de internación (indicaciones, medicación, ingreso HC, SOAP).
ROLES_HC_MEDICO = frozenset({
    'admin',
    'medico',
})

# Controles, balance hídrico y notas de enfermería.
ROLES_HC_ENFERMERIA = frozenset({
    'admin',
    'enfermeria',
})

# Hoja de kinesiología.
ROLES_HC_KINESIOLOGIA = frozenset({
    'admin',
    'kinesiologo',
})

# Ingreso, edición de episodio e infraestructura (camas/sectores): sin secretaría.
ROLES_INTERNACION_CLINICA = frozenset({
    'admin',
    'medico',
    'enfermeria',
})

# Alta de internación: solo médico y admin.
ROLES_INTERNACION_ALTA = frozenset({
    'admin',
    'medico',
})

# Alta de gestión (administrativa, la otorga la obra social): secretarías y admin.
ROLES_INTERNACION_ALTA_GESTION = frozenset({
    'admin',
    *ROLES_SECRETARIA_EMR,
})

# Estadísticas LIMS (volúmenes / % por período).
ROLES_ESTADISTICAS_LIMS = frozenset({
    'admin',
    'bioquimico',
    *ROLES_SECRETARIA_LAB,
})


def normalize_rol(user_or_str) -> str:
    if hasattr(user_or_str, 'rol'):
        return (getattr(user_or_str, 'rol', '') or '').lower()
    return (user_or_str or '').lower()


def es_rol_estudio_complementario(user_or_str) -> bool:
    return normalize_rol(user_or_str) in ROLES_ESTUDIO_COMPLEMENTARIO


def es_lectura_operativa(user_or_str) -> bool:
    return normalize_rol(user_or_str) in ROLES_LECTURA_OPERATIVA


def es_agenda_turnos_lectura(user_or_str) -> bool:
    return normalize_rol(user_or_str) in ROLES_AGENDA_TURNOS_LECTURA


def es_operador_lims(user_or_str) -> bool:
    return normalize_rol(user_or_str) in ROLES_LIMS_OPERADOR


def puede_escribir_lims(user_or_str) -> bool:
    return normalize_rol(user_or_str) in ROLES_LIMS_WRITE


def puede_validar_lims(user_or_str) -> bool:
    return normalize_rol(user_or_str) in ROLES_LIMS_VALIDAR


def es_secretaria_emr(user_or_str) -> bool:
    return normalize_rol(user_or_str) in ROLES_SECRETARIA_EMR


def es_secretaria_institucional(user_or_str) -> bool:
    return normalize_rol(user_or_str) in ROLES_SECRETARIA_INSTITUCIONAL


def es_secretaria_lab(user_or_str) -> bool:
    return normalize_rol(user_or_str) in ROLES_SECRETARIA_LAB


def puede_ver_estadisticas_lims(user_or_str) -> bool:
    return normalize_rol(user_or_str) in ROLES_ESTADISTICAS_LIMS
