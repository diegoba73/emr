from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views
from pacientes.views import ObraSocialViewSet, PacienteViewSet
from medicos.views import MedicoViewSet, EspecialidadViewSet
from profesionales.views import ProfesionalViewSet
from catalogos.views import CentroFisicoViewSet, TipoAtencionViewSet
from turnos.views import TurnoViewSet, RecursoViewSet, AtencionViewSet, EvolucionInternacionViewSet
from historias_clinicas.views import HistoriaClinicaViewSet, ConsultaViewSet
from solicitudes.views import SolicitudViewSet
from laboratorio.views import (
    SolicitudExamenViewSet,
    TipoExamenViewSet,
    TipoMuestraViewSet,
    PanelExamenViewSet,
)
from laboratorio.views_analytics import AnalitosAnalyticsView
from laboratorio.views_estadisticas import (
    EstadisticasExportCsvView,
    EstadisticasPorEstadoView,
    EstadisticasPorExamenView,
    EstadisticasPorObraSocialView,
    EstadisticasPorOrigenView,
    EstadisticasResumenView,
    EstadisticasSeriesView,
)
from laboratorio.views_filtros_avanzados import (
    FiltrosAvanzadosExcelView,
    FiltrosAvanzadosPreviewView,
)
from laboratorio.views_impresion_ordenes import (
    ListadoOrdenesDiaPdfView,
    PedidosPapelPdfView,
    ResenasSugeridasView,
)
from laboratorio.views_pedidos_completos import PedidoCompletoCreateView
from laboratorio.views_muestras import (
    AreaLaboratorioViewSet,
    MuestraTransaccionalViewSet,
    SeccionLaboratorioViewSet,
    TipoContenedorViewSet,
)
from laboratorio.views_microbiologia import (
    AisladoMicrobiologicoViewSet,
    AntibiogramaViewSet,
    AntibioticoViewSet,
    EstudioMicrobiologiaViewSet,
    FraseRapidaAsociacionAnalisisViewSet,
    FraseRapidaMicrobiologiaViewSet,
    IdentificacionMicroorganismoViewSet,
    InformeMicrobiologiaViewSet,
    LecturaCultivoViewSet,
    MedioCultivoViewSet,
    MicroorganismoViewSet,
    ResultadoAntibioticoViewSet,
    SiembraMicrobiologiaViewSet,
    TipoCultivoMicrobiologiaViewSet,
    TipoMuestraMicrobiologiaViewSet,
)
from laboratorio.views_inventario import (
    ConsumoInsumoExamenViewSet,
    InsumoLabViewSet,
    LoteInsumoViewSet,
    MovimientoStockViewSet,
    PedidoCompraViewSet,
    ProveedorInventarioViewSet,
)
from laboratorio.views_qc import (
    CalibracionViewSet,
    CorridaQCViewSet,
    EquipoAnalizadorViewSet,
    IqcPrecheckView,
    LeveyJenningsExamenView,
    LoteControlViewSet,
    LoteProductoControlViewSet,
    MaterialControlViewSet,
    ProductoControlViewSet,
    TableroIqcHoyView,
    TargetLoteControlViewSet,
)
from laboratorio.views_lab_codigo import LabCodigoViewSet
from laboratorio.views_derivacion import LaboratorioDerivacionViewSet
from movil.views_paquetes_web import PaqueteLabContextoViewSet
from laboratorio.views_instrumentos import (
    ConsultaTrabajoView,
    IngestaInstrumentoView,
    InterfazInstrumentoViewSet,
    MapeoAnalitoInstrumentoViewSet,
    MensajeInstrumentoViewSet,
)
from laboratorio.views_materiales_pedido import MaterialesPedidoListView
from laboratorio.views_ensayos_recientes_internacion import (
    EnsayosRecientesInternacionView,
)
from laboratorio.views_ultimos_resultados import UltimosResultadosPacienteView
from usuarios.views import PacienteRegisterView
from core.views import HealthCheckView
from core.views_novedades import NovedadViewSet
from .views_bi import BiKpisView

