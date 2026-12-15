import React from 'react';
import {
  Box,
  Typography,
  Card,
  CardActionArea,
  Avatar,
  Paper,
  Chip,
} from '@mui/material';
import { alpha } from '@mui/material/styles';
import {
  CalendarToday,
  LocalHospital,
  Search,
  Folder,
  Hotel,
  Science,
  EventAvailable,
  Biotech,
  ChevronRight,
} from '@mui/icons-material';
import { useNavigate } from 'react-router-dom';
import AnnouncementsBanner from '../components/AnnouncementsBanner';
import ResumenDelDia from '../components/ResumenDelDia';
import { useData } from '../contexts/DataContext';
import type { User } from '../types';
import {
  canAccessArchivosMedicos,
  canAccessAtenciones,
  canAccessGuardia,
  canAccessInternacion,
  canAccessPacientes,
  canAccessPortal,
  canAccessPortalTurnos,
  canAccessSolicitudes,
} from '../utils/permissions';
import { canAccessLimsPendientes } from '../utils/limsAccess';
import { canAccessTurnosAgenda } from '../utils/turnoPermissions';
import { accessIconSx, emptyStateSx } from '../components/common/pageLayoutSx';

interface QuickActionCard {
  title: string;
  description: string;
  icon: React.ReactElement;
  path: string;
  canAccess: (user: User | null) => boolean;
}

const quickActions: QuickActionCard[] = [
  {
    title: 'Buscar Paciente',
    description: 'Buscar y ver información de pacientes',
    icon: <Search />,
    path: '/pacientes',
    canAccess: canAccessPacientes,
  },
  {
    title: 'Ver calendario',
    description: 'Ver calendario de turnos',
    icon: <CalendarToday />,
    path: '/turnos',
    // Agenda staff: el paciente reserva por portal («Mis turnos»).
    canAccess: (u) => canAccessTurnosAgenda(u) && !canAccessPortal(u),
  },
  {
    title: 'Nueva orden',
    description: 'Crear una orden de laboratorio',
    icon: <Science />,
    path: '/laboratorio/pendientes?action=nueva',
    canAccess: canAccessLimsPendientes,
  },
  {
    title: 'Atenciones Clínicas',
    description: 'Ver y gestionar atenciones clínicas',
    icon: <LocalHospital />,
    path: '/atenciones',
    canAccess: canAccessAtenciones,
  },
  {
    title: 'Mis archivos',
    description: 'Ver documentos y archivos médicos',
    icon: <Folder />,
    path: '/archivos',
    canAccess: (u) => canAccessPortal(u) && canAccessArchivosMedicos(u),
  },
  {
    title: 'Mis turnos',
    description: 'Reservar consultas y ver tus turnos',
    icon: <EventAvailable />,
    path: '/portal/turnos',
    canAccess: canAccessPortalTurnos,
  },
  {
    title: 'Análisis clínico',
    description: 'Estado de tus estudios de laboratorio',
    icon: <Biotech />,
    path: '/solicitudes',
    canAccess: (u) => canAccessPortal(u) && canAccessSolicitudes(u),
  },
  {
    title: 'Internación',
    description: 'Gestionar internaciones',
    icon: <Hotel />,
    path: '/internacion',
    canAccess: canAccessInternacion,
  },
  {
    title: 'Guardia',
    description: 'Atenciones de guardia',
    icon: <LocalHospital />,
    path: '/guardia',
    canAccess: canAccessGuardia,
  },
];

