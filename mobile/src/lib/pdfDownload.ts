import { Directory, File, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';
import { ApiError } from './client';
import { getApiBase, getToken } from './api';

/** Subcarpeta de caché para PDFs descargados (se pisan al volver a bajar el mismo). */
const PDF_CACHE_DIR = 'pdf';

function isShareCanceled(error: unknown): boolean {
  const msg = error instanceof Error ? error.message : String(error ?? '');
  return /cancel|dismiss|abort|user did not share|sharing.*fail/i.test(msg);
}

/** El módulo nativo informa el HTTP status en el mensaje ("response has status: 403" / "HTTP 403"). */
function statusFromDownloadError(error: unknown): number | null {
  const msg = error instanceof Error ? error.message : String(error ?? '');
  const match = /(?:status:?|HTTP)\s*(\d{3})/i.exec(msg);
  return match ? Number(match[1]) : null;
}

function isNetworkError(error: unknown): boolean {
  const msg = error instanceof Error ? error.message : String(error ?? '');
  return /unable to resolve host|failed to connect|timeout|timed out|network|connection|ssl|socket/i.test(
    msg
  );
}

export type PdfDownloadSpec = {
  /** Ruta relativa a la base de la API, p. ej. `/informes/12/pdf/`. */
  path: string;
  /** Mensaje según status HTTP (401/403/404/otros). */
  messageForStatus: (status: number) => string;
  /** Título del diálogo de compartir. */
  dialogTitle: string;
};

/**
 * Descarga un PDF autenticado directo a la caché (streaming nativo, sin pasar el
 * archivo por el heap de JS) y abre el diálogo de compartir/guardar.
 *
 * Antes se usaba `fetch().arrayBuffer()` + `File.write(bytes)`: el PDF entero
 * quedaba en memoria de Hermes y se copiaba otra vez al cruzar a nativo, con
 * picos de varias veces el tamaño del archivo.
 */
export async function downloadAndSharePdf(spec: PdfDownloadSpec): Promise<void> {
  const base = getApiBase().replace(/\/$/, '');
  if (!base.startsWith('https://') && !base.startsWith('http://')) {
    throw new ApiError('La conexión segura de la app todavía no está configurada.', 0);
  }
  const token = getToken();

  let file: File;
  try {
    const dir = new Directory(Paths.cache, PDF_CACHE_DIR);
    dir.create({ idempotent: true, intermediates: true });
    // Con un directorio como destino, el nombre sale de Content-Disposition
    // (lo sanea Android con URLUtil.guessFileName). idempotent: pisa el anterior.
    file = await File.downloadFileAsync(`${base}${spec.path}`, dir, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      idempotent: true,
    });
  } catch (error) {
    const status = statusFromDownloadError(error);
    if (status) {
      throw new ApiError(spec.messageForStatus(status), status);
    }
    if (isNetworkError(error)) {
      throw new ApiError('No se pudo conectar. Verificá tu conexión e intentá nuevamente.', 0);
    }
    const detail = error instanceof Error ? error.message : 'error de almacenamiento';
    throw new Error(`No se pudo guardar el PDF en el dispositivo (${detail}).`);
  }

  if (!file.exists || !file.size) {
    throw new Error('El servidor devolvió un PDF vacío.');
  }

  if (!(await Sharing.isAvailableAsync())) {
    throw new Error(
      'Este dispositivo no permite compartir el PDF. El archivo quedó en la caché de la app.'
    );
  }
  try {
    await Sharing.shareAsync(file.uri, {
      mimeType: 'application/pdf',
      dialogTitle: spec.dialogTitle,
      UTI: 'com.adobe.pdf',
    });
  } catch (error) {
    if (!isShareCanceled(error)) {
      throw new Error(
        error instanceof Error
          ? `No se pudo abrir el menú para guardar el PDF: ${error.message}`
          : 'No se pudo abrir el menú para guardar el PDF.'
      );
    }
  }
}
