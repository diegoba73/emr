from rest_framework import permissions

from usuarios.roles import (
    ROLES_ESTUDIO_COMPLEMENTARIO,
    ROLES_HC_MEDICO,
    ROLES_INTERNACION,
    ROLES_INTERNACION_ALTA,
    ROLES_INTERNACION_ALTA_GESTION,
    ROLES_INTERNACION_CLINICA,
    ROLES_LIMS_CATALOG_READ,
    ROLES_LIMS_OPERADOR,
    ROLES_LIMS_OPERATIVA_LIMITADA,
    ROLES_LIMS_VALIDAR,
    ROLES_LIMS_WRITE,
    ROLES_SECRETARIA_EMR,
    ROLES_SECRETARIA_ENTREGA_INFORME,
    ROLES_SECRETARIA_INSTITUCIONAL,
    ROLES_SECRETARIA_LAB,
    ROLES_SIN_BYPASS_EMR_STAFF,
)


def get_normalized_role(user):
    """Normaliza `User.rol` a minúsculas; cadena vacía si no hay usuario autenticado."""
    if not user or not getattr(user, 'is_authenticated', False):
        return ''
    return str(getattr(user, 'rol', '') or '').lower()


class LimsCatalogReadPermission(permissions.BasePermission):
    """
    Lectura de catálogos LIMS (tipos de muestra, exámenes, paneles).
    Roles: admin, laboratorio, médico, secretaría, enfermería (+ superuser).
    Sin acceso: anónimo y paciente. Los ViewSets son ReadOnly; métodos no seguros se niegan.
    """
    _roles_read = ROLES_LIMS_CATALOG_READ

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        if request.method in permissions.SAFE_METHODS:
            return role in self._roles_read
        return False


class _LimsCatalogoLecturaEscrituraPermission(permissions.BasePermission):
    """
    Política común de catálogos LIMS: lectura por `_roles_read`; POST/PUT/PATCH por
    `_roles_write`; DELETE denegado (salvo superuser). Cada subclase fija sus roles.
    """

    _roles_read = ROLES_LIMS_CATALOG_READ
    _roles_write = ROLES_LIMS_WRITE

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        if request.method in permissions.SAFE_METHODS:
            return role in self._roles_read
        if request.method in ('POST', 'PUT', 'PATCH'):
            return role in self._roles_write
        return False


class LimsTipoMuestraCatalogPermission(_LimsCatalogoLecturaEscrituraPermission):
    """
    Catálogo de tipos de muestra LIMS (sangre, orina, etc.).
    Lectura: roles clínicos con acceso LIMS. Escritura: admin, laboratorio y bioquímico.
    """

    _roles_read = ROLES_LIMS_CATALOG_READ
    _roles_write = ROLES_LIMS_WRITE


class LimsTipoExamenCatalogPermission(_LimsCatalogoLecturaEscrituraPermission):
    """
    Catálogo de tipos de examen LIMS.
    Lectura: roles clínicos con acceso LIMS. Escritura: admin, laboratorio y bioquímico.
    """

    _roles_read = ROLES_LIMS_CATALOG_READ
    _roles_write = ROLES_LIMS_WRITE


def usuario_puede_ver_solicitud_lims(user, solicitud) -> bool:
    """True si el usuario puede leer la orden LIMS (list/retrieve).

    Admin, operadores LIMS, médico, secretaría y enfermería: todas las órdenes
    en cualquier estado. Paciente: solo las propias.
    PDF / envío del informe: solo FINALIZADO.
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True

    role = get_normalized_role(user)
    if role in ROLES_LIMS_WRITE:
        return True

    if (
        role in ROLES_LIMS_OPERATIVA_LIMITADA
        or role in ROLES_SECRETARIA_ENTREGA_INFORME
        or role == 'medico'
    ):
        return True

    if role == 'paciente':
        try:
            return solicitud.paciente_id == user.paciente.id
        except Exception:
            return False

    return False


def usuario_puede_ver_estudio_micro(user, estudio) -> bool:
    """True si el usuario puede leer el estudio de microbiología (ficha / timeline).

    Misma audiencia de lectura que órdenes clínicas LIMS (sin filtro de estado).
    El listado/sidebar operativo de micro es solo LIMS (el médico no lo ve).
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True

    role = get_normalized_role(user)
    if role in ROLES_LIMS_WRITE:
        return True
    if (
        role in ROLES_LIMS_OPERATIVA_LIMITADA
        or role in ROLES_SECRETARIA_ENTREGA_INFORME
        or role == 'medico'
    ):
        return True
    return False


def es_secretaria_entrega_lab(user) -> bool:
    """Compatibilidad: secretaría ya tiene lectura clínica, no modo exclusivo de entrega."""
    return False


# Estados en los que el laboratorio ya comunicó resultados (parcial o definitivo).
ESTADOS_RESULTADOS_INFORMADOS = ('INFORMADO_PARCIAL', 'FINALIZADO')


