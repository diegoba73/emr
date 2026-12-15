import React, { useEffect, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Collapse,
  IconButton,
  Typography,
} from '@mui/material';
import { Campaign as CampaignIcon, Close as CloseIcon } from '@mui/icons-material';
import { listNovedadesActivas, type Novedad } from '../services/novedadesApi';

export type AnnouncementAudience = 'staff' | 'paciente' | 'all';

export interface AnnouncementsBannerProps {
  /** Quién ve el home: staff (dashboard) o paciente (portal). */
  audience?: AnnouncementAudience;
  /** Título del bloque. */
  heading?: string;
  /** Segundos entre rotaciones (default 30). */
  intervalSec?: number;
}

/**
 * Carrusel de novedades en Inicio: una a la vez, rotación indefinida.
 */
const AnnouncementsBanner: React.FC<AnnouncementsBannerProps> = ({
  audience = 'all',
  heading = 'Novedades',
  intervalSec = 30,
}) => {
  const [items, setItems] = useState<Novedad[]>([]);
  const [index, setIndex] = useState(0);
  const [dismissed, setDismissed] = useState(false);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const audiencia = audience === 'paciente' ? 'paciente' : 'staff';
    listNovedadesActivas(audiencia)
      .then((rows) => {
        if (!cancelled) {
          setItems(rows);
          setIndex(0);
        }
      })
      .catch(() => {
        if (!cancelled) setItems([]);
      })
      .finally(() => {
        if (!cancelled) setLoaded(true);
      });
    return () => {
      cancelled = true;
    };
  }, [audience]);

  useEffect(() => {
    if (dismissed || items.length <= 1) return undefined;
    const ms = Math.max(5, intervalSec) * 1000;
    const id = window.setInterval(() => {
      setIndex((i) => (i + 1) % items.length);
    }, ms);
    return () => window.clearInterval(id);
  }, [dismissed, items.length, intervalSec]);

  if (!loaded || !items.length) {
    return null;
  }

  if (dismissed) {
    return (
      <Box sx={{ mb: 1.5, display: 'flex', justifyContent: 'flex-end' }}>
        <Button
          size="small"
          variant="text"
          startIcon={<CampaignIcon fontSize="small" />}
          onClick={() => setDismissed(false)}
        >
          Mostrar {heading.toLowerCase()}
        </Button>
      </Box>
    );
  }

  const item = items[index % items.length];

  return (
    <Collapse in={!dismissed}>
      <Alert
        severity="info"
        variant="outlined"
        icon={<CampaignIcon fontSize="inherit" />}
        data-testid="announcements-banner"
        sx={{ mb: 2, alignItems: 'flex-start', bgcolor: 'background.paper' }}
        action={
          <IconButton
            aria-label="Ocultar novedades"
            color="inherit"
            size="small"
            onClick={() => setDismissed(true)}
          >
            <CloseIcon fontSize="inherit" />
          </IconButton>
        }
      >
        <Typography variant="subtitle1" fontWeight={700} component="h2" sx={{ mb: 0.5 }}>
          {heading}
        </Typography>
        <Box
          key={item.id}
          data-testid="announcement-slide"
          sx={{ minHeight: 56 }}
          aria-live="polite"
        >
          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, alignItems: 'baseline' }}>
            <Typography variant="body1" fontWeight={600} component="span">
              {item.titulo}
            </Typography>
            {item.fecha ? (
              <Typography variant="caption" color="text.secondary" component="span">
                {item.fecha}
              </Typography>
            ) : null}
          </Box>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.25 }}>
            {item.cuerpo}
          </Typography>
        </Box>
        {items.length > 1 && (
          <Box
            sx={{ display: 'flex', gap: 0.75, mt: 1.25, alignItems: 'center' }}
            aria-label={`Novedad ${index + 1} de ${items.length}`}
          >
            {items.map((n, i) => (
              <Box
                key={n.id}
                component="button"
                type="button"
                aria-label={`Ir a novedad ${i + 1}`}
                aria-current={i === index ? 'true' : undefined}
                onClick={() => setIndex(i)}
                sx={{
                  width: i === index ? 18 : 8,
                  height: 8,
                  border: 0,
                  borderRadius: 999,
                  p: 0,
                  cursor: 'pointer',
                  bgcolor: i === index ? 'primary.main' : 'action.disabled',
                  transition: 'width 0.2s, background-color 0.2s',
                }}
              />
            ))}
          </Box>
        )}
      </Alert>
    </Collapse>
  );
};

export default AnnouncementsBanner;