const Dashboard: React.FC = () => {
  const { currentUser, isLoading } = useData();
  const navigate = useNavigate();

  if (isLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '50vh' }}>
        <Typography>Cargando...</Typography>
      </Box>
    );
  }

  const filteredActions = currentUser
    ? quickActions.filter((action) => action.canAccess(currentUser))
    : [];

  // Obtener nombre completo del usuario
  const getUserDisplayName = (): string => {
    if (!currentUser) return 'Usuario';
    if (currentUser.first_name && currentUser.last_name) {
      return `${currentUser.first_name} ${currentUser.last_name}`;
    }
    return currentUser.username || 'Usuario';
  };

  // Obtener título según rol
  const getRoleTitle = (): string => {
    if (!currentUser) return '';
    const role = (currentUser.rol || '').toUpperCase();
    if (role === 'MEDICO') return 'Dr.';
    if (role === 'ADMIN') return 'Admin.';
    if (role === 'SECRETARIA' || role === 'SECRETARIA_LAB') return 'Srta.';
    if (role === 'ENFERMERIA') return 'Enf.';
    if (role === 'LABORATORIO') return 'Lab.';
    return 'Sr./Sra.';
  };

  return (
    <Box>
      {/* Cabecera compacta: saludo, rol y especialidad */}
      <Box
        data-testid="dashboard-header"
        sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 2, flexWrap: 'wrap' }}
      >
        <Avatar
          aria-hidden
          sx={{
            width: 44,
            height: 44,
            fontSize: '1.125rem',
            fontWeight: 600,
            color: 'primary.main',
            bgcolor: (t) => alpha(t.palette.primary.main, t.palette.mode === 'dark' ? 0.18 : 0.1),
          }}
        >
          {currentUser?.first_name?.[0] || currentUser?.username?.[0] || 'U'}
        </Avatar>
        <Box sx={{ minWidth: 0, flex: '1 1 240px' }}>
          <Typography
            component="h1"
            sx={{
              fontSize: { xs: '1.375rem', sm: '1.5625rem' },
              fontWeight: 700,
              lineHeight: 1.25,
              letterSpacing: '-0.01em',
              overflowWrap: 'anywhere',
            }}
          >
            Bienvenido, {getRoleTitle()} {getUserDisplayName()}
          </Typography>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mt: 0.5, flexWrap: 'wrap' }}>
            <Chip label={currentUser?.rol || 'Usuario'} size="small" variant="outlined" color="primary" />
            {currentUser?.medico?.especialidad && (
              <Chip label={currentUser.medico.especialidad.nombre} size="small" variant="outlined" />
            )}
          </Box>
        </Box>
      </Box>

      <AnnouncementsBanner audience="staff" />

      {/* Accesos operativos */}
      <Typography
        variant="h5"
        component="h2"
        sx={{ fontSize: '1rem', fontWeight: 600, mb: 1.25, color: 'text.secondary' }}
      >
        Acciones Rápidas
      </Typography>

      <Box
        component="ul"
        aria-label="Acciones Rápidas"
        sx={{
          listStyle: 'none',
          m: 0,
          p: 0,
          display: 'grid',
          gap: 1.5,
          gridTemplateColumns: { xs: '1fr', sm: 'repeat(auto-fill, minmax(260px, 1fr))' },
        }}
      >
        {filteredActions.map((action) => (
          <Box component="li" key={action.title} sx={{ minWidth: 0 }}>
            <Card
              sx={{
                height: '100%',
                transition: 'border-color 0.15s',
                '&:hover': { borderColor: 'primary.main' },
              }}
            >
              <CardActionArea
                onClick={() => navigate(action.path)}
                sx={{
                  height: '100%',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'flex-start',
                  gap: 1.5,
                  px: 2,
                  py: 1.5,
                  '&.Mui-focusVisible': { outline: (t) => `2px solid ${t.palette.primary.main}`, outlineOffset: -2 },
                }}
              >
                <Box sx={accessIconSx} aria-hidden>
                  {action.icon}
                </Box>
                <Box sx={{ minWidth: 0, flex: 1 }}>
                  <Typography component="h3" sx={{ fontSize: '0.9375rem', fontWeight: 600, lineHeight: 1.3 }}>
                    {action.title}
                  </Typography>
                  <Typography variant="body2" color="text.secondary" sx={{ lineHeight: 1.4 }}>
                    {action.description}
                  </Typography>
                </Box>
                <ChevronRight aria-hidden sx={{ color: 'text.secondary', flexShrink: 0 }} />
              </CardActionArea>
            </Card>
          </Box>
        ))}
      </Box>

      {/* Mensaje si no hay acciones disponibles */}
      {filteredActions.length === 0 && (
        <Paper variant="outlined" sx={emptyStateSx}>
          <Typography variant="body1" color="text.secondary">
            No hay acciones disponibles para tu rol
          </Typography>
        </Paper>
      )}

      <ResumenDelDia />
    </Box>
  );
};

export default Dashboard;