def usuario_ve_resultados_sin_informar(user) -> bool:
    """Personal de laboratorio (``ROLES_LIMS_WRITE``) y superusuario.

    El resto de los roles solo ve valores ya informados por el laboratorio.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    return bool(user.is_superuser) or get_normalized_role(user) in ROLES_LIMS_WRITE


def usuario_puede_ver_resultados_lims(user, solicitud) -> bool:
    """True si el usuario puede ver valores de resultados / análisis longitudinal.

    Laboratorio: siempre. Fuera del laboratorio (médico, enfermería, secretaría
    institucional, paciente): solo con la orden INFORMADO_PARCIAL o FINALIZADO;
    lo guardado sin informar no se expone.
    """
    if es_secretaria_entrega_lab(user):
        return False
    if not usuario_puede_ver_solicitud_lims(user, solicitud):
        return False
    return (
        usuario_ve_resultados_sin_informar(user)
        or getattr(solicitud, 'estado', None) in ESTADOS_RESULTADOS_INFORMADOS
    )


def usuario_puede_ver_resultados_micro(user, estudio) -> bool:
    """Datos de resultado de micro (orina, fresco, cultivo) del estudio.

    Laboratorio: siempre. Resto: estudio VALIDADO/INFORMADO, o con informe
    PRELIMINAR emitido o FINAL validado.
    """
    if not usuario_puede_ver_estudio_micro(user, estudio):
        return False
    if usuario_ve_resultados_sin_informar(user):
        return True
    if estudio.estado in ('VALIDADO', 'INFORMADO'):
        return True
    return any(
        (inf.tipo, inf.estado) in (('PRELIMINAR', 'EMITIDO'), ('FINAL', 'VALIDADO'))
        for inf in estudio.informes.all()
    )


# Roles que pueden descargar/enviar informe parcial (clínica) o preliminar (micro).
# Paciente y enfermería quedan fuera del parcial entregable.
ROLES_INFORME_PARCIAL = frozenset({
    'admin',
    *ROLES_LIMS_OPERADOR,
    'medico',
    *ROLES_SECRETARIA_LAB,
})


def _rol_informe_parcial(user) -> bool:
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    return get_normalized_role(user) in ROLES_INFORME_PARCIAL


def usuario_puede_descargar_informe_lims(user, solicitud) -> bool:
    """PDF LIMS: FINALIZADO (todos con lectura) o INFORMADO_PARCIAL (roles parcial)."""
    if not usuario_puede_ver_solicitud_lims(user, solicitud):
        return False
    estado = getattr(solicitud, 'estado', None)
    if estado == 'FINALIZADO':
        if user.is_superuser:
            return True
        role = get_normalized_role(user)
        if role in ROLES_LIMS_WRITE:
            return True
        if role in (
            *ROLES_LIMS_OPERATIVA_LIMITADA,
            *ROLES_SECRETARIA_ENTREGA_INFORME,
            'medico',
            'paciente',
        ):
            return True
        return False
    if estado == 'INFORMADO_PARCIAL':
        return _rol_informe_parcial(user)
    return False


def usuario_puede_enviar_informe_lims(user, solicitud) -> bool:
    """Enviar PDF: FINALIZADO (LIMS + ambas secretarías) o INFORMADO_PARCIAL (lab/roles parcial)."""
    if not usuario_puede_ver_solicitud_lims(user, solicitud):
        return False
    estado = getattr(solicitud, 'estado', None)
    if estado == 'FINALIZADO':
        if user.is_superuser:
            return True
        role = get_normalized_role(user)
        if role in ROLES_LIMS_WRITE:
            return True
        return role in ROLES_SECRETARIA_ENTREGA_INFORME
    if estado == 'INFORMADO_PARCIAL':
        return _rol_informe_parcial(user)
    return False


def usuario_puede_operar_informe_micro(user) -> bool:
    """Crear / editar / emitir / anular / validar informes de microbiología.

    Solo bioquímico y admin (misma regla que validar en Lab. Clínico).
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    return get_normalized_role(user) in ROLES_LIMS_VALIDAR


def usuario_puede_ver_contenido_informe_micro(user, informe) -> bool:
    """Contenido del informe micro.

    Bioquímico/admin: siempre (borrador, emitido, validado, anulado).
    Roles parcial (lab/médico/secretaría): FINAL VALIDADO o PRELIMINAR EMITIDO
    (si aún no hay FINAL VALIDADO activo).
    Enfermería: solo FINAL VALIDADO.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    role = get_normalized_role(user)
    if role in ROLES_LIMS_VALIDAR:
        return True

    estado = getattr(informe, 'estado', None)
    tipo = getattr(informe, 'tipo', None)

    if estado == 'VALIDADO' and tipo == 'FINAL':
        return role in ('laboratorio', 'enfermeria', 'medico', *ROLES_SECRETARIA_LAB)

    if (
        tipo == 'PRELIMINAR'
        and estado == 'EMITIDO'
        and role in ROLES_INFORME_PARCIAL
    ):
        # Si ya hay final validado, el preliminar no se ofrece (debe estar anulado).
        from laboratorio.models_microbiologia import InformeMicrobiologia

        if InformeMicrobiologia.objects.filter(
            estudio_id=informe.estudio_id,
            tipo='FINAL',
            estado='VALIDADO',
        ).exists():
            return False
        return True

    return False


def usuario_puede_descargar_informe_micro(user, estudio) -> bool:
    """PDF micro: FINAL VALIDADO/EMITIDO (según rol) o PRELIMINAR EMITIDO (roles parcial)."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    role = get_normalized_role(user)

    if role not in (
        *ROLES_LIMS_WRITE,
        *ROLES_LIMS_OPERATIVA_LIMITADA,
        *ROLES_SECRETARIA_ENTREGA_INFORME,
        'medico',
    ):
        return False

    from laboratorio.models_microbiologia import InformeMicrobiologia

    # Definitivo vigente.
    estados_final = ('EMITIDO', 'VALIDADO') if role in ROLES_LIMS_VALIDAR else ('VALIDADO',)
    if InformeMicrobiologia.objects.filter(
        estudio_id=estudio.pk,
        tipo='FINAL',
        estado__in=estados_final,
    ).exists():
        return True

    # Preliminar emitido solo para roles de informe parcial (no enfermería).
    if role in ROLES_INFORME_PARCIAL and InformeMicrobiologia.objects.filter(
        estudio_id=estudio.pk,
        tipo='PRELIMINAR',
        estado='EMITIDO',
    ).exists():
        return True

    return False


