import HorariosMedicos from './pages/HorariosMedicos';
import {
  canAccessRecepcion,
  canConfigRecepcion,
  canManageHorarios,
} from './utils/permissions';
import RecepcionTablero from './pages/RecepcionTablero';
import RecepcionConfig from './pages/RecepcionConfig';
import QrAnuncioImprimible from './pages/QrAnuncioImprimible';
import PantallaSala from './pages/PantallaSala';
import KioscoRecepcion from './pages/KioscoRecepcion';
import EsperaPaciente from './pages/EsperaPaciente';
import React, { useMemo } from 'react';
import { Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { ThemeProvider } from '@mui/material/styles';
import { CssBaseline, Box, Alert, CircularProgress } from '@mui/material';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Toaster } from 'react-hot-toast';

import './App.css';
import AppLayout from './components/layout/AppLayout';
import Dashboard from './pages/Dashboard';
import Pacientes from './pages/Pacientes';
import FusionPacientes from './pages/FusionPacientes';
import Turnos from './pages/Turnos';
import Solicitudes from './pages/Solicitudes';
import SolicitudLabDetalle from './pages/SolicitudLabDetalle';
import ArchivosMedicos from './pages/ArchivosMedicos';
import EstudiosComplementarios from './pages/EstudiosComplementarios';
import EstudioComplementarioDetalle from './pages/EstudioComplementarioDetalle';
import PedidosEstudioBandeja from './pages/PedidosEstudioBandeja';
import CatalogoAgendaEstudios from './pages/CatalogoAgendaEstudios';
import Login from './pages/Login';
import Register from './pages/Register';
import DemoLanding from './pages/DemoLanding';
import DemoTourHost from './demo/DemoTourHost';
import Medicos from './pages/Medicos';
import Profesionales from './pages/Profesionales';
import GestionUsuarios from './pages/GestionUsuarios';
import Perfil from './pages/Perfil';
import Recursos from './pages/Recursos';
import NovedadesAdmin from './pages/NovedadesAdmin';
import DiagnosticosCIE10 from './pages/catalogos/DiagnosticosCIE10';
import EstudiosDiagnostico from './pages/catalogos/EstudiosDiagnostico';
import Procedimientos from './pages/catalogos/Procedimientos';
import Cirugias from './pages/catalogos/Cirugias';
import Medicamentos from './pages/catalogos/Medicamentos';
import Especialidades from './pages/catalogos/Especialidades';
import TiposDieta from './pages/catalogos/TiposDieta';
import { ConfirmDialogHost } from './components/common/ConfirmDialog';
import { DataProvider, useData } from './contexts/DataContext';
import { ThemeModeProvider, useThemeMode } from './contexts/ThemeModeContext';
import { buildAppTheme } from './theme/buildAppTheme';
import AtencionesClinicasPage from './modules/atenciones/AtencionesClinicasPage';
import GuardiaPage from './pages/GuardiaPage';
import InternacionDashboard from './pages/InternacionDashboard';
import ListaExamenesTest from './pages/laboratorio/ListaExamenesTest';
import OrdenesLims from './pages/laboratorio/OrdenesLims';
import OrdenesLimsPendientes from './pages/laboratorio/OrdenesLimsPendientes';
import OrdenLimsDetalle from './pages/laboratorio/OrdenLimsDetalle';
import MuestraConsultaPage from './pages/laboratorio/MuestraConsultaPage';
import RecepcionMuestrasPage from './pages/laboratorio/RecepcionMuestrasPage';
import TiposMuestraCatalogo from './pages/laboratorio/TiposMuestraCatalogo';
import ExamenesCatalogo from './pages/laboratorio/ExamenesCatalogo';
import PanelesCatalogo from './pages/laboratorio/PanelesCatalogo';
import PaquetesMovilCatalogo from './pages/laboratorio/PaquetesMovilCatalogo';
import MicrobiologiaHub from './pages/laboratorio/MicrobiologiaHub';
import MicrobiologiaEstudios from './pages/laboratorio/MicrobiologiaEstudios';
import MicrobiologiaEstudioDetalle from './pages/laboratorio/MicrobiologiaEstudioDetalle';
import MicrobiologiaCatalogos from './pages/laboratorio/MicrobiologiaCatalogos';
import InventarioPage from './pages/laboratorio/inventario/InventarioPage';
import QcHubPage from './pages/laboratorio/qc/QcHubPage';
import AnalyticsAnalitosPage from './pages/laboratorio/AnalyticsAnalitosPage';
import EstadisticasPage from './pages/laboratorio/EstadisticasPage';
import FiltrosAvanzadosPage from './pages/laboratorio/FiltrosAvanzadosPage';
import InstrumentosPage from './pages/laboratorio/InstrumentosPage';
import PatientDashboard from './components/patient360/PatientDashboard';
import AuditEventsPage from './pages/AuditEventsPage';
import BiDashboard from './pages/BiDashboard';
import PortalHome from './pages/portal/PortalHome';
import PortalTurnos from './pages/portal/PortalTurnos';
import PortalResultados from './pages/portal/PortalResultados';
import PortalDocumentos from './pages/portal/PortalDocumentos';
import PortalHistoria from './pages/portal/PortalHistoria';
import type { User } from './types';
import {
  canAccessArchivosMedicos,
  canAccessAtenciones,
  canAccessAuditoria,
  canAccessBiDashboard,
  canAccessEstadisticasLims,
  canAccessCatalogosClinicos,
  canAccessGuardia,
  canAccessMedicos,
  canAccessPaciente360,
  canAccessPacientes,
  canFusionarPacientes,
  canAccessInternacion,
  canAccessPortal,
  canAccessPortalDocumentos,
  canAccessPortalHistoria,
  canAccessPortalResultados,
  canAccessPortalTurnos,
  canAccessSolicitudes,
  canManageNovedades,
  isPacienteRole,
} from './utils/permissions';
import { canAccessEstudiosModule, canAsignarTurnoEstudio } from './modules/estudios/permissions';
import {
  canAccessLimsModule,
  canAccessLimsCatalogos,
  canAccessLimsPendientes,
  canAccessLimsOrdenes,
  canAccessFiltrosAvanzados,
  canAccessMicrobiologia,
  canAccessMicrobiologiaLectura,
  canAccessMicrobiologiaListado,
  canOpenDetalleOrdenLab,
  canOperateLims,
} from './utils/limsAccess';
import { canAccessTurnosAgenda } from './utils/turnoPermissions';