router = DefaultRouter()
router.register(r'novedades', NovedadViewSet, basename='novedades')
router.register(r'pacientes', PacienteViewSet, basename='pacientes')
router.register(r'obras-sociales', ObraSocialViewSet, basename='obras-sociales')
router.register(r'medicos', MedicoViewSet, basename='medicos')
router.register(r'profesionales', ProfesionalViewSet, basename='profesionales')
router.register(r'especialidades', EspecialidadViewSet, basename='especialidades')
router.register(r'centros-fisicos', CentroFisicoViewSet, basename='centros-fisicos')
router.register(r'tipos-atencion', TipoAtencionViewSet, basename='tipos-atencion')

# Router adicional para rutas con prefijo 'catalogos/' (compatibilidad con frontend)
catalogos_router = DefaultRouter()
catalogos_router.register(r'tipos-atencion', TipoAtencionViewSet, basename='catalogos-tipos-atencion')
catalogos_router.register(r'centros-fisicos', CentroFisicoViewSet, basename='catalogos-centros-fisicos')
router.register(r'recursos', RecursoViewSet, basename='recursos')
router.register(r'turnos', TurnoViewSet, basename='turnos')
router.register(r'atenciones', AtencionViewSet, basename='atenciones')
router.register(r'historias-clinicas', HistoriaClinicaViewSet, basename='historias-clinicas')
router.register(r'consultas', ConsultaViewSet, basename='consultas')
router.register(r'solicitudes', SolicitudViewSet, basename='solicitudes')
router.register(r'lab/solicitudes', SolicitudExamenViewSet, basename='lab-solicitudes')
router.register(r'lab/examenes', TipoExamenViewSet, basename='lab-examenes')
router.register(r'lab/muestras', TipoMuestraViewSet, basename='lab-muestras')
router.register(r'lab/paneles', PanelExamenViewSet, basename='lab-paneles')
router.register(r'lab/paquetes-movil', PaqueteLabContextoViewSet, basename='lab-paquetes-movil')
router.register(r'lab/derivaciones', LaboratorioDerivacionViewSet, basename='lab-derivaciones')
router.register(r'lab/areas', AreaLaboratorioViewSet, basename='lab-areas')
router.register(r'lab/secciones', SeccionLaboratorioViewSet, basename='lab-secciones')
router.register(r'lab/contenedores', TipoContenedorViewSet, basename='lab-contenedores')
router.register(
    r'lab/muestras-transaccionales',
    MuestraTransaccionalViewSet,
    basename='lab-muestras-transaccionales',
)
router.register(r'lab/codigos', LabCodigoViewSet, basename='lab-codigos')
router.register(r'laboratorio/codigos', LabCodigoViewSet, basename='laboratorio-codigos')
# Rutas adicionales según requisitos del usuario
router.register(r'laboratorio/tipos-examen', TipoExamenViewSet, basename='laboratorio-tipos-examen')
router.register(r'laboratorio/solicitudes', SolicitudExamenViewSet, basename='laboratorio-solicitudes')
router.register(r'laboratorio/areas', AreaLaboratorioViewSet, basename='laboratorio-areas')
router.register(r'laboratorio/secciones', SeccionLaboratorioViewSet, basename='laboratorio-secciones')
router.register(r'laboratorio/contenedores', TipoContenedorViewSet, basename='laboratorio-contenedores')
router.register(
    r'laboratorio/muestras-transaccionales',
    MuestraTransaccionalViewSet,
    basename='laboratorio-muestras-transaccionales',
)
# Microbiología — /api/lab/microbiologia/...
router.register(
    r'lab/microbiologia/tipos-cultivo',
    TipoCultivoMicrobiologiaViewSet,
    basename='lab-micro-tipos-cultivo',
)
router.register(
    r'lab/microbiologia/tipos-muestra',
    TipoMuestraMicrobiologiaViewSet,
    basename='lab-micro-tipos-muestra',
)
router.register(
    r'lab/microbiologia/medios',
    MedioCultivoViewSet,
    basename='lab-micro-medios',
)
router.register(
    r'lab/microbiologia/estudios',
    EstudioMicrobiologiaViewSet,
    basename='lab-micro-estudios',
)
router.register(
    r'lab/microbiologia/siembras',
    SiembraMicrobiologiaViewSet,
    basename='lab-micro-siembras',
)
router.register(
    r'lab/microbiologia/lecturas',
    LecturaCultivoViewSet,
    basename='lab-micro-lecturas',
)
# Alias /api/laboratorio/microbiologia/... (misma clase ViewSet).
router.register(
    r'laboratorio/microbiologia/tipos-cultivo',
    TipoCultivoMicrobiologiaViewSet,
    basename='laboratorio-micro-tipos-cultivo',
)
router.register(
    r'laboratorio/microbiologia/tipos-muestra',
    TipoMuestraMicrobiologiaViewSet,
    basename='laboratorio-micro-tipos-muestra',
)
router.register(
    r'laboratorio/microbiologia/medios',
    MedioCultivoViewSet,
    basename='laboratorio-micro-medios',
)
router.register(
    r'laboratorio/microbiologia/estudios',
    EstudioMicrobiologiaViewSet,
    basename='laboratorio-micro-estudios',
)
router.register(
    r'laboratorio/microbiologia/siembras',
    SiembraMicrobiologiaViewSet,
    basename='laboratorio-micro-siembras',
)
router.register(
    r'laboratorio/microbiologia/lecturas',
    LecturaCultivoViewSet,
    basename='laboratorio-micro-lecturas',
)
# B3.2 — Microorganismos, aislados, identificaciones (mismo patrón alias).
router.register(
    r'lab/microbiologia/microorganismos',
    MicroorganismoViewSet,
    basename='lab-micro-microorganismos',
)
router.register(
    r'lab/microbiologia/aislados',
    AisladoMicrobiologicoViewSet,
    basename='lab-micro-aislados',
)
router.register(
    r'lab/microbiologia/identificaciones',
    IdentificacionMicroorganismoViewSet,
    basename='lab-micro-identificaciones',
)
router.register(
    r'laboratorio/microbiologia/microorganismos',
    MicroorganismoViewSet,
    basename='laboratorio-micro-microorganismos',
)
router.register(
    r'laboratorio/microbiologia/aislados',
    AisladoMicrobiologicoViewSet,
    basename='laboratorio-micro-aislados',
)
router.register(
    r'laboratorio/microbiologia/identificaciones',
    IdentificacionMicroorganismoViewSet,
    basename='laboratorio-micro-identificaciones',
)
# B3.3 — Antibióticos / Antibiogramas / Resultados de antibiótico (con aliases).
router.register(
    r'lab/microbiologia/antibioticos',
    AntibioticoViewSet,
    basename='lab-micro-antibioticos',
)
router.register(
    r'lab/microbiologia/antibiogramas',
    AntibiogramaViewSet,
    basename='lab-micro-antibiogramas',
)
router.register(
    r'lab/microbiologia/resultados-antibiotico',
    ResultadoAntibioticoViewSet,
    basename='lab-micro-resultados-antibiotico',
)
router.register(
    r'laboratorio/microbiologia/antibioticos',
    AntibioticoViewSet,
    basename='laboratorio-micro-antibioticos',
)
router.register(
    r'laboratorio/microbiologia/antibiogramas',
    AntibiogramaViewSet,
    basename='laboratorio-micro-antibiogramas',
)
router.register(
    r'laboratorio/microbiologia/resultados-antibiotico',
    ResultadoAntibioticoViewSet,
    basename='laboratorio-micro-resultados-antibiotico',
)

