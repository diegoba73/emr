/** Mensajes seguros ante errores HTTP sin exponer PHI ni detalles del servidor. */

function responseStatus(error: unknown): number | undefined {
  const status = (error as { response?: { status?: number } })?.response?.status;
  return typeof status === 'number' ? status : undefined;
}

/** Distingue CSRF de permisos sin mostrar detalles internos de la respuesta. */
function forbiddenMessage(error: unknown): string {
  const data = (error as { response?: { data?: { detail?: unknown } } })?.response?.data;
  if (typeof data?.detail === 'string' && /^CSRF Failed:/i.test(data.detail)) {
    return 'No se pudo validar la seguridad de la sesión (CSRF). Volvé a iniciar sesión; si persiste, se debe revisar la configuración del servidor.';
  }
  return 'No tiene permisos para realizar esta acción.';
}

/** Extrae mensajes de validación DRF (`{ campo: ["msg"] }` o `{ non_field_errors: [...] }`). */
function flattenDrfFieldErrors(data: Record<string, unknown>): string | null {
  const parts: string[] = [];
  for (const [key, raw] of Object.entries(data)) {
    if (key === 'detail' || key === 'error') continue;
    const msgs = Array.isArray(raw)
      ? raw.filter((m): m is string => typeof m === 'string' && m.trim().length > 0)
      : typeof raw === 'string' && raw.trim()
        ? [raw]
        : [];
    for (const m of msgs) {
      parts.push(key === 'non_field_errors' ? m : `${key}: ${m}`);
    }
  }
  return parts.length ? parts.join(' · ') : null;
}

export function getSafeApiErrorMessage(
  error: unknown,
  fallback = 'No se pudo completar la operación.'
): string {
  const code = (error as { code?: string })?.code;
  if (code === 'ECONNABORTED') {
    return 'El servidor tardó demasiado en responder. Si estaba enviando un correo, verificá la configuración SMTP o usá solo WhatsApp.';
  }

  const status = responseStatus(error);
  if (status === 403) {
    return forbiddenMessage(error);
  }
  if (status === 404) {
    return 'El recurso solicitado no está disponible.';
  }
  if (status === 401) {
    return 'Debe iniciar sesión para continuar.';
  }
  if (status === 400 || status === 409 || status === 500) {
    const data = (error as { response?: { data?: unknown } })?.response?.data;
    if (data && typeof data === 'object') {
      const o = data as Record<string, unknown>;
      if (typeof o.detail === 'string' && o.detail.trim()) {
        return o.detail;
      }
      if (typeof o.error === 'string' && o.error.trim()) {
        return o.error;
      }
      const fieldMsgs = flattenDrfFieldErrors(o);
      if (fieldMsgs) {
        return fieldMsgs;
      }
    }
  }
  const message = (error as { message?: string })?.message;
  if (
    message &&
    message !== 'Request failed with status code 400' &&
    message !== 'Request failed with status code 500' &&
    message !== 'Network Error'
  ) {
    return message;
  }
  return fallback;
}

export function isForbiddenError(error: unknown): boolean {
  return responseStatus(error) === 403;
}

export function isNotFoundError(error: unknown): boolean {
  return responseStatus(error) === 404;
}

/** DELETE bloqueado por FK PROTECT (backend ProtectedDestroyMixin → 409). */
export function isProtectedDeleteError(error: unknown): boolean {
  const status = responseStatus(error);
  if (status !== 409 && status !== 400) return false;
  const data = (error as { response?: { data?: unknown } })?.response?.data;
  if (!data || typeof data !== 'object') return false;
  const o = data as Record<string, unknown>;
  return o.code === 'PROTECTED' || o.can_deactivate === true;
}