def usuario_puede_enviar_informe_micro(user, estudio) -> bool:
    """Envío micro: FINAL VALIDADO (LIMS+ambas secretarías) o PRELIMINAR EMITIDO (lab/parcial)."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    role = get_normalized_role(user)

    from laboratorio.models_microbiologia import InformeMicrobiologia

    if InformeMicrobiologia.objects.filter(
        estudio_id=estudio.pk,
        tipo='FINAL',
        estado='VALIDADO',
    ).exists():
        return role in (*ROLES_LIMS_WRITE, *ROLES_SECRETARIA_ENTREGA_INFORME)

    if InformeMicrobiologia.objects.filter(
        estudio_id=estudio.pk,
        tipo='PRELIMINAR',
        estado='EMITIDO',
    ).exists():
        return role in ROLES_INFORME_PARCIAL

    return False


_LIMS_SOLICITUD_READ_ROLES = frozenset({
    'admin',
    *ROLES_LIMS_OPERADOR,
    'medico',
    *ROLES_SECRETARIA_ENTREGA_INFORME,
    'enfermeria',
    'paciente',
})


class LimsSolicitudExamenPermission(permissions.BasePermission):
    """
    Permisos para SolicitudExamenViewSet.
    Carga/toma: operadores LIMS. Validar/liberar: solo bioquímico y admin.
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True

        role = get_normalized_role(request.user)
        action = getattr(view, 'action', None)

        if action == 'list':
            return role in _LIMS_SOLICITUD_READ_ROLES
        if action == 'create':
            # Confirmación médica multi-material: solo POST /lab/pedidos-completos/.
            # Create granular: laboratorio / bioquímico / admin (mostrador lab).
            return role in ROLES_LIMS_WRITE
        if action == 'agregar_examenes':
            # Lab/bio/admin: amplia. Médico/secretaría: solo PENDIENTE sin etiquetas
            # (enforce en agregar_examenes_a_solicitud).
            return role in (*ROLES_LIMS_WRITE, 'medico', *ROLES_SECRETARIA_LAB)
        if action == 'quitar_examenes':
            return role in ROLES_LIMS_WRITE
        if action == 'orden_abierta':
            return role in (*ROLES_LIMS_WRITE, 'medico', *ROLES_SECRETARIA_LAB, 'enfermeria')
        if action == 'restricciones_ensayos':
            return role in (*ROLES_LIMS_WRITE, 'medico', *ROLES_SECRETARIA_LAB)
        if action == 'alertas_frecuencia':
            return role in ROLES_LIMS_WRITE
        if action == 'repeticion_control':
            return role in (*ROLES_LIMS_WRITE, 'medico', *ROLES_SECRETARIA_LAB)
        if action == 'marcar_derivacion':
            return role in ROLES_LIMS_WRITE
        if action in ('retrieve', 'update', 'partial_update', 'destroy'):
            if action == 'retrieve' and role in _LIMS_SOLICITUD_READ_ROLES:
                return True
            if action in ('update', 'partial_update') and role in ROLES_LIMS_WRITE:
                return True
            if action == 'destroy' and role == 'admin':
                return True
            return False
        if action == 'cargar_resultados':
            return role in ROLES_LIMS_WRITE
        if action == 'talla_fge':
            # Talla para FGe (CKiD U25): mismo alcance que carga de resultados.
            return role in ROLES_LIMS_WRITE
        if action == 'tomar_muestra':
            return role in ROLES_LIMS_WRITE
        if action == 'enviar_informe':
            # Definitivo: LIMS + ambas secretarías. Parcial: también médico (object permission filtra).
            return role in (*ROLES_LIMS_WRITE, *ROLES_SECRETARIA_ENTREGA_INFORME, 'medico')
        if action in ('finalizar', 'validar', 'desvalidar'):
            return role in ROLES_LIMS_VALIDAR
        if action == 'cancelar':
            return role in ROLES_LIMS_WRITE
        if action == 'cambiar_paciente':
            # Mismo alcance que editar cabecera (update): operadores LIMS + secretaría lab.
            return role in ROLES_LIMS_WRITE
        if action == 'tubos_preview':
            return role in (*ROLES_LIMS_WRITE, 'medico', *ROLES_SECRETARIA_LAB)
        if action == 'etiqueta':
            return role in ROLES_LIMS_WRITE
        if action == 'etiquetas_muestras':
            return role in ROLES_LIMS_WRITE
        if action == 'talon_pdf':
            return role in ROLES_LIMS_WRITE
        if action == 'informe_pdf':
            return role in _LIMS_SOLICITUD_READ_ROLES
        if action == 'analisis_longitudinal':
            return role in _LIMS_SOLICITUD_READ_ROLES
        if action == 'historial_analitos':
            return role in _LIMS_SOLICITUD_READ_ROLES
        if action == 'sugerir_conclusion_hemograma':
            return role in ROLES_LIMS_WRITE
        if action == 'sugerir_interpretacion':
            return role in _LIMS_SOLICITUD_READ_ROLES
        if action == 'orden_informe':
            return role in ROLES_LIMS_WRITE
        if action == 'estado_obra_social':
            return role in ROLES_LIMS_WRITE
        return False

    def has_object_permission(self, request, view, obj):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True

        role = get_normalized_role(request.user)
        action = getattr(view, 'action', None)

        if action == 'retrieve':
            return usuario_puede_ver_solicitud_lims(request.user, obj)

        if action in ('update', 'partial_update', 'cambiar_paciente'):
            return role in ROLES_LIMS_WRITE

        if action == 'destroy':
            return role == 'admin'

        if action == 'cargar_resultados':
            return role in ROLES_LIMS_WRITE

        if action == 'talla_fge':
            return role in ROLES_LIMS_WRITE

        if action == 'tomar_muestra':
            return role in ROLES_LIMS_WRITE

        if action == 'enviar_informe':
            return usuario_puede_enviar_informe_lims(request.user, obj)

        if action == 'agregar_examenes':
            if role in ROLES_LIMS_WRITE:
                return True
            if role == 'medico' or role in ROLES_SECRETARIA_LAB:
                return usuario_puede_ver_solicitud_lims(request.user, obj)
            return False

        if action == 'quitar_examenes':
            return role in ROLES_LIMS_WRITE

        if action == 'alertas_frecuencia':
            return role in ROLES_LIMS_WRITE

        if action == 'marcar_derivacion':
            return role in ROLES_LIMS_WRITE

        if action in ('finalizar', 'validar', 'desvalidar'):
            return role in ROLES_LIMS_VALIDAR

        if action == 'cancelar':
            return role in ROLES_LIMS_WRITE

        if action == 'tubos_preview':
            return usuario_puede_ver_solicitud_lims(request.user, obj)

        if action == 'etiqueta':
            return role in ROLES_LIMS_WRITE

        if action == 'etiquetas_muestras':
            return role in ROLES_LIMS_WRITE

        if action == 'talon_pdf':
            return role in ROLES_LIMS_WRITE

        if action == 'informe_pdf':
            return usuario_puede_descargar_informe_lims(request.user, obj)

        if action == 'analisis_longitudinal':
            return usuario_puede_ver_resultados_lims(request.user, obj)

        if action == 'historial_analitos':
            return usuario_puede_ver_resultados_lims(request.user, obj)

        if action == 'sugerir_conclusion_hemograma':
            return role in ROLES_LIMS_WRITE

        if action == 'sugerir_interpretacion':
            return usuario_puede_ver_resultados_lims(request.user, obj)

        if action == 'orden_informe':
            return role in ROLES_LIMS_WRITE

        if action == 'estado_obra_social':
            return role in ROLES_LIMS_WRITE

        return False


