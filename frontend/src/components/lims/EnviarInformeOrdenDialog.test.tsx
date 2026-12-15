import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import toast from 'react-hot-toast';
import { downloadInformeLimsPdf, postEnviarInformeOrden } from '../../services/limsApi';
import type { SolicitudExamenLims } from '../../types/lims';
import EnviarInformeOrdenDialog from './EnviarInformeOrdenDialog';

jest.mock('../../services/limsApi', () => ({
  downloadInformeLimsPdf: jest.fn(),
  postEnviarInformeOrden: jest.fn(),
}));
jest.mock('react-hot-toast', () => Object.assign(jest.fn(), {
  success: jest.fn(), error: jest.fn(),
}));

const parcial: SolicitudExamenLims = {
  id: 42, numero: 'DEMO', paciente: 2, medico_interno: null,
  paciente_telefono: '01155556666', origen_solicitud: 'AMBULATORIO_ICPL',
  fecha_solicitud: '2026-01-01', estado: 'INFORMADO_PARCIAL',
};
const chat = {
  rol: 'paciente', telefono: '01155556666', enlace: 'https://example.invalid/chat',
};
const descargar = downloadInformeLimsPdf as jest.Mock;
const enviar = postEnviarInformeOrden as jest.Mock;

function abrir(orden: SolicitudExamenLims) {
  const onSuccess = jest.fn();
  render(<EnviarInformeOrdenDialog open orden={orden} onSuccess={onSuccess} onClose={jest.fn()} />);
  return onSuccess;
}

beforeEach(() => {
  jest.resetAllMocks();
  descargar.mockResolvedValue(undefined);
  enviar.mockResolvedValue({
    ...parcial,
    envio: { email_enviado: false, whatsapp_enviado: false, whatsapp_enlaces: [chat] },
  });
});

it('prepara un adjunto parcial sin indicar que ya se envió por WhatsApp', async () => {
  abrir(parcial);
  expect(screen.getByText(/solo como PDF, sin enlace/)).toBeInTheDocument();
  userEvent.click(screen.getByRole('button', { name: 'Preparar PDF para WhatsApp' }));
  expect(await screen.findByText('adjuntá el PDF parcial')).toBeInTheDocument();
  expect(enviar).toHaveBeenCalledWith(42, expect.objectContaining({
    estado_esperado: 'INFORMADO_PARCIAL', whatsapp: true, email: false,
  }));
  expect(descargar).toHaveBeenCalledWith(42, 'INFORMADO_PARCIAL');
  expect(screen.getByRole('button', { name: /Abrir WhatsApp del paciente/ })).toBeEnabled();
  expect(toast.success).not.toHaveBeenCalled();
});

it('si falla el PDF parcial bloquea el chat y permite reintentar sin duplicar el correo', async () => {
  descargar.mockRejectedValueOnce(new Error('falló la descarga'));
  enviar.mockResolvedValue({
    ...parcial,
    envio: { email_enviado: true, whatsapp_enviado: false, whatsapp_enlaces: [chat] },
  });
  abrir({ ...parcial, paciente_email: 'demo@example.invalid' });
  userEvent.click(screen.getByRole('button', { name: 'Enviar parcial' }));
  const reintentar = await screen.findByRole('button', { name: 'Reintentar descarga del PDF' });
  expect(screen.queryByRole('button', { name: /Abrir WhatsApp del paciente/ })).toBeNull();
  userEvent.click(reintentar);
  expect(await screen.findByRole('button', { name: /Abrir WhatsApp del paciente/ })).toBeEnabled();
  expect(descargar).toHaveBeenCalledTimes(2);
  expect(enviar).toHaveBeenCalledTimes(1);
  expect(toast.success).toHaveBeenCalledTimes(1);
});

it('el definitivo informa que el enlace es permanente y respeta el envío automático', async () => {
  const finalizada = { ...parcial, estado: 'FINALIZADO' as const };
  enviar.mockResolvedValue({
    ...finalizada,
    envio: { whatsapp_enviado: true, whatsapp_pdf_adjunto: true, whatsapp_enlaces: [chat] },
  });
  const onSuccess = abrir(finalizada);
  expect(screen.getByText(/enlace del informe definitivo no vence/)).toBeInTheDocument();
  userEvent.click(screen.getByRole('button', { name: 'Enviar informe' }));
  await waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1));
  expect(enviar).toHaveBeenCalledWith(42, expect.objectContaining({ estado_esperado: 'FINALIZADO' }));
  expect(descargar).not.toHaveBeenCalled();
});

it('el chat manual del definitivo sigue disponible con el enlace si falla la descarga local', async () => {
  const finalizada = { ...parcial, estado: 'FINALIZADO' as const };
  descargar.mockRejectedValueOnce(new Error('falló la descarga'));
  enviar.mockResolvedValue({
    ...finalizada,
    envio: { whatsapp_enviado: false, whatsapp_enlaces: [chat], informe_enlace_descarga: 'https://example.invalid/' },
  });
  abrir(finalizada);
  userEvent.click(screen.getByRole('button', { name: 'Enviar informe' }));
  expect(await screen.findByRole('button', { name: /Abrir WhatsApp del paciente/ })).toBeEnabled();
  expect(descargar).toHaveBeenCalledWith(42, 'FINALIZADO');
  expect(screen.queryByText('adjuntá el PDF parcial')).not.toBeInTheDocument();
});