// Create query client
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

interface ProtectedRouteProps {
  children: React.ReactNode;
  currentUser: User | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  requiredRole?: string | string[];
  canAccess?: (user: User | null) => boolean;
}

const ProtectedRoute: React.FC<ProtectedRouteProps> = ({ 
  children, 
  currentUser, 
  isAuthenticated, 
  isLoading,
  requiredRole,
  canAccess,
}) => {
  const location = useLocation();

  // Mostrar loading mientras se verifica la autenticación
  if (isLoading) {
    return (
      <Box
        sx={{
          display: 'flex',
          justifyContent: 'center',
          alignItems: 'center',
          height: '100vh',
          bgcolor: 'background.default',
        }}
      >
        <CircularProgress size={36} aria-label="Cargando" />
      </Box>
    );
  }

  // Redirigir a login si no está autenticado (conservar destino para volver después)
  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }
  
  if (canAccess && !canAccess(currentUser)) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">No tiene permisos para acceder a esta sección.</Alert>
      </Box>
    );
  }

  // Verificar roles si se requiere (legacy; preferir canAccess)
  if (requiredRole) {
    const roles = Array.isArray(requiredRole) ? requiredRole : [requiredRole];
    const userRole = (currentUser?.rol || '').toUpperCase();
    const isSuperuser = currentUser?.is_superuser;
    
    if (!isSuperuser && !roles.some(role => userRole === role.toUpperCase())) {
      return (
        <Box sx={{ p: 3 }}>
          <Alert severity="error">No tiene permisos para acceder a esta sección.</Alert>
        </Box>
      );
    }
  }
  
  return <>{children}</>;
};