class IsSecretariaOrAdmin(permissions.BasePermission):
    """
    Permiso para secretarias y administradores
    """
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        
        # Los superusuarios siempre tienen acceso
        if request.user.is_superuser:
            return True
        
        # Verificar si el usuario está en el grupo Secretarias o es secretaría EMR
        role = get_normalized_role(request.user)
        return (
            request.user.groups.filter(name='Secretarias').exists()
            or role == 'admin'
            or role in ROLES_SECRETARIA_EMR
        )

class CanManageAgendaMedica(permissions.BasePermission):
    """Configuración de horarios y excepciones: secretaría EMR o administración."""
    def has_permission(self, request, view):
        user = request.user
        role = get_normalized_role(user)
        return bool(user.is_authenticated and (
            user.is_superuser or role == 'admin' or role in ROLES_SECRETARIA_EMR
        ))


class IsMedicoOrAdmin(permissions.BasePermission):
    """
    Permiso para médicos y administradores
    """
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        
        # Los superusuarios siempre tienen acceso
        if request.user.is_superuser:
            return True
        
        # Verificar si el usuario está en el grupo Médicos o es médico
        return (request.user.groups.filter(name='Médicos').exists() or 
                get_normalized_role(request.user) in ('medico', 'admin'))


class ProcedimientoCatalogoPermission(permissions.BasePermission):
    """Lectura para operadores del módulo Estudios; escritura médico/admin."""

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        rol = get_normalized_role(request.user)
        if request.method in permissions.SAFE_METHODS:
            if rol == 'admin':
                return True
            return rol in (
                'medico',
                *ROLES_SECRETARIA_EMR,
                'enfermeria',
                *ROLES_ESTUDIO_COMPLEMENTARIO,
            ) or request.user.groups.filter(name='Médicos').exists()
        return (
            request.user.groups.filter(name='Médicos').exists()
            or rol in ('medico', 'admin')
        )


class CirugiaCatalogoPermission(permissions.BasePermission):
    """Lectura autenticada (no LIMS); escritura solo admin/superuser."""

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        rol = get_normalized_role(request.user)
        if request.method in permissions.SAFE_METHODS:
            if request.user.is_superuser or rol == 'admin':
                return True
            return rol in (
                'medico',
                *ROLES_SECRETARIA_EMR,
                'enfermeria',
                *ROLES_ESTUDIO_COMPLEMENTARIO,
            )
        if request.user.is_superuser:
            return True
        return rol == 'admin'

class IsMedicoOrEnfermeriaOrAdmin(permissions.BasePermission):
    """
    Permiso para médicos, enfermería y administradores
    """
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        
        # Los superusuarios siempre tienen acceso
        if request.user.is_superuser:
            return True
        
        # Verificar si el usuario tiene rol apropiado
        user_rol = getattr(request.user, 'rol', None)
        if not user_rol:
            return False
        
        # Normalizar a minúsculas para comparación
        user_rol = str(user_rol).lower()
        return user_rol in ['medico', 'enfermeria', 'admin']


class IsInternacionStaff(permissions.BasePermission):
    """Lectura/listado de internación: médico, enfermería, admin, secretaría, kine y LIMS.

    Escritura (ingreso/alta/infra) va por IsInternacionClinica / IsInternacionAlta.
    Médicos con ámbito solo ambulatorio no acceden.
    Sedes: CEHTA e ICPL tienen capacidad de lectura; escritura solo ICPL (o sin filtro).
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        from medicos.ambito import user_medico_es_solo_ambulatorio
        from usuarios.sedes import usuario_tiene_capacidad
        if user_medico_es_solo_ambulatorio(request.user):
            return False
        if not usuario_tiene_capacidad(request.user, 'internacion'):
            return False
        return get_normalized_role(request.user) in ROLES_INTERNACION


class IsInternacionClinica(permissions.BasePermission):
    """Ingreso, edición e infraestructura de internación: médico, enfermería y admin.

    Requiere capacidad de sede ``internacion_escritura`` (CEHTA solo lectura).
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        from medicos.ambito import user_medico_es_solo_ambulatorio
        from usuarios.sedes import usuario_tiene_capacidad
        if user_medico_es_solo_ambulatorio(request.user):
            return False
        if not usuario_tiene_capacidad(request.user, 'internacion_escritura'):
            return False
        return get_normalized_role(request.user) in ROLES_INTERNACION_CLINICA


class IsInternacionAlta(permissions.BasePermission):
    """Alta de internación: solo médico y admin.

    Requiere capacidad de sede ``internacion_escritura`` (CEHTA solo lectura).
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        from medicos.ambito import user_medico_es_solo_ambulatorio
        from usuarios.sedes import usuario_tiene_capacidad
        if user_medico_es_solo_ambulatorio(request.user):
            return False
        if not usuario_tiene_capacidad(request.user, 'internacion_escritura'):
            return False
        return get_normalized_role(request.user) in ROLES_INTERNACION_ALTA


class IsInternacionAltaGestion(permissions.BasePermission):
    """Alta de gestión (administrativa) de internación: secretarías y admin.

    Requiere capacidad de sede ``internacion_escritura`` (CEHTA solo lectura).
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        from usuarios.sedes import usuario_tiene_capacidad
        if not usuario_tiene_capacidad(request.user, 'internacion_escritura'):
            return False
        return get_normalized_role(request.user) in ROLES_INTERNACION_ALTA_GESTION


