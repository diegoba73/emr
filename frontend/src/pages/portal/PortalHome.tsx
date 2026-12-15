import React, { useEffect, useState } from 'react';
import { Box, Card, CardActionArea, CircularProgress, Stack, Typography } from '@mui/material';
import { Biotech, ChevronRight, Description, EventAvailable, History } from '@mui/icons-material';
import { useNavigate } from 'react-router-dom';
import PageHeader from '../../components/common/PageHeader';
import { accessIconSx } from '../../components/common/pageLayoutSx';
import AnnouncementsBanner from '../../components/AnnouncementsBanner';
import { useData } from '../../contexts/DataContext';
import { apiService } from '../../services/api';
import type { PortalResumen } from '../../types/bi';

const PortalHome: React.FC = () => {
  const { currentUser } = useData();
  const navigate = useNavigate();
  const [resumen, setResumen] = useState<PortalResumen | null>(null);
  const [loading, setLoading] = useState(true);
  const pacienteId = currentUser?.paciente?.id || (currentUser as { paciente_id?: number })?.paciente_id;

  useEffect(() => {
    if (!pacienteId) {
      setLoading(false);
      return;
    }
    apiService
      .getPortalResumen(pacienteId)
      .then(setResumen)
      .catch(() => setResumen(null))
      .finally(() => setLoading(false));
  }, [pacienteId]);

  const tiles = [
    { title: 'Mis turnos', path: '/portal/turnos', value: resumen?.proximos_turnos, icon: <EventAvailable /> },
    {
      title: 'Resultados de laboratorio',
      path: '/portal/resultados',
      value: resumen?.resultados_laboratorio_listos,
      icon: <Biotech />,
    },
    { title: 'Documentos', path: '/portal/documentos', value: resumen?.documentos_total, icon: <Description /> },
    { title: 'Mi historia', path: '/portal/historia', value: undefined, icon: <History /> },
  ];

  return (
    <Box data-demo="page-portal">
      <PageHeader titulo="Portal del paciente" contexto="Consultá turnos, resultados liberados y documentos." />
      <AnnouncementsBanner audience="paciente" />
      {loading && <CircularProgress size={24} sx={{ mb: 1 }} />}
      <Box
        component="ul"
        aria-label="Accesos del portal"
        sx={{
          listStyle: 'none',
          m: 0,
          p: 0,
          display: 'grid',
          gridTemplateColumns: { xs: '1fr', sm: 'repeat(auto-fill, minmax(260px, 1fr))' },
          gap: 1.5,
        }}
      >
        {tiles.map((t) => (
          <Box component="li" key={t.path} sx={{ minWidth: 0 }}>
            <Card sx={{ height: '100%', '&:hover': { borderColor: 'primary.main' } }}>
              <CardActionArea
                onClick={() => navigate(t.path)}
                sx={{ height: '100%', display: 'flex', alignItems: 'center', gap: 1.5, px: 2, py: 1.5 }}
              >
                <Box sx={accessIconSx} aria-hidden>
                  {t.icon}
                </Box>
                <Typography component="h2" sx={{ flex: 1, minWidth: 0, fontSize: '0.9375rem', fontWeight: 600 }}>
                  {t.title}
                </Typography>
                {t.value != null && (
                  <Typography
                    component="span"
                    color="primary"
                    sx={{ fontSize: '1.375rem', fontWeight: 700, fontVariantNumeric: 'tabular-nums' }}
                  >
                    {t.value}
                  </Typography>
                )}
                <ChevronRight aria-hidden sx={{ color: 'text.secondary' }} />
              </CardActionArea>
            </Card>
          </Box>
        ))}
      </Box>
      <Stack sx={{ mt: 2 }}>
        <Typography variant="caption" color="text.secondary">
          Usuario: {currentUser?.username}
        </Typography>
      </Stack>
    </Box>
  );
};

export default PortalHome;
