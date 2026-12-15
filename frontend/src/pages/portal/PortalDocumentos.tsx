import React, { useEffect, useMemo, useState } from 'react';
import { Box, Chip, CircularProgress, List, ListItem, ListItemText, Paper, Typography } from '@mui/material';
import PageHeader from '../../components/common/PageHeader';
import { sectionSx, sectionTitleSx } from '../../components/common/pageLayoutSx';
import { useData } from '../../contexts/DataContext';
import { apiClient } from '../../services/apiClient';

interface EstudioRow {
  id: number;
  estado: string;
  practica?: string;
  tipo_estudio_nombre?: string;
  fecha_solicitud?: string;
}

const PortalDocumentos: React.FC = () => {
  const { currentUser, archivosMedicos, loadArchivosMedicos } = useData();
  const [estudios, setEstudios] = useState<EstudioRow[]>([]);
  const [loading, setLoading] = useState(true);
  const pacienteId = currentUser?.paciente?.id;

  useEffect(() => {
    loadArchivosMedicos();
  }, [loadArchivosMedicos]);

  useEffect(() => {
    apiClient
      .get('/estudios-complementarios/', { params: { page_size: 100 } })
      .then((res) => {
        const rows = res.data?.results || res.data || [];
        setEstudios(
          (rows as EstudioRow[]).filter((e) => e.estado === 'ENTREGADO'),
        );
      })
      .catch(() => setEstudios([]))
      .finally(() => setLoading(false));
  }, []);

  const archivos = useMemo(
    () => archivosMedicos.filter((a) => a.paciente_id === pacienteId),
    [archivosMedicos, pacienteId],
  );

  return (
    <Box data-demo="page-portal-documentos">
      <PageHeader titulo="Mis documentos" />
      {loading && <CircularProgress size={24} sx={{ mb: 1 }} />}
      <Paper variant="outlined" sx={sectionSx}>
        <Typography component="h2" sx={sectionTitleSx}>
          Archivos médicos
        </Typography>
        <List dense disablePadding>
          {archivos.length === 0 && (
            <ListItem disableGutters>
              <ListItemText primary="Sin archivos" primaryTypographyProps={{ color: 'text.secondary' }} />
            </ListItem>
          )}
          {archivos.map((a, i) => (
            <ListItem key={a.id} disableGutters divider={i < archivos.length - 1}>
              <ListItemText primary={a.titulo} secondary={a.tipo_archivo} />
            </ListItem>
          ))}
        </List>
      </Paper>
      <Paper variant="outlined" sx={sectionSx}>
        <Typography component="h2" sx={sectionTitleSx}>
          Estudios complementarios entregados
        </Typography>
        <List dense disablePadding>
          {estudios.map((e, i) => (
            <ListItem
              key={e.id}
              disableGutters
              divider={i < estudios.length - 1}
              secondaryAction={<Chip size="small" label={e.estado} variant="outlined" />}
            >
              <ListItemText
                primary={e.tipo_estudio_nombre || e.practica || `Estudio #${e.id}`}
                secondary={
                  e.fecha_solicitud
                    ? new Date(e.fecha_solicitud).toLocaleDateString('es-AR')
                    : undefined
                }
              />
            </ListItem>
          ))}
        </List>
      </Paper>
    </Box>
  );
};

export default PortalDocumentos;