class IsInternacionHcMedico(permissions.BasePermission):
    """Evolución SOAP / hojas médicas de internación.

    Requiere capacidad de sede ``internacion_escritura`` (CEHTA solo lectura).
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        from medicos.ambito import user_medico_es_solo_ambulatorio
        from usuarios.sedes import usuario_tiene_capacidad
        if user_medico_es_solo_ambulatorio(request.user):
            return False
        if not usuario_tiene_capacidad(request.user, 'internacion_escritura'):
            return False
        return get_normalized_role(request.user) in ROLES_HC_MEDICO


class ConsultaPermission(permissions.BasePermission):
    """Lectura de consultas: cualquier usuario autenticado (filtrado en queryset).
    Escritura: médico, enfermería o admin.
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        checker = IsMedicoOrEnfermeriaOrAdmin()
        return checker.has_permission(request, view)


_ROLES_SIN_ACCESO_EMR_STAFF = ROLES_SIN_BYPASS_EMR_STAFF


def emr_staff_or_admin_global(user) -> bool:
    """Bypass staff/superuser para operaciones EMR globales.

    Operadores LIMS suelen tener ``is_staff=True``; no deben leer PHI EMR general.
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    role = get_normalized_role(user)
    if role in _ROLES_SIN_ACCESO_EMR_STAFF:
        return False
    return bool(user.is_staff or role == 'admin')


def _atencion_is_staff_or_admin(user) -> bool:
    return emr_staff_or_admin_global(user)


def _atencion_user_medico(user):
    from archivos_medicos.access import get_medico_perfil

    return get_medico_perfil(user)


def _atencion_user_paciente(user):
    try:
        return user.paciente
    except Exception:
        return None


def _atencion_for_permission_obj(obj):
    """Normaliza el objeto de permiso a ``Atencion`` (p. ej. evolución o consulta ambulatoria)."""
    from turnos.models import Atencion
    if isinstance(obj, Atencion):
        return obj
    atencion = getattr(obj, 'atencion', None)
    if atencion is not None:
        return atencion
    return obj


_ATENCION_READ_ACTIONS = frozenset({'list', 'retrieve'})
_ATENCION_WRITE_ACTIONS = frozenset({'create', 'update', 'partial_update'})
_ATENCION_CLINICAL_ACTIONS = frozenset({
    'cerrar',
    'registrar_consulta',
    'crear_registro_ambulatorio',
    'cerrar_atencion',
    'registrar',
    'iniciar_guardia',
    'ensure_consulta_hc',
})


def _medico_puede_acceder_atencion(medico, atencion) -> bool:
    """Médico propio siempre; guardia compartida si el médico no es solo ambulatorio."""
    if medico is None or atencion is None:
        return False
    if atencion.medico_principal_id == medico.id:
        return True
    from medicos.ambito import medico_es_solo_ambulatorio
    from turnos.models import Atencion

    if medico_es_solo_ambulatorio(medico):
        return False
    return atencion.contexto_atencion == Atencion.ContextoAtencion.GUARDIA


def filter_atencion_queryset_for_user(user, queryset):
    """Filtra atenciones según rol (QA-ROLE-01). Usado por AtencionViewSet activo y legacy."""
    if _atencion_is_staff_or_admin(user):
        return queryset
    role = get_normalized_role(user)
    if role == 'enfermeria' or role in ROLES_SECRETARIA_EMR:
        from usuarios.sedes import usuario_tiene_capacidad
        from turnos.models import Atencion

        if not usuario_tiene_capacidad(user, 'guardia'):
            return queryset.exclude(contexto_atencion=Atencion.ContextoAtencion.GUARDIA)
        return queryset
    medico = _atencion_user_medico(user)
    if medico is not None:
        from django.db.models import Q
        from medicos.ambito import medico_es_solo_ambulatorio
        from turnos.models import Atencion

        # Tablero de guardia compartido: el médico ve todas las GUARDIA
        # (salvo ámbito solo ambulatorio). El resto sigue siendo solo propias.
        if medico_es_solo_ambulatorio(medico):
            return queryset.filter(medico_principal=medico)
        return queryset.filter(
            Q(medico_principal=medico)
            | Q(contexto_atencion=Atencion.ContextoAtencion.GUARDIA)
        )
    paciente = _atencion_user_paciente(user)
    if paciente is not None:
        return queryset.filter(paciente=paciente)
    return queryset.none()


class AtencionPermission(permissions.BasePermission):
    """
    Permisos para atenciones clínicas (QA-ROLE-01).

    - admin/staff/superuser: operación completa (destroy bloqueado en view).
    - médico: propias (lectura/escritura); GUARDIA es tablero compartido
      (ver y operar: editar/cerrar/derivar) si el ámbito no es solo ambulatorio.
    - secretaría: lectura/escritura global (guardia: iniciar, pedidos, cerrar).
    - enfermería: solo lectura global (coordinación asistencial; sin mutación clínica).
    - paciente: solo lectura de propias atenciones.
    - laboratorio, sin rol, anónimo: denegado.
    """

    def has_permission(self, request, view):
        user = request.user
        if not user.is_authenticated:
            return False
        if _atencion_is_staff_or_admin(user):
            return True

        role = get_normalized_role(user)
        if not role or role in ROLES_LIMS_OPERADOR:
            return False

        action = getattr(view, 'action', None)
        if action == 'destroy':
            return False

        if role == 'enfermeria':
            return action in _ATENCION_READ_ACTIONS
        if role == 'paciente':
            return action in _ATENCION_READ_ACTIONS
        if role in ROLES_SECRETARIA_EMR:
            from usuarios.sedes import usuario_tiene_capacidad

            if action == 'iniciar_guardia' and not usuario_tiene_capacidad(user, 'guardia'):
                return False
            if not usuario_tiene_capacidad(user, 'guardia') and action in _ATENCION_CLINICAL_ACTIONS:
                return False
            return action in (
                _ATENCION_READ_ACTIONS
                | _ATENCION_WRITE_ACTIONS
                | _ATENCION_CLINICAL_ACTIONS
            )
        if role == 'medico':
            from medicos.ambito import user_medico_es_solo_ambulatorio
            from usuarios.sedes import usuario_tiene_capacidad
            if action == 'iniciar_guardia' and (
                user_medico_es_solo_ambulatorio(user)
                or not usuario_tiene_capacidad(user, 'guardia')
            ):
                return False
            return action in (
                _ATENCION_READ_ACTIONS
                | _ATENCION_WRITE_ACTIONS
                | _ATENCION_CLINICAL_ACTIONS
            )
        return False

    def has_object_permission(self, request, view, obj):
        user = request.user
        if not user.is_authenticated:
            return False
        if _atencion_is_staff_or_admin(user):
            return True

        atencion = _atencion_for_permission_obj(obj)
        role = get_normalized_role(user)
        action = getattr(view, 'action', None)
        if action == 'destroy':
            return False

        if role == 'enfermeria':
            return action in _ATENCION_READ_ACTIONS

        if role in ROLES_SECRETARIA_EMR:
            return action in (
                _ATENCION_READ_ACTIONS
                | _ATENCION_WRITE_ACTIONS
                | _ATENCION_CLINICAL_ACTIONS
            )

        if role == 'paciente':
            if action not in _ATENCION_READ_ACTIONS:
                return False
            paciente = _atencion_user_paciente(user)
            return paciente is not None and atencion.paciente_id == paciente.id

        if role == 'medico':
            medico = _atencion_user_medico(user)
            if not _medico_puede_acceder_atencion(medico, atencion):
                return False
            # Propias o GUARDIA compartida: lectura + mutación (agilidad de guardia).
            return action in (
                _ATENCION_READ_ACTIONS
                | _ATENCION_WRITE_ACTIONS
                | _ATENCION_CLINICAL_ACTIONS
            )

        return False

class IsPacienteOrStaff(permissions.BasePermission):
    """
    Permiso para pacientes (solo ven sus propios datos) y staff
    """
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        
        # Staff operativo EMR (excluye operadores LIMS con is_staff=True)
        if emr_staff_or_admin_global(request.user):
            return True
        
        # Verificar si el usuario está en el grupo Pacientes o es paciente
        return (request.user.groups.filter(name='Pacientes').exists() or 
                request.user.rol == 'paciente')
    
    def has_object_permission(self, request, view, obj):
        if emr_staff_or_admin_global(request.user):
            return True
        
        # Los pacientes solo pueden ver sus propios datos
        if hasattr(obj, 'user'):
            return obj.user == request.user
        elif hasattr(obj, 'paciente'):
            return obj.paciente.user == request.user
        
        return False

class IsMedicoOrSecretariaOrAdmin(permissions.BasePermission):
    """
    Permiso para médicos, secretarias y administradores
    """
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        
        # Los superusuarios siempre tienen acceso
        if request.user.is_superuser:
            return True
        
        # Verificar si el usuario tiene rol apropiado (normalizar para soportar may/min)
        user_rol = (request.user.rol or '').lower()
        return user_rol in ('medico', 'admin', *ROLES_SECRETARIA_EMR)

class CanManageTurnos(permissions.BasePermission):
    """
    Permiso para gestionar turnos según el rol
    """
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        
        # Los superusuarios siempre tienen acceso
        if request.user.is_superuser:
            return True
        
        # Verificar si el usuario puede gestionar turnos
        return request.user.puede_gestionar_turnos()
    
    def has_object_permission(self, request, view, obj):
        # Los superusuarios siempre tienen acceso
        if request.user.is_superuser:
            return True
        
        # Secretarías EMR y admins pueden gestionar todos los turnos
        role = get_normalized_role(request.user)
        if role == 'admin' or role in ROLES_SECRETARIA_EMR:
            return True
        
        # Médicos solo pueden gestionar sus propios turnos
        if role == 'medico' and hasattr(obj, 'medico') and obj.medico:
            if obj.medico.user:
                return obj.medico.user == request.user
            return False
        
        return False


class IsEMRClinician(permissions.BasePermission):
    """
    Permite acceso de escritura a personal clínico EMR: médicos, secretaría y administración.
    No incluye el operador LIMS (rol `laboratorio`); ese acceso se define en permisos LIMS.
    """
    allowed_roles = {'medico', 'admin', *ROLES_SECRETARIA_EMR}

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        return (request.user.rol or '').lower() in self.allowed_roles


class IsEMRClinicianOrReadOnly(permissions.BasePermission):
    """
    Permite lectura a cualquier usuario autenticado y escritura solo a personal clínico autorizado.
    """
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        clinician_permission = IsEMRClinician()
        return clinician_permission.has_permission(request, view)


class CanWriteSignosVitales(permissions.BasePermission):
    """Escritura de signos vitales: médico, enfermería y admin."""

    allowed_roles = frozenset({'medico', 'enfermeria', 'admin'})

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        if request.user.is_superuser:
            return True
        return get_normalized_role(request.user) in self.allowed_roles


class CanWriteArchivoMedico(permissions.BasePermission):
    """
    Alta/actualización de ArchivoMedico: admin y médico (vínculo validado en view).
    Paciente, secretaría, enfermería y laboratorio: solo lectura/descarga (C6.2).
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        return role in {'admin', 'medico'}