/** Mensajes genéricos por acción clínica (sin parsear response.data). */
export const CLINICAL_ACTION_ERRORS = {
  turnoConfirmar: 'No se pudo confirmar el turno. Intentá nuevamente.',
  turnoCancelar:
    'No se pudo cancelar el turno. Intentá nuevamente o consultá con administración.',
  turnoRealizado: 'No se pudo marcar el turno como realizado. Intentá nuevamente.',
  turnoNoAsistio:
    'No se pudo registrar la no asistencia. Con una garantía cobrada, se registra después del horario y solo si el paciente no llegó.',
  turnoGuardar:
    'No se pudo guardar el turno. Revisá los datos ingresados o intentá nuevamente.',
  turnoReprogramar: 'No se pudo reprogramar el turno. Verificá la información ingresada.',
  turnoIniciarAtencion:
    'No se pudo iniciar la atención. Verificá el estado del turno o intentá nuevamente.',
  turnoSincronizarAtencion:
    'No se pudo sincronizar el turno con la atención. Intentá nuevamente.',
  internacionIngresar:
    'No se pudo ingresar al paciente. Verificá los datos ingresados o intentá nuevamente.',
  internacionActualizar:
    'No se pudo guardar el cambio. Revisá los datos ingresados o intentá nuevamente.',
  internacionAlta:
    'No se pudo dar de alta. Intentá nuevamente o consultá con administración.',
  internacionCargar: 'No se pudieron cargar los datos de internación. Intentá nuevamente.',
  camaCrear: 'No se pudo crear la cama. Revisá los datos ingresados o intentá nuevamente.',
  sectorCrear: 'No se pudo crear el sector. Revisá los datos ingresados o intentá nuevamente.',
  camaActualizar: 'No se pudo actualizar la cama. Revisá los datos ingresados o intentá nuevamente.',
  limsDescartarAislado: 'No se pudo descartar el aislado. Intentá nuevamente.',
  limsAnularInforme: 'No se pudo anular el informe. Intentá nuevamente.',
  limsEliminarRegistroMicro: 'No se pudo eliminar el registro. Intentá nuevamente.',
  limsCancelarAntibiograma: 'No se pudo cancelar el antibiograma. Intentá nuevamente.',
  limsCancelarEstudioMicro: 'No se pudo cancelar el estudio. Intentá nuevamente.',
  limsCancelarOrden: 'No se pudo cancelar la orden. Intentá nuevamente.',

  limsCargarEstudio: 'No se pudo cargar el estudio. Intentá nuevamente.',
  limsGuardarSiembra: 'No se pudo registrar la siembra. Intentá nuevamente.',
  limsGuardarLectura: 'No se pudo registrar la lectura. Intentá nuevamente.',
  limsGuardarAislado: 'No se pudo guardar el aislado. Intentá nuevamente.',
  limsActualizarIdentificacion: 'No se pudo actualizar la identificación. Intentá nuevamente.',
  limsGuardarAntibiograma: 'No se pudo guardar el antibiograma. Intentá nuevamente.',
  limsGuardarResultadoAntibiograma: 'No se pudo guardar el resultado del antibiograma. Intentá nuevamente.',
  limsCompletarAntibiograma: 'No se pudo completar el antibiograma. Intentá nuevamente.',
  limsGuardarInforme: 'No se pudo guardar el informe. Intentá nuevamente.',
  limsEmitirInforme: 'No se pudo emitir el informe. Intentá nuevamente.',
  limsValidarInforme: 'No se pudo validar el informe. Intentá nuevamente.',
  limsActualizarEstudioMicro: 'No se pudo actualizar el estudio. Intentá nuevamente.',
  limsCargarMuestras: 'No se pudieron cargar las muestras. Intentá nuevamente.',
  limsCrearMuestra: 'No se pudo crear la muestra. Intentá nuevamente.',
  limsActualizarMuestra: 'No se pudo actualizar la muestra. Intentá nuevamente.',
  limsCargarOrden: 'No se pudo cargar la orden. Intentá nuevamente.',
  limsActualizarOrden: 'No se pudo actualizar la orden. Intentá nuevamente.',
  limsEnviarInforme:
    'No se pudo enviar el informe. Verificá SMTP o intentá solo WhatsApp / descarga manual del PDF.',
  limsDescargarInforme: 'No se pudo descargar el informe PDF. Intentá nuevamente.',
  limsCargarOrdenes: 'No se pudieron cargar las órdenes. Intentá nuevamente.',
  limsCrearPedido:
    'No se pudo crear el pedido de laboratorio. Revisá materiales, fecha y origen e intentá nuevamente.',
  limsCargarCatalogo: 'No se pudo cargar el catálogo. Intentá nuevamente.',
  limsGuardarCatalogo: 'No se pudo guardar en el catálogo. Intentá nuevamente.',
  limsCargarEstudiosMicro: 'No se pudieron cargar los estudios. Intentá nuevamente.',
  limsCargarDatosMicro: 'No se pudieron cargar los datos. Intentá nuevamente.',
  limsCrearEstudioMicro: 'No se pudo crear el estudio. Intentá nuevamente.',
  limsGuardarResultado: 'No se pudo guardar el resultado. Intentá nuevamente.',
  limsCargarExamenes: 'No se pudieron cargar los exámenes. Intentá nuevamente.',
  limsQuitarExamenes: 'No se pudieron quitar los exámenes. Intentá nuevamente.',
  limsRegistrarCorridaQc:
    'No se pudo registrar la corrida QC. Revisá lote, valor y equipo e intentá nuevamente.',
  limsQcCatalogo: 'No se pudo guardar en el catálogo QC. Revisá los datos e intentá nuevamente.',
  genericClinicalAction: 'No se pudo completar la operación. Intentá nuevamente.',
} as const;

/** Extrae un mensaje de validación 400 sin volcar 500 ni PHI de servidor. */
function validationMessageFrom400(error: unknown): string | null {
  const data = (error as { response?: { data?: unknown } })?.response?.data;
  if (!data || typeof data !== 'object') {
    return null;
  }
  const o = data as Record<string, unknown>;
  if (typeof o.detail === 'string' && o.detail.trim()) {
    return o.detail.trim();
  }
  if (Array.isArray(o.detail)) {
    const msgs = o.detail.filter((m): m is string => typeof m === 'string' && m.trim().length > 0);
    if (msgs.length) {
      return msgs.join(' · ');
    }
  }
  if (typeof o.error === 'string' && o.error.trim()) {
    return o.error.trim();
  }
  return flattenDrfFieldErrors(o);
}

/** Mensaje seguro para UI clínica: 400 de validación + status conocido; 500 usa fallback. */
export function getSafeClinicalActionMessage(error: unknown, fallback: string): string {
  const status = responseStatus(error);
  if (status === 403) {
    return forbiddenMessage(error);
  }
  if (status === 404) {
    return 'El recurso solicitado no está disponible.';
  }
  if (status === 401) {
    return 'Debe iniciar sesión para continuar.';
  }
  if (status === 400 || status === 409) {
    const validation = validationMessageFrom400(error);
    if (validation) {
      return validation;
    }
  }
  // fetchWithCSRF / apiService suelen lanzar Error(msg) sin response.status.
  const message = (error as { message?: string })?.message;
  if (
    message &&
    message !== fallback &&
    !/^Request failed with status code \d+$/i.test(message) &&
    message !== 'Network Error' &&
    !/^HTTP \d+/i.test(message)
  ) {
    return message;
  }
  return fallback;
}
