from django.urls import include, path

from pacientes.views import ObraSocialViewSet
from usuarios.views import PacienteRegisterView

from .views import (
    InstitucionMovil,
    LoginMovil,
    MiPerfil,
    LogoutMovil,
    PushMovil,
    LlamadoActivoMovil,
    TurnosMovil,
    MedicosMovil,
)
from .views_recepcion import AnuncioLabMovil, EstoyEnSalaMovil, RecepcionHoyMovil
from .views_configuracion import ConfiguracionConsultasMovil, OpcionesConfiguracionMovil
from .views_informes import (
    InformesMovil,
    InformeMovilDetalle,
    InformeMovilPdf,
    InformeMovilValidar,
    InformeMovilDesvalidar,
    InformeMovilInformarParcial,
)
from .views_lab import (
    CatalogoLabMovil,
    FavoritosLabMovil,
    OrdenesLabMovil,
    PacienteContextoLabMovil,
    PacientesLabMovil,
    RestriccionesEnsayosLabMovil,
)
from .views_consultas import ConsultasMovil
from .views_estudios import EstudioInformePdfMovil, EstudioMovilDetalle, EstudiosMovil
from .views_pedidos_estudio import PedidosEstudioMovil
from .views_reservas import (
    ComprobanteReservaCBU,
    ConfirmarReservaCBU,
    CorregirReservaCBU,
    CotizarReservaCBU,
    DescartarReservaCBU,
    MedicosReservaCBU,
    MisReservasCBU,
    RetenerReservaCBU,
    SlotsReservaCBU,
    VerificacionReservasCBU,
)
from .views_finanzas import CierresPanel, MedicosPanel, ResumenPanel
from . import views_caja
from .views_devoluciones import (
    CompensacionesVerificacion,
    ConfirmarDevolucion,
    HorariosCompensacion,
    MisCompensaciones,
    PedirDevolucion,
    ReubicarTurno,
)

