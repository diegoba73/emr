import { isRunningInExpoGo } from 'expo';
import * as Device from 'expo-device';
import Constants from 'expo-constants';
import { Alert, Platform, Vibration } from 'react-native';
import { api, capturarVigenciaSesion } from './api';
import { registrarDispositivoPush, RegistroPushSesionCambiada } from './avisoRegistroPush';
import { logPushDiagnostic, pushErrorMessage } from './pushErrors';

type NotificationsModule = typeof import('expo-notifications');

const expoGo = isRunningInExpoGo();

let notificationsPromise: Promise<NotificationsModule | null> | null = null;

/** En Expo Go (Android SDK 53+) no se puede ni importar el módulo de push. */
function loadNotifications(): Promise<NotificationsModule | null> {
  if (expoGo) return Promise.resolve(null);
  if (!notificationsPromise) {
    notificationsPromise = import('expo-notifications')
      .then((Notifications) => {
        Notifications.setNotificationHandler({
          // M08d: con la app en primer plano, un llamado todavía no validado no muestra
          // banner, no suena ni queda en la lista; la única alerta sale tras el GET
          // autorizado de /llamado-activo/ (destino incluido).
          handleNotification: async (notification) => {
            const raw = notification.request.content.data;
            const llamado = isLlamadoNotification(
              raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : undefined
            );
            return {
              shouldPlaySound: !llamado,
              shouldSetBadge: false,
              shouldShowBanner: !llamado,
              shouldShowList: !llamado,
            };
          },
        });
        return Notifications;
      })
      .catch((error) => {
        logPushDiagnostic('loadNotifications', error);
        return null;
      });
  }
  return notificationsPromise;
}

void loadNotifications();

async function ensureTurnosChannel(Notifications: NotificationsModule) {
  if (Platform.OS !== 'android') return;
  await Notifications.setNotificationChannelAsync('turnos', {
    name: 'Turnos y llamados',
    importance: Notifications.AndroidImportance.MAX,
    vibrationPattern: [0, 400, 120, 400, 120, 400, 800],
    sound: 'default',
    enableVibrate: true,
  });
}

export function isLlamadoNotification(data: Record<string, unknown> | undefined): boolean {
  const tipo = data?.tipo;
  return tipo === 'llamado_medico' || tipo === 'llamado_recepcion';
}

let llamadoAlertActivo = false;
let vibracionInterval: ReturnType<typeof setInterval> | null = null;
let speechLoop = false;
/** Cada alerta (real o de prueba) tiene su ficha: un botón viejo no corta una alerta nueva. */
let alertaFicha = 0;

function cortarSonidoYVibracion() {
  speechLoop = false;
  try {
    Vibration.cancel();
  } catch {
    /* ignore */
  }
  if (vibracionInterval) {
    clearInterval(vibracionInterval);
    vibracionInterval = null;
  }
  void import('expo-speech')
    .then((Speech) => Speech.stop())
    .catch(() => undefined);
}

function startLlamadoVibracion() {
  const pattern = [0, 500, 180, 500, 180, 500, 180, 900];
  try {
    if (Platform.OS === 'android') {
      // true = repetir hasta Vibration.cancel()
      Vibration.vibrate(pattern, true);
    } else {
      Vibration.vibrate(pattern);
      vibracionInterval = setInterval(() => {
        try {
          Vibration.vibrate(pattern);
        } catch {
          /* ignore */
        }
      }, 2200);
    }
  } catch {
    /* ignore */
  }
}

function startLlamadoSonido(mensaje: string, ficha: number) {
  speechLoop = true;
  // El bucle de una alerta anterior se corta solo aunque `speechLoop` vuelva a true.
  const sigue = () => speechLoop && ficha === alertaFicha;
  const speak = () => {
    if (!sigue()) return;
    void import('expo-speech')
      .then((Speech) => {
        if (!sigue()) return;
        Speech.speak(mensaje, {
          language: 'es-AR',
          rate: 0.95,
          pitch: 1.05,
          onDone: () => {
            if (sigue()) setTimeout(speak, 400);
          },
          onStopped: () => undefined,
          onError: () => {
            if (sigue()) setTimeout(speak, 1200);
          },
        });
      })
      .catch(() => undefined);
  };
  speak();
}

function iniciarAlerta(mensaje: string): number {
  cortarSonidoYVibracion();
  alertaFicha++;
  const ficha = alertaFicha;
  startLlamadoVibracion();
  startLlamadoSonido(mensaje, ficha);
  return ficha;
}

function detenerSiVigente(ficha: number) {
  if (ficha !== alertaFicha) return;
  cortarSonidoYVibracion();
  alertaFicha++;
}

/** Texto del llamado; el destino es siempre el que entregó el GET autorizado. */
export function textoLlamado(destino: string): string {
  return destino
    ? `Te están llamando. Andá a ${destino}.`
    : 'Te están llamando. Acercate al consultorio.';
}

/**
 * Sonido y vibración de un llamado YA validado por GET /llamado-activo/ (lo decide el
 * coordinador). El aviso en pantalla lo dibuja la raíz de la app (sin diálogo nativo,
 * para poder quitarlo si el llamado se invalida). Corta cualquier alerta anterior.
 */
export function iniciarAlertaLlamado(destino: string) {
  iniciarAlerta(textoLlamado(destino));
  llamadoAlertActivo = true;
}

/** Corta sonido y vibración del llamado en pantalla (Ya voy, llamado terminado o cambio de sesión). */
export function detenerAlertaLlamado() {
  llamadoAlertActivo = false;
  cortarSonidoYVibracion();
  alertaFicha++;
}

/**
 * Prueba de vibración de Ajustes: solo local. No consulta ni confirma llamados y no toca
 * una alerta real; si hay un llamado en pantalla, no se prueba (devuelve false).
 */
