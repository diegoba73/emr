import React, { useEffect, useState } from 'react';
import { Box, CircularProgress, Paper } from '@mui/material';
import PageHeader from '../../components/common/PageHeader';
import { sectionSx } from '../../components/common/pageLayoutSx';
import { useData } from '../../contexts/DataContext';
import { apiService } from '../../services/api';
import { useNavigate } from 'react-router-dom';
import Timeline, { TimelineItem } from '../../components/patient360/Timeline';
import type { PacienteTimelineEvent } from '../../types';
import { mapTimelineEvent } from './portalTimelineUtils';

const PortalHistoria: React.FC = () => {
  const { currentUser } = useData();
  const navigate = useNavigate();
  const [items, setItems] = useState<TimelineItem[]>([]);
  const [loading, setLoading] = useState(true);
  const pacienteId = currentUser?.paciente?.id;

  useEffect(() => {
    if (!pacienteId) {
      setLoading(false);
      return;
    }
    apiService
      .getPacienteTimeline(pacienteId)
      .then((events: PacienteTimelineEvent[]) => {
        setItems(
          events
            .map((ev) => mapTimelineEvent(ev, navigate))
            .filter((x): x is TimelineItem => Boolean(x)),
        );
      })
      .catch(() => setItems([]))
      .finally(() => setLoading(false));
  }, [pacienteId, navigate]);

  return (
    <Box data-demo="page-portal-historia">
      <PageHeader titulo="Mi historia clínica" contexto="Línea de tiempo de solo lectura." />
      <Paper variant="outlined" sx={sectionSx}>
        {loading ? <CircularProgress size={24} /> : <Timeline items={items} />}
      </Paper>
    </Box>
  );
};

export default PortalHistoria;
