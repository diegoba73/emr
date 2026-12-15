import React, { useEffect, useState } from 'react';
import {
  Box,
  Button,
  Chip,
  CircularProgress,
  List,
  ListItem,
  ListItemText,
  Paper,
} from '@mui/material';
import PageHeader from '../../components/common/PageHeader';
import { emptyStateSx, tableSurfaceSx } from '../../components/common/pageLayoutSx';
import toast from 'react-hot-toast';
import { useData } from '../../contexts/DataContext';
import { downloadInformeLimsPdf, listSolicitudesExamen } from '../../services/limsApi';
import type { SolicitudExamenLims } from '../../types/lims';
import { formatFechaHoraDisplay } from '../../utils/dateFieldFormat';

const LISTOS = new Set(['FINALIZADO']);

const PortalResultados: React.FC = () => {
  const { currentUser } = useData();
  const [ordenes, setOrdenes] = useState<SolicitudExamenLims[]>([]);
  const [loading, setLoading] = useState(true);
  const pacienteId = currentUser?.paciente?.id;

  useEffect(() => {
    if (!pacienteId) {
      setLoading(false);
      return;
    }
    listSolicitudesExamen({ paciente: pacienteId })
      .then((all) => setOrdenes(all.filter((o) => LISTOS.has(o.estado))))
      .catch(() => setOrdenes([]))
      .finally(() => setLoading(false));
  }, [pacienteId]);

  const onPdf = async (id: number) => {
    try {
      await downloadInformeLimsPdf(id);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'No se pudo descargar el PDF');
    }
  };

  return (
    <Box data-demo="page-portal-resultados">
      <PageHeader titulo="Resultados de laboratorio" />
      {loading && <CircularProgress size={24} sx={{ mb: 1 }} />}
      <Paper variant="outlined" sx={tableSurfaceSx}>
        <List disablePadding>
          {ordenes.length === 0 && !loading && (
            <ListItem sx={emptyStateSx}>
              <ListItemText primary="No hay resultados liberados" />
            </ListItem>
          )}
          {ordenes.map((o, i) => (
            <ListItem
              key={o.id}
              divider={i < ordenes.length - 1}
              sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, alignItems: 'center' }}
            >
              <ListItemText
                sx={{ flex: '1 1 180px', minWidth: 0 }}
                primary={o.numero || `Orden #${o.id}`}
                primaryTypographyProps={{ fontWeight: 600 }}
                secondary={
                  o.fecha_solicitud
                    ? formatFechaHoraDisplay(o.fecha_solicitud)
                    : undefined
                }
              />
              <Chip size="small" label={o.estado} variant="outlined" color="success" />
              <Button size="small" variant="outlined" onClick={() => onPdf(o.id)}>
                PDF
              </Button>
            </ListItem>
          ))}
        </List>
      </Paper>
    </Box>
  );
};

export default PortalResultados;