const AppContent: React.FC = () => {
  const { currentUser, isAuthenticated, isLoading } = useData();

  return (
    <div className="App">
      <Routes>
        {/* Rutas públicas */}
        <Route path="/login" element={<Login />} />
        <Route path="/register" element={<Register />} />
        <Route path="/demo" element={<DemoLanding />} />
        <Route path="/pantalla-sala" element={<PantallaSala />} />
        <Route path="/kiosco-recepcion" element={<KioscoRecepcion />} />
        <Route path="/espera/:token" element={<EsperaPaciente />} />

        {/* Rutas protegidas con AppLayout (barra superior y menú desplegable en móvil) */}
        <Route
          element={
            <ProtectedRoute
              currentUser={currentUser}
              isAuthenticated={isAuthenticated}
              isLoading={isLoading}
            >
              <AppLayout />
            </ProtectedRoute>
          }
        >
          <Route
            path="/"
            element={
              <Navigate to={isPacienteRole(currentUser) ? '/portal' : '/dashboard'} replace />
            }
          />
          <Route
            path="/dashboard"
            element={
              isPacienteRole(currentUser) ? (
                <Navigate to="/portal" replace />
              ) : (
                <Dashboard />
              )
            }
          />
          <Route
            path="/bi"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessBiDashboard}
              >
                <BiDashboard />
              </ProtectedRoute>
            }
          />
          <Route path="/indicadores" element={<Navigate to="/bi" replace />} />
          <Route
            path="/portal"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessPortal}
              >
                <PortalHome />
              </ProtectedRoute>
            }
          />
          <Route
            path="/portal/turnos"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessPortalTurnos}
              >
                <PortalTurnos />
              </ProtectedRoute>
            }
          />
          <Route
            path="/portal/resultados"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessPortalResultados}
              >
                <PortalResultados />
              </ProtectedRoute>
            }
          />
          <Route
            path="/portal/documentos"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessPortalDocumentos}
              >
                <PortalDocumentos />
              </ProtectedRoute>
            }
          />
          <Route
            path="/portal/historia"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessPortalHistoria}
              >
                <PortalHistoria />
              </ProtectedRoute>
            }
          />
          <Route
            path="/pacientes"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessPacientes}
              >
                <Pacientes />
              </ProtectedRoute>
            }
          />
          <Route
            path="/pacientes/fusionar"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canFusionarPacientes}
              >
                <FusionPacientes />
              </ProtectedRoute>
            }
          />
          <Route
            path="/paciente/:id"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessPaciente360}
              >
                <PatientDashboard />
              </ProtectedRoute>
            }
          />
          <Route
            path="/turnos"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessTurnosAgenda}
              >
                <Turnos />
              </ProtectedRoute>
            }
          />
          <Route path="/medico/cola" element={<Navigate to="/recepcion" replace />} />
          <Route
            path="/recepcion"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessRecepcion}
              >
                <RecepcionTablero />
              </ProtectedRoute>
            }
          />
          <Route
            path="/recepcion/config"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canConfigRecepcion}
              >
                <RecepcionConfig />
              </ProtectedRoute>
            }
          />
          <Route
            path="/recepcion/qr-anuncio"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessRecepcion}
              >
                <QrAnuncioImprimible />
              </ProtectedRoute>
            }
          />
          <Route
            path="/atenciones"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessAtenciones}
              >
                <AtencionesClinicasPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/guardia"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessGuardia}
              >
                <GuardiaPage />
              </ProtectedRoute>
            }
          />
          <Route path="/mis-consultas" element={<Navigate to="/atenciones" replace />} />
          <Route
            path="/internacion"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessInternacion}
              >
                <InternacionDashboard />
              </ProtectedRoute>
            }
          />
          <Route
            path="/solicitudes"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessSolicitudes}
              >
                <Solicitudes />
              </ProtectedRoute>
            }
          />
          <Route
            path="/solicitudes/:id"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessSolicitudes}
              >
                <SolicitudLabDetalle />
              </ProtectedRoute>
            }
          />
          <Route
            path="/archivos"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessArchivosMedicos}
              >
                <ArchivosMedicos />
              </ProtectedRoute>
            }
          />
          <Route path="/archivos-medicos" element={<Navigate to="/archivos" replace />} />
          <Route
            path="/estudios-complementarios"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessEstudiosModule}
              >
                <EstudiosComplementarios />
              </ProtectedRoute>
            }
          />
          <Route
            path="/estudios-complementarios/pedidos"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAsignarTurnoEstudio}
              >
                <PedidosEstudioBandeja />
              </ProtectedRoute>
            }
          />
          <Route
            path="/estudios-complementarios/catalogo-agenda"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAsignarTurnoEstudio}
              >
                <CatalogoAgendaEstudios />
              </ProtectedRoute>
            }
          />
          <Route
            path="/estudios-complementarios/:id"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessEstudiosModule}
              >
                <EstudioComplementarioDetalle />
              </ProtectedRoute>
            }
          />
          <Route path="/horarios-medicos" element={
            <ProtectedRoute currentUser={currentUser} isAuthenticated={isAuthenticated}
              isLoading={isLoading} canAccess={canManageHorarios}><HorariosMedicos /></ProtectedRoute>
          } />
          <Route
            path="/medicos"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessMedicos}
              >
                <Medicos />
              </ProtectedRoute>
            }
          />
          <Route
            path="/profesionales"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessMedicos}
              >
                <Profesionales />
              </ProtectedRoute>
            }
          />
          <Route path="/perfil" element={<Perfil />} />
          <Route
            path="/usuarios"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                requiredRole="ADMIN"
              >
                <GestionUsuarios />
              </ProtectedRoute>
            }
          />
          <Route
            path="/recursos"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                requiredRole="ADMIN"
              >
                <Recursos />
              </ProtectedRoute>
            }
          />
          <Route
            path="/novedades"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canManageNovedades}
              >
                <NovedadesAdmin />
              </ProtectedRoute>
            }
          />
          <Route
            path="/catalogos/diagnosticos"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                requiredRole={['ADMIN', 'MEDICO']}
                canAccess={canAccessCatalogosClinicos}
              >
                <DiagnosticosCIE10 />
              </ProtectedRoute>
            }
          />
          <Route
            path="/catalogos/estudios"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                requiredRole={['ADMIN', 'MEDICO']}
                canAccess={canAccessCatalogosClinicos}
              >
                <EstudiosDiagnostico />
              </ProtectedRoute>
            }
          />
          <Route
            path="/catalogos/procedimientos"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                requiredRole={['ADMIN', 'MEDICO']}
                canAccess={canAccessCatalogosClinicos}
              >
                <Procedimientos />
              </ProtectedRoute>
            }
          />
          <Route
            path="/catalogos/cirugias"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                requiredRole={['ADMIN', 'MEDICO']}
                canAccess={canAccessCatalogosClinicos}
              >
                <Cirugias />
              </ProtectedRoute>
            }
          />
          <Route
            path="/catalogos/medicamentos"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                requiredRole={['ADMIN', 'MEDICO']}
                canAccess={canAccessCatalogosClinicos}
              >
                <Medicamentos />
              </ProtectedRoute>
            }
          />
          <Route
            path="/catalogos/especialidades"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                requiredRole={['ADMIN', 'MEDICO']}
                canAccess={canAccessCatalogosClinicos}
              >
                <Especialidades />
              </ProtectedRoute>
            }
          />
          <Route
            path="/catalogos/tipos-dieta"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessInternacion}
              >
                <TiposDieta />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/pendientes"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessLimsPendientes}
              >
                <OrdenesLimsPendientes />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/ordenes/:id"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canOpenDetalleOrdenLab}
              >
                <OrdenLimsDetalle />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/ordenes"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessLimsOrdenes}
              >
                <OrdenesLims />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/muestras/consulta"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessLimsModule}
              >
                <MuestraConsultaPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/muestras/recepcion"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canOperateLims}
              >
                <RecepcionMuestrasPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/examenes-test"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessLimsModule}
              >
                <ListaExamenesTest />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/microbiologia/estudios/:id"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessMicrobiologiaLectura}
              >
                <MicrobiologiaEstudioDetalle />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/microbiologia/estudios"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessMicrobiologiaListado}
              >
                <MicrobiologiaEstudios />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/catalogos/examenes"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessLimsCatalogos}
              >
                <ExamenesCatalogo />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/catalogos/tipos-muestra"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessLimsCatalogos}
              >
                <TiposMuestraCatalogo />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/catalogos/paneles"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessLimsCatalogos}
              >
                <PanelesCatalogo />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/catalogos/paquetes-movil"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessLimsCatalogos}
              >
                <PaquetesMovilCatalogo />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/microbiologia/catalogos"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessMicrobiologia}
              >
                <MicrobiologiaCatalogos />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/microbiologia"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessMicrobiologia}
              >
                <MicrobiologiaHub />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/inventario"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessLimsModule}
              >
                <InventarioPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/qc"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessLimsModule}
              >
                <QcHubPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/analytics"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessLimsModule}
              >
                <AnalyticsAnalitosPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/estadisticas"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessEstadisticasLims}
              >
                <EstadisticasPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/filtros-avanzados"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessFiltrosAvanzados}
              >
                <FiltrosAvanzadosPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/laboratorio/instrumentos"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessLimsModule}
              >
                <InstrumentosPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/auditoria"
            element={
              <ProtectedRoute
                currentUser={currentUser}
                isAuthenticated={isAuthenticated}
                isLoading={isLoading}
                canAccess={canAccessAuditoria}
              >
                <AuditEventsPage />
              </ProtectedRoute>
            }
          />
        </Route>
      </Routes>
    </div>
  );
};

const AppThemedTree: React.FC = () => {
  const { mode } = useThemeMode();
  const theme = useMemo(() => buildAppTheme(mode), [mode]);

  return (
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <QueryClientProvider client={queryClient}>
        <DataProvider>
          <AppContent />
          <DemoTourHost />
          <ConfirmDialogHost />
          <Toaster
            position="top-right"
            toastOptions={{
              duration: 4000,
              error: { duration: 7000 },
              style: {
                background: mode === 'dark' ? '#2d2d2d' : '#363636',
                color: '#fff',
              },
            }}
          />
        </DataProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
};

const App: React.FC = () => (
  <ThemeModeProvider>
    <AppThemedTree />
  </ThemeModeProvider>
);

export default App;