class CanWriteDocumentoClinico(permissions.BasePermission):
    """
    Alta/actualización de Documento por atención: solo admin y médico (C6.2).
    No incluye secretaría aunque sea IsEMRClinician en otros módulos.
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        return get_normalized_role(request.user) in {'admin', 'medico'}


class LimsB0CatalogPermission(permissions.BasePermission):
    """
    Catálogos B0 (área, sección, tipo contenedor).
    Lectura: admin, laboratorio, médico (+ superuser).
    Escritura (POST/PATCH): solo admin/superuser (catálogos maestros).
    """

    _roles_read = ROLES_LIMS_CATALOG_READ

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        if request.method in permissions.SAFE_METHODS:
            return role in self._roles_read
        return role == "admin"


class LimsCodigoPermission(permissions.BasePermission):
    """
    Resolución / recepción unificada por código (tubo o micro).
    Lectura (por_codigo): operadores LIMS + médico.
    Escritura (recibir_por_codigo): solo operadores LIMS.
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        action = getattr(view, "action", None)
        if action == "por_codigo":
            return role in (*ROLES_LIMS_WRITE, "medico")
        if action == "recibir_por_codigo":
            return role in ROLES_LIMS_WRITE
        return False

    def has_object_permission(self, request, view, obj):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        if role in ROLES_LIMS_WRITE:
            return True
        if role == "medico":
            action = getattr(view, "action", None)
            if action != "por_codigo":
                return False
            # Tubo: via solicitud; micro: via medico_interno / solicitud.
            solicitud = getattr(obj, "solicitud", None)
            if solicitud is not None:
                return usuario_puede_ver_solicitud_lims(request.user, solicitud)
            medico_interno_id = getattr(obj, "medico_interno_id", None)
            if medico_interno_id:
                try:
                    if (
                        hasattr(request.user, "medico")
                        and request.user.medico
                        and request.user.medico.pk == medico_interno_id
                    ):
                        return True
                except Exception:
                    pass
            return False
        return False