# LabWin — frases rápidas / asociaciones NEMOESPE (con aliases).
router.register(
    r'lab/microbiologia/frases-rapidas',
    FraseRapidaMicrobiologiaViewSet,
    basename='lab-micro-frases-rapidas',
)
router.register(
    r'lab/microbiologia/frases-rapidas-asociaciones',
    FraseRapidaAsociacionAnalisisViewSet,
    basename='lab-micro-frases-rapidas-asociaciones',
)
router.register(
    r'laboratorio/microbiologia/frases-rapidas',
    FraseRapidaMicrobiologiaViewSet,
    basename='laboratorio-micro-frases-rapidas',
)
router.register(
    r'laboratorio/microbiologia/frases-rapidas-asociaciones',
    FraseRapidaAsociacionAnalisisViewSet,
    basename='laboratorio-micro-frases-rapidas-asociaciones',
)
# B3.4 — Informes microbiológicos (con aliases).
router.register(
    r'lab/microbiologia/informes',
    InformeMicrobiologiaViewSet,
    basename='lab-micro-informes',
)
router.register(
    r'laboratorio/microbiologia/informes',
    InformeMicrobiologiaViewSet,
    basename='laboratorio-micro-informes',
)
# Inventario de laboratorio
router.register(
    r'lab/inventario/insumos',
    InsumoLabViewSet,
    basename='lab-inventario-insumos',
)
router.register(
    r'lab/inventario/lotes',
    LoteInsumoViewSet,
    basename='lab-inventario-lotes',
)
router.register(
    r'lab/inventario/movimientos',
    MovimientoStockViewSet,
    basename='lab-inventario-movimientos',
)
router.register(
    r'lab/inventario/consumos-examen',
    ConsumoInsumoExamenViewSet,
    basename='lab-inventario-consumos-examen',
)
router.register(
    r'lab/inventario/proveedores',
    ProveedorInventarioViewSet,
    basename='lab-inventario-proveedores',
)
router.register(
    r'lab/inventario/pedidos',
    PedidoCompraViewSet,
    basename='lab-inventario-pedidos',
)
# Control de calidad Westgard
router.register(
    r'lab/qc/equipos',
    EquipoAnalizadorViewSet,
    basename='lab-qc-equipos',
)
router.register(
    r'lab/qc/productos',
    ProductoControlViewSet,
    basename='lab-qc-productos',
)
router.register(
    r'lab/qc/lotes-producto',
    LoteProductoControlViewSet,
    basename='lab-qc-lotes-producto',
)
router.register(
    r'lab/qc/targets',
    TargetLoteControlViewSet,
    basename='lab-qc-targets',
)
router.register(
    r'lab/qc/materiales',
    MaterialControlViewSet,
    basename='lab-qc-materiales',
)
router.register(
    r'lab/qc/lotes',
    LoteControlViewSet,
    basename='lab-qc-lotes',
)
router.register(
    r'lab/qc/corridas',
    CorridaQCViewSet,
    basename='lab-qc-corridas',
)
router.register(
    r'lab/qc/calibraciones',
    CalibracionViewSet,
    basename='lab-qc-calibraciones',
)
router.register(
    r'lab/instrumentos/interfaces',
    InterfazInstrumentoViewSet,
    basename='lab-instrumentos-interfaces',
)
router.register(
    r'lab/instrumentos/mapeos',
    MapeoAnalitoInstrumentoViewSet,
    basename='lab-instrumentos-mapeos',
)
router.register(
    r'lab/instrumentos/mensajes',
    MensajeInstrumentoViewSet,
    basename='lab-instrumentos-mensajes',
)
router.register(r'disponibilidades', views.DisponibilidadMedicoViewSet, basename='disponibilidades')
router.register(r'excepciones', views.ExcepcionMedicoViewSet, basename='excepciones')
router.register(r'feriados', views.FeriadoViewSet, basename='feriados')
router.register(r'licencias-medico', views.LicenciaMedicoViewSet, basename='licencias-medico')
# router.register(r'tipos-examen', views.TipoExamenViewSet)
# router.register(r'paneles-examen', views.PanelExamenViewSet)
# router.register(r'solicitudes-examen', views.SolicitudExamenViewSet)
# router.register(r'resultados-examen', views.ResultadoExamenViewSet)
# Consultas ahora se registra desde historias_clinicas.views (ver arriba)
router.register(r'diagnosticos', views.DiagnosticoViewSet)
router.register(r'diagnosticos-cie10', views.DiagnosticoCIE10ViewSet)
router.register(r'prescripciones', views.PrescripcionViewSet)
router.register(r'medicamentos', views.MedicamentoViewSet)
router.register(r'internaciones', views.InternacionViewSet)
router.register(r'dashboard', views.DashboardViewSet, basename='dashboard')
# Atenciones ahora se registra desde turnos.views (ver arriba)
router.register(r'consultas-ambulatorias', views.ConsultaAmbulatoriaViewSet)
router.register(r'evoluciones-internacion', EvolucionInternacionViewSet, basename='evoluciones-internacion')
router.register(r'registros-procedimientos', views.RegistroProcedimientoViewSet)
router.register(r'registros-quirurgicos', views.RegistroQuirurgicoViewSet)
router.register(r'estudios-diagnosticos', views.EstudioDiagnosticoViewSet)
router.register(r'procedimientos-catalogo', views.ProcedimientoCatalogoViewSet)
router.register(r'cirugia-especialidades', views.CirugiaEspecialidadViewSet)
router.register(r'cirugia-procedimientos', views.CirugiaProcedimientoViewSet)
router.register(r'cirugia-abordajes', views.CirugiaAbordajeViewSet)
router.register(r'documentos', views.DocumentoViewSet)
router.register(r'signos-vitales', views.SignosVitalesViewSet, basename='signos-vitales')