export function probarAlertaLocal(): boolean {
  if (llamadoAlertActivo) return false;
  const ficha = iniciarAlerta('Prueba de llamado. Así te vamos a avisar.');
  setTimeout(() => detenerSiVigente(ficha), 8000);
  Alert.alert('Prueba de llamado', 'Así vibra y suena el celular cuando te llaman.', [
    { text: 'Listo', onPress: () => detenerSiVigente(ficha) },
  ]);
  return true;
}

export function pushUnavailableInExpoGo(): boolean {
  return expoGo;
}

/** Registra el celular; `servicioActivo` false = registrado pero el servidor todavía no envía avisos. */
export async function enableReminders(): Promise<{ servicioActivo: boolean }> {
  // Se captura antes de cualquier espera: permisos y token pueden cruzar un cambio de sesión.
  const vigente = capturarVigenciaSesion();
  try {
    if (expoGo) {
      throw new Error(
        'Los avisos push no funcionan en Expo Go. Hace falta la app instalada (APK/AAB).'
      );
    }
    if (!Device.isDevice) throw new Error('Probá los avisos en un teléfono físico.');
    const Notifications = await loadNotifications();
    if (!Notifications) {
      throw new Error('Los avisos no están disponibles en este entorno.');
    }
    const projectId =
      Constants.expoConfig?.extra?.eas?.projectId || Constants.easConfig?.projectId;
    if (!projectId) {
      throw new Error('Los avisos estarán disponibles cuando se complete la configuración de la app.');
    }
    return await registrarDispositivoPush({
      vigente,
      obtenerToken: async () => {
        await ensureTurnosChannel(Notifications);
        let permissions = await Notifications.getPermissionsAsync();
        if (permissions.status !== 'granted') {
          permissions = await Notifications.requestPermissionsAsync();
        }
        if (permissions.status !== 'granted') {
          throw new Error(
            'Para recibir llamados y recordatorios, habilitá las notificaciones en los ajustes del celular.'
          );
        }
        try {
          return (await Notifications.getExpoPushTokenAsync({ projectId })).data;
        } catch (tokenError) {
          logPushDiagnostic('getExpoPushTokenAsync', tokenError);
          throw new Error(pushErrorMessage(tokenError));
        }
      },
      enviar: (pushToken) =>
        api<{ servicio_activo: boolean }>('/push/', 'POST', {
          token: pushToken,
          plataforma: Platform.OS,
        }),
    });
  } catch (error) {
    if (error instanceof RegistroPushSesionCambiada) {
      logPushDiagnostic('enableReminders', 'sesion cambiada');
      throw error;
    }
    logPushDiagnostic('enableReminders', error);
    if (error instanceof Error) {
      throw new Error(pushErrorMessage(error));
    }
    throw new Error(pushErrorMessage(error));
  }
}

/** Intento best-effort al iniciar sesión como paciente (no bloquea el login ni muestra errores técnicos). */
export async function tryEnablePushSilent(): Promise<boolean> {
  try {
    await enableReminders();
    return true;
  } catch (error) {
    logPushDiagnostic('tryEnablePushSilent', error);
    return false;
  }
}

export type NotificationSubscription = { remove: () => void };

/** Notificación tocada: identificador (para no abrirla dos veces) y `data` sin interpretar. */
export type AperturaNotificacion = { clave: string; data: Record<string, unknown> };

/** Hay un llamado en pantalla: los avisos de asistencia esperan para no superponerse. */
export function hayAlertaLlamadoActiva(): boolean {
  return llamadoAlertActivo;
}

/**
 * Listeners de notificación; no-op en Expo Go. El destino lo decide la navegación con
 * `destinoNotificacion` (rutas fijas validadas); acá solo se entrega `data`.
 */
export async function attachNotificationListeners(handlers: {
  onResponse: (data: Record<string, unknown>, body: string | undefined, clave: string) => void;
  onReceived: (data: Record<string, unknown>, body?: string) => void;
}): Promise<{
  getPending: () => AperturaNotificacion | null;
  clearLastResponse: () => Promise<void>;
  remove: () => void;
}> {
  const empty = {
    getPending: () => null as AperturaNotificacion | null,
    clearLastResponse: async () => undefined,
    remove: () => undefined,
  };
  const Notifications = await loadNotifications();
  if (!Notifications) return empty;

  const leer = (response: import('expo-notifications').NotificationResponse) => {
    const raw = response.notification.request.content.data;
    const data = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
    const body = response.notification.request.content.body || undefined;
    return { data, body, clave: response.notification.request.identifier || '' };
  };
  const readResponse = (response: import('expo-notifications').NotificationResponse) => {
    const { data, body, clave } = leer(response);
    handlers.onResponse(data, body, clave);
  };

  // Arranque en frío: se guarda la notificación hasta que la sesión esté lista. Un
  // llamado no ejecuta nada: tras el login el sondeo consulta el GET autorizado.
  const initial = Notifications.getLastNotificationResponse();
  let pending: AperturaNotificacion | null = null;
  if (initial) {
    const { data, clave } = leer(initial);
    if (!isLlamadoNotification(data)) pending = { clave, data };
  }

  const responseListener = Notifications.addNotificationResponseReceivedListener(readResponse);
  const receivedListener = Notifications.addNotificationReceivedListener((notification) => {
    const data = notification.request.content.data as Record<string, unknown>;
    handlers.onReceived(data, notification.request.content.body || undefined);
  });

  return {
    getPending: () => pending,
    clearLastResponse: () => Notifications.clearLastNotificationResponseAsync(),
    remove: () => {
      responseListener.remove();
      receivedListener.remove();
    },
  };
}
