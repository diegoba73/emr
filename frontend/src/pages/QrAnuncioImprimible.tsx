import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Box, Button, Paper, TextField, Typography } from '@mui/material';
import QrCodeImage from '../components/recepcion/QrCodeImage';
import { getKioscoConfig } from '../services/recepcionApi';
import {
  buildKioscoAnuncioUrl,
  getStoredKioscoPublicOrigin,
  resolveKioscoPublicOrigin,
  setStoredKioscoPublicOrigin,
} from '../utils/kioscoPublicOrigin';

/**
 * Cartel imprimible: QR fijo que abre el anuncio de llegada (/kiosco-recepcion).
 * Nunca apunta al APK de la app móvil.
 * En CEHTA/prod apunta a la URL pública del EMR (no IP LAN).
 * Ruta staff: /recepcion/qr-anuncio
 */

/** Alertas de configuración: textos largos (variables, URLs) envuelven dentro del ancho del teléfono. */
const qrAlertWrapSx = {
  minWidth: 0,
  '& .MuiAlert-message': { minWidth: 0, flex: 1, overflowWrap: 'anywhere' },
  '& code': { overflowWrap: 'anywhere', wordBreak: 'break-word' },
} as const;

/** Campo de origen: ancho completo en teléfono, mínimo 280 px desde sm. */
const qrHostFieldSx = {
  minWidth: { xs: 0, sm: 280 },
  width: { xs: '100%', sm: 'auto' },
} as const;