urlpatterns = [
    # Health check endpoint (sin autenticación requerida)
    path('health/', HealthCheckView.as_view(), name='health_check'),

    # BI / KPIs operativos
    path('bi/kpis/', BiKpisView.as_view(), name='bi_kpis'),

    # Pedido multi-material atómico (confirmación médica / lab preferido)
    path(
        'lab/pedidos-completos/',
        PedidoCompletoCreateView.as_view(),
        name='lab-pedidos-completos',
    ),
    path(
        'lab/pacientes/<int:paciente_id>/ultimos-resultados/',
        UltimosResultadosPacienteView.as_view(),
        name='lab-pacientes-ultimos-resultados',
    ),
    path(
        'lab/pacientes/<int:paciente_id>/ensayos-recientes-internacion/',
        EnsayosRecientesInternacionView.as_view(),
        name='lab-pacientes-ensayos-recientes-internacion',
    ),

    # IQC precheck (gate temprano / bandeja)
    path('lab/qc/precheck/', IqcPrecheckView.as_view(), name='lab-qc-precheck'),
    path('lab/qc/precheck-batch/', IqcPrecheckView.as_view(), name='lab-qc-precheck-batch'),
    path('lab/qc/tablero-hoy/', TableroIqcHoyView.as_view(), name='lab-qc-tablero-hoy'),
    path('lab/qc/levey-jennings/', LeveyJenningsExamenView.as_view(), name='lab-qc-levey-jennings'),
    path(
        'lab/analytics/analitos/',
        AnalitosAnalyticsView.as_view(),
        name='lab-analytics-analitos',
    ),
    path(
        'lab/estadisticas/resumen/',
        EstadisticasResumenView.as_view(),
        name='lab-estadisticas-resumen',
    ),
    path(
        'lab/estadisticas/series/',
        EstadisticasSeriesView.as_view(),
        name='lab-estadisticas-series',
    ),
    path(
        'lab/estadisticas/por-examen/',
        EstadisticasPorExamenView.as_view(),
        name='lab-estadisticas-por-examen',
    ),
    path(
        'lab/estadisticas/por-obra-social/',
        EstadisticasPorObraSocialView.as_view(),
        name='lab-estadisticas-por-obra-social',
    ),
    path(
        'lab/estadisticas/por-origen/',
        EstadisticasPorOrigenView.as_view(),
        name='lab-estadisticas-por-origen',
    ),
    path(
        'lab/estadisticas/por-estado/',
        EstadisticasPorEstadoView.as_view(),
        name='lab-estadisticas-por-estado',
    ),
    path(
        'lab/estadisticas/export.csv',
        EstadisticasExportCsvView.as_view(),
        name='lab-estadisticas-export-csv',
    ),
    path(
        'lab/filtros-avanzados/preview/',
        FiltrosAvanzadosPreviewView.as_view(),
        name='lab-filtros-avanzados-preview',
    ),
    path(
        'lab/filtros-avanzados/excel/',
        FiltrosAvanzadosExcelView.as_view(),
        name='lab-filtros-avanzados-excel',
    ),
    path(
        'lab/ordenes/listado-dia-pdf/',
        ListadoOrdenesDiaPdfView.as_view(),
        name='lab-ordenes-listado-dia-pdf',
    ),
    path(
        'lab/ordenes/pedidos-papel-pdf/',
        PedidosPapelPdfView.as_view(),
        name='lab-ordenes-pedidos-papel-pdf',
    ),
    path(
        'lab/ordenes/resenas-sugeridas/',
        ResenasSugeridasView.as_view(),
        name='lab-ordenes-resenas-sugeridas',
    ),
    path(
        'lab/instrumentos/consulta-trabajo/',
        ConsultaTrabajoView.as_view(),
        name='lab-instrumentos-consulta-trabajo',
    ),
    path(
        'lab/instrumentos/ingesta/',
        IngestaInstrumentoView.as_view(),
        name='lab-instrumentos-ingesta',
    ),
    path(
        'laboratorio/materiales-pedido/',
        MaterialesPedidoListView.as_view(),
        name='laboratorio-materiales-pedido',
    ),
    path(
        'lab/materiales-pedido/',
        MaterialesPedidoListView.as_view(),
        name='lab-materiales-pedido',
    ),

    # Endpoint público para obtener token CSRF
    path('auth/csrf-token/', views.csrf_token_view, name='csrf_token'),
    
    path('', include(router.urls)),
    
    # Rutas adicionales con prefijo 'catalogos/' para compatibilidad con frontend
    path('catalogos/', include(catalogos_router.urls)),
    
    # Ruta para archivos médicos (compatibilidad con frontend)
    path('archivos-medicos/', include('archivos_medicos.urls')),

    # Estudios complementarios EMR (C6.4.1 — sin LIMS/PACS)
    path('estudios-complementarios/', include('estudios.urls')),

    # Recepción / sala de espera (puestos, reglas, tablero, kiosco, pantalla)
    path('recepcion/', include('recepcion.urls')),
    
    # Ruta para internación (sectores, camas, internaciones)
    path('internacion/', include('internacion.urls')),

    # Auditoría (solo lectura, admin)
    path('auditoria/', include('auditoria.urls')),
    
    # URLs de autenticación
    path('auth/login/', views.login_view, name='login'),
    path('auth/logout/', views.logout_view, name='logout'),
    path('auth/current-user/', views.current_user, name='current_user'),
    path('auth/users/', views.list_users, name='list_users'),
    path('auth/groups/', views.list_groups, name='list_groups'),
    
    # URLs de registro de usuarios
    path('auth/register/', PacienteRegisterView.as_view(), name='auth_register'),
    path('auth/register/patient/', views.register_patient, name='register_patient'),
    path('auth/register/doctor/', views.register_doctor, name='register_doctor'),
    path('auth/register/secretary/', views.register_secretary, name='register_secretary'),
] 