class LimsMuestraTransaccionalPermission(permissions.BasePermission):
    """
    Muestra transaccional (Fase B1).
    - admin/superuser: CRUD restringido (sin destroy en práctica), todas las acciones.
    - laboratorio: listar/ver, crear, PATCH administrativo, tomar/recibir/rechazar/conservar/descartar/cancelar.
    - médico: solo lectura de muestras de órdenes propias o de pacientes vinculados.
    Sin acceso: anónimo, paciente, secretaría (no lectura técnica de muestras en esta fase).
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        action = getattr(view, "action", None)
        if role not in (*ROLES_LIMS_WRITE, "medico"):
            return False
        if action in ("list", "retrieve"):
            return True
        if action == "create":
            return role in ROLES_LIMS_WRITE
        if action in ("update", "partial_update"):
            return role in ROLES_LIMS_WRITE
        if action == "destroy":
            return False
        if action in (
            "tomar",
            "recibir",
            "rechazar",
            "conservar",
            "descartar",
            "cancelar",
            "cambiar_ubicacion",
            "recibir_por_codigo",
            "tomar_por_codigo",
            # Nuevas acciones ZPL: misma familia write que tomar/recibir (ROLES_LIMS_WRITE).
            "imprimir_etiqueta",
            "confirmar_impresion_etiqueta",
        ):
            return role in ROLES_LIMS_WRITE
        if action in ("etiqueta", "por_codigo"):
            return role in (*ROLES_LIMS_WRITE, "medico")
        if action == "etiqueta_zpl":
            # Preview con PHI: operadores LIMS write (no médico). Indispensable para
            # registrar la acción nueva; no amplía el set de roles.
            return role in ROLES_LIMS_WRITE
        if action == "eventos":
            return role in (*ROLES_LIMS_WRITE, "medico")
        return False

    def has_object_permission(self, request, view, obj):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        action = getattr(view, "action", None)
        solicitud = getattr(obj, "solicitud", None)
        if role == "medico":
            if action not in ("retrieve", "list", "eventos"):
                return False
            if solicitud is None:
                return False
            return usuario_puede_ver_solicitud_lims(request.user, solicitud)
        # Incluye secretaria_lab (ROLES_LIMS_WRITE), no solo operador técnico.
        if role in ROLES_LIMS_WRITE:
            return True
        return False


class LimsMicrobiologiaCatalogPermission(_LimsCatalogoLecturaEscrituraPermission):
    """
    Catálogo de microbiología (medios, microorganismos, antibióticos).
    Lectura: roles clínicos con acceso LIMS.
    Escritura (POST/PATCH): admin, laboratorio y bioquímico.
    Sin destroy: se desactiva con activo=False.
    """

    _roles_read = ROLES_LIMS_CATALOG_READ
    _roles_write = ROLES_LIMS_WRITE


class LimsMicrobiologiaPermission(permissions.BasePermission):
    """
    Estudios microbiológicos, siembras y lecturas — LIMS Fase B3.1.

    - admin / superuser: acceso total a list/retrieve/create/update/destroy y acciones.
    - laboratorio / bioquímico: list/retrieve/create/update/destroy y acciones técnicas.
    - médico: list (solo VALIDADO/INFORMADO) / retrieve; además puede
      **solicitar** estudios (create/batch) desde consulta/mostrador
      (pedido clínico). No opera el flujo técnico (iniciar, siembras,
      etiquetas, etc.).
    - secretaría: list/retrieve del estudio + envío/PDF con informe FINAL
      VALIDADO. Sin siembras, lecturas, aislados, antibiograma ni texto del
      informe.
    - enfermería: lectura de pedidos (todos los estados) y PDF con informe
      FINAL VALIDADO. Sin operación técnica.
    - paciente / anónimo: sin acceso.
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        if role not in (
            *ROLES_LIMS_WRITE,
            "medico",
            *ROLES_LIMS_OPERATIVA_LIMITADA,
            *ROLES_SECRETARIA_ENTREGA_INFORME,
        ):
            return False
        action = getattr(view, "action", None)
        # Solo la secretaría institucional queda limitada a lectura + informe liberado.
        # secretaria_lab es LIMS write (usuarios/roles.py) y sigue la rama de operadores.
        if role in ROLES_SECRETARIA_INSTITUCIONAL:
            if type(view).__name__ != "EstudioMicrobiologiaViewSet":
                return False
            # Pedido micro médico: solo pedidos-completos. Secretaría: lectura + informe liberado.
            return action in (
                "list",
                "retrieve",
                "historial_cultivo",
                "informe_pdf",
                "enviar_informe",
            )
        if action in ("list", "retrieve", "por_codigo", "historial_cultivo"):
            return True
        # Create/batch micro granular: solo LIMS write (médico usa pedidos-completos).
        if action in ("create", "batch"):
            return role in ROLES_LIMS_WRITE
        if action in ("update", "partial_update"):
            return role in ROLES_LIMS_WRITE
        if action == "desvalidar":
            # Misma barra que validar informe: solo bioquímico / admin.
            return role in ROLES_LIMS_VALIDAR
        if action in (
            "iniciar",
            "cancelar",
            "descartar",
            "completar",
            "marcar_informado",
            "imprimir_etiquetas",
            "imprimir_etiquetas_batch",
            "etiqueta_zpl",
            "imprimir_etiqueta",
            "confirmar_impresion_etiqueta",
            "talon_pdf",
            "recibir_por_codigo",
            "estado_obra_social",
        ):
            return role in ROLES_LIMS_WRITE
        if action == "enviar_informe":
            # Definitivo: LIMS + ambas secretarías. Preliminar: también médico (object permission filtra).
            return role in (*ROLES_LIMS_WRITE, *ROLES_SECRETARIA_ENTREGA_INFORME, "medico")
        if action == "informe_pdf":
            # Operadores + médico + secretarías/enfermería; object permission define el documento.
            return role in (
                *ROLES_LIMS_WRITE,
                "medico",
                *ROLES_LIMS_OPERATIVA_LIMITADA,
                *ROLES_SECRETARIA_ENTREGA_INFORME,
            )
        if action in ("informe_entrega", "informe_entrega_por_token"):
            # Público con token; el método no exige auth.
            return True
        if action == "destroy":
            # Hard delete clínico (siembra/lectura/aislado/AB/resultado): operadores LIMS.
            return role in ROLES_LIMS_WRITE
        return False

    def has_object_permission(self, request, view, obj):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        action = getattr(view, "action", None)

        if action == "destroy":
            return role in ROLES_LIMS_WRITE

        if action == "informe_pdf":
            estudio = obj if hasattr(obj, "medico_interno_id") else getattr(obj, "estudio", None)
            if estudio is None:
                return False
            # Bio/admin: pueden intentar (la vista responde 400 si aún no hay FINAL emitido).
            if role in ROLES_LIMS_VALIDAR:
                return True
            return usuario_puede_descargar_informe_micro(request.user, estudio)

        if action == "enviar_informe":
            estudio = obj if hasattr(obj, "medico_interno_id") else getattr(obj, "estudio", None)
            if estudio is None:
                return False
            return usuario_puede_enviar_informe_micro(request.user, estudio)

        if role in ROLES_LIMS_WRITE:
            return True
        if (
            role in ROLES_LIMS_OPERATIVA_LIMITADA
            or role in ROLES_SECRETARIA_ENTREGA_INFORME
            or role == "medico"
        ):
            if action not in (
                "retrieve",
                "list",
                "por_codigo",
                "historial_cultivo",
                "informe_pdf",
                "enviar_informe",
            ):
                return False
            return True
        return False


