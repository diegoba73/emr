import React from 'react';
import { Alert, Button, Typography } from '@mui/material';

export type WhatsAppChatEnlace = {
  rol: string;
  telefono: string;
  enlace: string;
};

function etiquetaRol(rol: string): string {
  return rol === 'medico' ? 'médico solicitante' : 'paciente';
}

export interface WhatsAppAbrirChatsStepProps {
  enlaces: WhatsAppChatEnlace[];
  pdfDescargado: boolean;
  adjuntarParcial?: boolean;
}

/**
 * Paso posterior al envío: WhatsApp no sale solo (sin API de pago).
 * El clic del operador es gesto de usuario, así el navegador no bloquea el chat.
 */
const WhatsAppAbrirChatsStep: React.FC<WhatsAppAbrirChatsStepProps> = ({
  enlaces,
  pdfDescargado,
  adjuntarParcial = false,
}) => {
  return (
    <>
      <Alert severity="info" sx={{ mb: 2 }}>
        {adjuntarParcial ? (
          <>
            Abrí cada chat, verificá el destinatario y <strong>adjuntá el PDF parcial</strong>{' '}
            que acabás de descargar antes de pulsar Enviar. El mensaje no incluye un enlace.
          </>
        ) : (
          <>
            WhatsApp no se envía solo. Abrí el chat y pulsá <strong>Enviar</strong>.
            {pdfDescargado && ' Si el mensaje no incluye un enlace, adjuntá el PDF descargado.'}
          </>
        )}
      </Alert>
      {enlaces.map((item) => (
        <Button
          key={`${item.rol}-${item.telefono}`}
          variant="contained"
          color="success"
          fullWidth
          sx={{ mb: 1 }}
          onClick={() => window.open(item.enlace, '_blank', 'noopener,noreferrer')}
        >
          Abrir WhatsApp del {etiquetaRol(item.rol)} ({item.telefono})
        </Button>
      ))}
      <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 1 }}>
        Si WhatsApp Web no está iniciado, iniciá sesión y volvé a pulsar el botón.
      </Typography>
    </>
  );
};

export default WhatsAppAbrirChatsStep;
