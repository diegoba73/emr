/** Mensajes de usuario para fallos de registro push; el detalle técnico queda en logs. */

export function pushErrorMessage(error: unknown): string {
  const raw =
    error instanceof Error
      ? `${error.message}\n${error.stack || ''}`
      : typeof error === 'string'
        ? error
        : String(error ?? '');
  const text = raw.toLowerCase();

  if (
    text.includes('default firebaseapp is not initialized') ||
    text.includes('firebase messaging') ||
    text.includes('google-services') ||
    text.includes('firebaseapp')
  ) {
    return 'Los avisos push aún no están configurados en esta instalación. Podés seguir usando la app; los llamados con la app abierta siguen funcionando.';
  }
  if (text.includes('permission') || text.includes('permiso') || text.includes('not granted')) {
    return 'Para recibir llamados y recordatorios, habilitá las notificaciones en los ajustes del celular.';
  }
  if (text.includes('projectid') || text.includes('project id') || text.includes('eas')) {
    return 'Los avisos estarán disponibles cuando se complete la configuración de la app.';
  }
  if (text.includes('emulator') || text.includes('simulator') || text.includes('must be a physical')) {
    return 'Probá los avisos en un teléfono físico.';
  }
  if (text.includes('expo go')) {
    return 'Los avisos push no funcionan en Expo Go. Hace falta la app instalada (APK/AAB).';
  }
  if (error instanceof Error && error.message && !/firebase|exception|stack|at\s+\w+/i.test(error.message)) {
    return error.message;
  }
  return 'No se pudieron activar los avisos push en este momento. Podés seguir usando la app con normalidad.';
}

export function logPushDiagnostic(context: string, error: unknown): void {
  const detail =
    error instanceof Error
      ? `${error.name}: ${error.message}`
      : typeof error === 'string'
        ? error
        : JSON.stringify(error);
  // eslint-disable-next-line no-console
  console.warn(`[synesis-push] ${context}: ${detail}`);
}