class LimsMicrobiologiaInformePermission(permissions.BasePermission):
    """
    Informes de microbiología (B3.4).

    - bioquímico / admin: crear, completar (emitir), anular, validar y eliminar; ven todo.
    - laboratorio / médico / enfermería: solo list/retrieve de informes
      **VALIDADO**; no ven borradores ni emitidos pendientes.
    - secretaría (institucional y lab): lectura de informes validados y PDF/envío sobre el estudio.
    - paciente / anónimo: sin acceso.
    """

    _read_roles = frozenset({
        *ROLES_LIMS_WRITE,
        "medico",
        "enfermeria",
        *ROLES_SECRETARIA_ENTREGA_INFORME,
    })

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        action = getattr(view, "action", None)
        if action in (
            "create",
            "partial_update",
            "update",
            "emitir",
            "anular",
            "validar",
            "destroy",
        ):
            return role in ROLES_LIMS_VALIDAR
        if action in ("list", "retrieve"):
            return role in self._read_roles
        return False

    def has_object_permission(self, request, view, obj):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        action = getattr(view, "action", None)
        if action in (
            "partial_update",
            "update",
            "emitir",
            "anular",
            "validar",
            "destroy",
        ):
            return role in ROLES_LIMS_VALIDAR
        if action in ("retrieve", "list"):
            return usuario_puede_ver_contenido_informe_micro(request.user, obj)
        return False


class LimsInventarioPermission(permissions.BasePermission):
    """
    Inventario de laboratorio — insumos, lotes y movimientos.
    Lectura/escritura: admin, laboratorio, bioquímico (+ superuser).
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        return role in ROLES_LIMS_WRITE


class LimsQcPermission(permissions.BasePermission):
    """
    Control de calidad Westgard.
    Lectura/escritura: admin, laboratorio, bioquímico (+ superuser).
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        return role in ROLES_LIMS_WRITE


class LimsInstrumentPermission(permissions.BasePermission):
    """
    Interfaz de analizadores: listados/CRUD para operadores LIMS;
    consulta-trabajo/ingesta también con token de gateway (usuario sintético).
    Médico, paciente, secretaría y anónimo: no.
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = get_normalized_role(request.user)
        return role in ROLES_LIMS_WRITE


class CanUpdatePacienteDemographics(permissions.BasePermission):
    """
    Permiso para actualizar datos demográficos de pacientes.
    - Admin/Secretaria: pueden actualizar cualquier paciente
    - Médicos: pueden actualizar datos demográficos de CUALQUIER paciente
    - Pacientes: solo lectura (no pueden modificar su ficha)
    """
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        return True
    
    def has_object_permission(self, request, view, obj):
        # Admin, secretaría EMR o staff EMR autorizado
        role = get_normalized_role(request.user)
        if (
            emr_staff_or_admin_global(request.user)
            or role == 'admin'
            or role in ROLES_SECRETARIA_EMR
        ):
            return True
        
        # Médicos pueden leer y actualizar datos demográficos de CUALQUIER paciente
        if role == 'medico':
            if request.method in ('GET', 'PATCH', 'PUT', 'HEAD', 'OPTIONS'):
                return True
        
        # Pacientes: solo lectura de su ficha demográfica
        if role == 'paciente':
            return False
        
        # Para otras operaciones, usar la lógica por defecto
        return False