const QrAnuncioImprimible: React.FC = () => {
  const [apiAnuncioUrl, setApiAnuncioUrl] = useState('');
  const [apiOrigin, setApiOrigin] = useState('');
  const [hostDraft, setHostDraft] = useState(() => {
    const stored = getStoredKioscoPublicOrigin();
    if (!stored) return '';
    try {
      return new URL(stored).host;
    } catch {
      return stored.replace(/^https?:\/\//i, '');
    }
  });
  const [publicOrigin, setPublicOrigin] = useState(() => resolveKioscoPublicOrigin());

  useEffect(() => {
    void getKioscoConfig()
      .then((cfg) => {
        if (cfg.anuncio_url) {
          setApiAnuncioUrl(cfg.anuncio_url);
        }
        if (cfg.espera_origin) {
          setApiOrigin(cfg.espera_origin);
          const next = resolveKioscoPublicOrigin(cfg.espera_origin);
          if (next) setPublicOrigin(next);
        }
      })
      .catch(() => undefined);
  }, []);

  const anuncioUrl = useMemo(() => {
    // Override local del operador tiene prioridad; si no, URL canónica del API.
    const stored = getStoredKioscoPublicOrigin();
    if (stored) return buildKioscoAnuncioUrl(stored);
    if (apiAnuncioUrl) return apiAnuncioUrl;
    return buildKioscoAnuncioUrl(resolveKioscoPublicOrigin(apiOrigin || publicOrigin));
  }, [apiAnuncioUrl, apiOrigin, publicOrigin]);

  const aplicarHost = () => {
    const raw = hostDraft.trim().replace(/\/$/, '');
    if (!raw) return;
    let origin: string;
    if (/^https?:\/\//i.test(raw)) {
      origin = raw;
    } else if (raw.includes('.') && !/^\d+\.\d+\.\d+\.\d+/.test(raw.split(':')[0])) {
      // Dominio público sin esquema → HTTPS (prod CEHTA/ICPL)
      origin = `https://${raw}`;
    } else {
      // IP LAN de desarrollo
      origin = raw.includes(':') ? `http://${raw}` : `http://${raw}:3000`;
    }
    // Normaliza a origen (sin path .apk u otros).
    const normalized = buildKioscoAnuncioUrl(origin).replace(/\/kiosco-recepcion$/, '');
    setStoredKioscoPublicOrigin(normalized);
    setPublicOrigin(normalized);
  };

  return (
    <Box
      sx={{
        // En teléfono el padding lo da AppLayout; en escritorio e impresión se conserva p: 2.
        p: { xs: 0, sm: 2 },
        '@media print': { p: 2 },
        maxWidth: 720,
        mx: 'auto',
        minWidth: 0,
      }}
    >
      <Typography variant="h5" fontWeight={800} gutterBottom>
        QR de anuncio (imprimir)
      </Typography>
      <Typography sx={{ mb: 2, color: 'text.secondary', overflowWrap: 'anywhere' }}>
        Pegá este cartel en recepción (CEHTA o ICPL). El paciente escanea y elige recepción
        (puesto 1) o sala de extracción. El QR <strong>siempre</strong> abre{' '}
        <code>/kiosco-recepcion</code> (anuncio web), nunca la descarga de la app. Ejemplo:{' '}
        <strong>https://emr.icpueblodeluis.com.ar:8080/kiosco-recepcion</strong>.
      </Typography>

      {!anuncioUrl && (
        <Alert severity="warning" sx={{ mb: 2, ...qrAlertWrapSx }}>
          No hay origen configurado. En producción usá{' '}
          <code>PUBLIC_API_BASE_URL=https://emr.icpueblodeluis.com.ar:8080</code> en el servidor.
          Como override temporal podés pegar el host acá:
          <Box sx={{ display: 'flex', gap: 1, mt: 1.5, flexWrap: 'wrap' }}>
            <TextField
              size="small"
              label="URL o host"
              value={hostDraft}
              onChange={(e) => setHostDraft(e.target.value)}
              placeholder="emr.icpueblodeluis.com.ar:8080"
              sx={qrHostFieldSx}
            />
            <Button variant="contained" onClick={aplicarHost} disabled={!hostDraft.trim()}>
              Usar
            </Button>
          </Box>
        </Alert>
      )}

      {anuncioUrl && (
        <Alert severity="info" sx={{ mb: 2, ...qrAlertWrapSx }}>
          Origen del QR: {anuncioUrl.replace(/\/kiosco-recepcion$/, '')}. Si necesitás forzar otro,
          pegá host/URL y aplicá:
          <Box sx={{ display: 'flex', gap: 1, mt: 1.5, flexWrap: 'wrap' }}>
            <TextField
              size="small"
              label="Override (opcional)"
              value={hostDraft}
              onChange={(e) => setHostDraft(e.target.value)}
              placeholder="emr.icpueblodeluis.com.ar:8080"
              sx={qrHostFieldSx}
            />
            <Button variant="outlined" onClick={aplicarHost} disabled={!hostDraft.trim()}>
              Guardar override
            </Button>
            <Button
              variant="text"
              onClick={() => {
                setStoredKioscoPublicOrigin('');
                setHostDraft('');
                setPublicOrigin(resolveKioscoPublicOrigin(apiOrigin));
              }}
            >
              Quitar override
            </Button>
          </Box>
        </Alert>
      )}

      <Paper
        elevation={0}
        data-testid="qr-anuncio-papel"
        sx={{
          // Teléfono: menos padding para que entre el QR (280 px, sin achicar). Impresión: p: 4.
          p: { xs: 2, sm: 4 },
          '@media print': { p: 4 },
          maxWidth: '100%',
          textAlign: 'center',
          border: '2px solid #0f172a',
          borderRadius: 2,
          bgcolor: '#fff',
          // Superficie de papel siempre blanca: tinta oscura fija en claro, oscuro e impresión.
          color: '#0f172a',
        }}
      >
        <Typography variant="h4" fontWeight={900} sx={{ mb: 1, letterSpacing: 1, color: '#0f172a' }}>
          RECEPCIÓN
        </Typography>
        <Typography sx={{ mb: 3, fontSize: '1.15rem', fontWeight: 600, color: '#0f172a' }}>
          Escanee el QR para anunciarse
        </Typography>
        {anuncioUrl ? (
          <>
            <QrCodeImage value={anuncioUrl} size={280} />
            <Typography sx={{ mt: 2, fontSize: '0.85rem', wordBreak: 'break-all', color: '#64748b' }}>
              {anuncioUrl}
            </Typography>
          </>
        ) : (
          <Typography sx={{ color: '#64748b' }}>Sin URL todavía</Typography>
        )}
      </Paper>

      <Box sx={{ mt: 2, display: 'flex', gap: 1 }}>
        <Button variant="outlined" onClick={() => window.print()} disabled={!anuncioUrl}>
          Imprimir
        </Button>
      </Box>
    </Box>
  );
};

export default QrAnuncioImprimible;
