/**
 * Registro del dispositivo para avisos push atado a la sesión que lo pidió.
 *
 * Pedir permisos y esperar el token Expo puede tardar; si mientras tanto se cierra
 * la sesión, cambia la cuenta o la institución (aunque después se vuelva a la
 * anterior), el registro se descarta: nunca se asocia el teléfono a una sesión que
 * no dio su consentimiento. No guarda ni imprime credenciales.
 */

export const MSG_REGISTRO_SESION_CAMBIADA =
  'La sesión cambió mientras se activaban los avisos. Volvé a activarlos desde Ajustes.';

export class RegistroPushSesionCambiada extends Error {
  constructor() {
    super(MSG_REGISTRO_SESION_CAMBIADA);
    this.name = 'RegistroPushSesionCambiada';
  }
}

export type DependenciasRegistroPush = {
  /** Vigencia capturada al iniciar el registro (antes de permisos y token). */
  vigente: () => boolean;
  /** Permisos + token Expo del dispositivo. */
  obtenerToken: () => Promise<string>;
  /** POST /push/ con la sesión vigente. */
  enviar: (pushToken: string) => Promise<{ servicio_activo?: boolean }>;
};

export async function registrarDispositivoPush(
  deps: DependenciasRegistroPush,
): Promise<{ servicioActivo: boolean }> {
  if (!deps.vigente()) throw new RegistroPushSesionCambiada();
  const pushToken = await deps.obtenerToken();
  // Antes del POST: la espera de permisos/token pudo cruzar un logout o cambio de clínica.
  if (!deps.vigente()) throw new RegistroPushSesionCambiada();
  const result = await deps.enviar(pushToken);
  // Después del POST: no informar éxito a una sesión distinta de la que lo pidió.
  if (!deps.vigente()) throw new RegistroPushSesionCambiada();
  return { servicioActivo: Boolean(result?.servicio_activo) };
}
