import { downloadAndSharePdf } from './pdfDownload';

function messageForStatus(status: number): string {
  if (status === 401) return 'La sesión venció. Iniciá sesión nuevamente.';
  if (status === 403) {
    return 'El PDF solo está disponible cuando el informe está validado (FINALIZADO).';
  }
  if (status === 404) return 'Informe no encontrado.';
  return 'No se pudo descargar el PDF del informe.';
}

/** Descarga el PDF del informe (streaming a caché) y abre el diálogo de compartir/guardar. */
export async function downloadInformePdf(id: number): Promise<void> {
  // Content-Disposition: attachment; filename="informe-lims-solicitud-123.pdf"
  await downloadAndSharePdf({
    path: `/informes/${id}/pdf/`,
    messageForStatus,
    dialogTitle: 'Informe de laboratorio (PDF)',
  });
}