urlpatterns = [
    path('institucion/', InstitucionMovil.as_view()),
    path('login/', LoginMovil.as_view()),
    path('auth/register/', PacienteRegisterView.as_view()),
    path(
        'obras-sociales/',
        ObraSocialViewSet.as_view({'get': 'list'}),
        name='movil-obras-sociales',
    ),
    path('me/', MiPerfil.as_view()),
    # TURNOS-M04: solo el médico de la sesión (sin id de médico en la URL).
    path('configuracion-consultas/', ConfiguracionConsultasMovil.as_view()),
    path('configuracion-consultas/opciones/', OpcionesConfiguracionMovil.as_view()),
    # TURNOS-M05: reserva con transferencia al CBU del médico (piloto).
    path('reservas-cbu/', MisReservasCBU.as_view()),
    path('reservas-cbu/medicos/', MedicosReservaCBU.as_view()),
    path('reservas-cbu/medicos/<int:pk>/slots/', SlotsReservaCBU.as_view()),
    path('reservas-cbu/cotizar/', CotizarReservaCBU.as_view()),
    path('reservas-cbu/retener/', RetenerReservaCBU.as_view()),
    path('reservas-cbu/verificacion/', VerificacionReservasCBU.as_view()),
    path('reservas-cbu/<int:pk>/comprobante/', ComprobanteReservaCBU.as_view()),
    path('reservas-cbu/<int:pk>/corregir/', CorregirReservaCBU.as_view()),
    path('reservas-cbu/<int:pk>/descartar/', DescartarReservaCBU.as_view()),
    path('reservas-cbu/<int:pk>/confirmar/', ConfirmarReservaCBU.as_view()),
    # TURNOS-M09b: cancelación de un turno pagado (reubicar o devolver).
    path('compensaciones/', MisCompensaciones.as_view()),
    path('compensaciones/verificacion/', CompensacionesVerificacion.as_view()),
    path('compensaciones/<int:pk>/horarios/', HorariosCompensacion.as_view()),
    path('compensaciones/<int:pk>/devolucion/', PedirDevolucion.as_view()),
    path('compensaciones/<int:pk>/reubicar/', ReubicarTurno.as_view()),
    path('compensaciones/<int:pk>/confirmar-devolucion/', ConfirmarDevolucion.as_view()),
    # TURNOS-M09d: caja presencial (app).
    path('caja/', include(views_caja.rutas(movil=True))),
    # TURNOS-M09c: panel económico y cierres por profesional.
    path('finanzas/medicos/', MedicosPanel.as_view()),
    path('finanzas/<int:medico_id>/resumen/', ResumenPanel.as_view()),
    path('finanzas/<int:medico_id>/cierres/', CierresPanel.as_view()),
    path('logout/', LogoutMovil.as_view()),
    path('push/', PushMovil.as_view()),
    path('llamado-activo/', LlamadoActivoMovil.as_view()),
    path('recepcion/hoy/', RecepcionHoyMovil.as_view()),
    path('recepcion/estoy-en-sala/', EstoyEnSalaMovil.as_view()),
    path('recepcion/anuncio-lab/', AnuncioLabMovil.as_view()),
    path('medicos/', MedicosMovil.as_view({'get': 'list'})),
    path('medicos/<int:pk>/slots/', MedicosMovil.as_view({'get': 'slots'})),
    path('turnos/', TurnosMovil.as_view({'get': 'list'})),
    path('turnos/revision/', TurnosMovil.as_view({'get': 'revision'})),
    path('turnos/reservar-horario/', TurnosMovil.as_view({'post': 'reservar_horario'})),
    path('turnos/<int:pk>/', TurnosMovil.as_view({'get': 'retrieve'})),
    path('turnos/<int:pk>/asistencia/', TurnosMovil.as_view({'post': 'confirmar_asistencia'})),
    path('turnos/<int:pk>/confirmar/', TurnosMovil.as_view({'post': 'confirmar'})),
    # TURNOS-M07a: «Sí, asistiré» / «No asistiré» (turnos presenciales, paciente titular).
    path(
        'turnos/<int:pk>/respuesta-asistencia/',
        TurnosMovil.as_view({'post': 'respuesta_asistencia'}),
    ),
    path('turnos/<int:pk>/cancelar/', TurnosMovil.as_view({'post': 'cancelar'})),
    path('turnos/<int:pk>/reprogramar-horario/', TurnosMovil.as_view({'post': 'reprogramar_horario'})),
    path('turnos/<int:pk>/reprogramar/', TurnosMovil.as_view({'post': 'reprogramar'})),
    path('informes/', InformesMovil.as_view()),
    path('informes/<int:pk>/', InformeMovilDetalle.as_view()),
    path('informes/<int:pk>/pdf/', InformeMovilPdf.as_view()),
    path('informes/<int:pk>/validar/', InformeMovilValidar.as_view()),
    path('informes/<int:pk>/desvalidar/', InformeMovilDesvalidar.as_view()),
    path('informes/<int:pk>/informar-parcial/', InformeMovilInformarParcial.as_view()),
    path('consultas/', ConsultasMovil.as_view()),
    path('estudios/', EstudiosMovil.as_view()),
    path('estudios/<int:pk>/', EstudioMovilDetalle.as_view()),
    path('estudios/<int:pk>/informes/<int:informe_id>/pdf/', EstudioInformePdfMovil.as_view()),
    path('pedidos-estudio/', PedidosEstudioMovil.as_view()),
    path('lab/pacientes/', PacientesLabMovil.as_view()),
    path('lab/pacientes/<int:pk>/contexto/', PacienteContextoLabMovil.as_view()),
    path('lab/pacientes/<int:pk>/restricciones-ensayos/', RestriccionesEnsayosLabMovil.as_view()),
    path('lab/catalogo/', CatalogoLabMovil.as_view()),
    path('lab/favoritos/', FavoritosLabMovil.as_view()),
    path('lab/ordenes/', OrdenesLabMovil.as_view()),
]
