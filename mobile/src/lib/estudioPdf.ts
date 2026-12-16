import { downloadAndSharePdf } from './pdfDownload';

function messageForStatus(status: number): string {
  if (status === 401) return 'La sesión venció. Iniciá sesión nuevamente.';
  if (status === 403) {
    return 'El PDF del estudio solo está disponible cuando el informe está validado.';
  }
  if (status === 404) return 'Estudio o informe no encontrado.';
  return 'No se pudo descargar el PDF del estudio.';
}

/** Descarga el PDF de un informe de estudio complementario. */
export async function downloadEstudioInformePdf(
  estudioId: number,
  informeId: number
): Promise<void> {
  await downloadAndSharePdf({
    path: `/estudios/${estudioId}/informes/${informeId}/pdf/`,
    messageForStatus,
    dialogTitle: 'Informe de estudio (PDF)',
  });
}
