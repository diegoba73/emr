import React, { useEffect, useRef, useState } from 'react';
import { Stack, router } from 'expo-router';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { SessionProvider, useSession } from '../lib/session';
import { colors, Loading } from '../components/ui';
import {
  type AperturaNotificacion,
  attachNotificationListeners,
  isLlamadoNotification,
  tryEnablePushSilent,
} from '../lib/notifications';
import { crearRegistroAperturas, destinoNotificacion } from '../lib/avisoDestino';
import { solicitarLlamado, startLlamadoPolling } from '../lib/llamadoPoll';
import AnuncioSalaLlamado from '../components/AnuncioSalaLlamado';

/** Notificaciones ya abiertas (solo identificadores, en memoria): evita navegar dos veces. */
const aperturas = crearRegistroAperturas();

function Navigation() {
  const { user, clinic, loading } = useSession();
  const [pending, setPending] = useState<AperturaNotificacion | null>(null);
  const clearLastRef = useRef<(() => Promise<void>) | null>(null);

  useEffect(() => {
    let remove: () => void = () => {};
    let cancelled = false;
    void attachNotificationListeners({
      // M08d: un push de llamado solo pide el GET autorizado (sin sesión no hace nada);
      // el destino y la alerta salen del servidor, nunca del push.
      onResponse: (data, _body, clave) => {
        if (isLlamadoNotification(data)) {
          solicitarLlamado('push', data);
          return;
        }
        setPending({ clave, data });
      },
      onReceived: (data) => {
        if (isLlamadoNotification(data)) solicitarLlamado('push', data);
      },
    }).then((api) => {
      if (cancelled) {
        api.remove();
        return;
      }
      const initial = api.getPending();
      if (initial) setPending((actual) => actual ?? initial);
      clearLastRef.current = api.clearLastResponse;
      remove = api.remove;
    });
    return () => {
      cancelled = true;
      clearLastRef.current = null;
      remove();
    };
  }, []);

  // Arranque en frío o app abierta: se navega una sola vez, con la sesión lista, a una
  // ruta interna fija validada por institución, tipo, id, rol y capacidad.
  const procesadaRef = useRef<AperturaNotificacion | null>(null);
  useEffect(() => {
    if (!user || loading || !pending || procesadaRef.current === pending) return;
    const actual = pending;
    procesadaRef.current = actual;
    void (clearLastRef.current?.() ?? Promise.resolve())
      .catch(() => undefined)
      .then(() => setPending((p) => (p === actual ? null : p)));
    if (!aperturas.primeraVez(actual.clave)) return;
    const destino = destinoNotificacion(actual.data, {
      clinicCode: clinic?.code,
      rol: user.rol,
      puedeVerificar: user.puede_verificar_transferencias,
    });
    if (!destino) return;
    if (destino.tipo === 'mis_pagos') router.push('/mis-pagos');
    else if (destino.tipo === 'verificacion') router.push('/pagos-verificar');
    else router.push({ pathname: '/turno/[id]', params: { id: destino.turnoId } });
  }, [user, clinic, loading, pending]);

  // Paciente: push Expo si hay development build; siempre polling LAN (vibra al Llamar).
  // Cambio de usuario, rol o clínica: se reinicia (descarta llamados y respuestas viejas).
  const clinicCode = clinic?.code || '';
  useEffect(() => {
    if (!user || user.rol !== 'paciente') return;
    void tryEnablePushSilent();
    return startLlamadoPolling({ enabled: true, institucion: clinicCode, intervalMs: 4000 });
  }, [user?.id, user?.rol, clinicCode]);

  if (loading) return <Loading />;
  return (
    <>
    <AnuncioSalaLlamado />
    <Stack
      key={clinic?.code || 'unlinked'}
      screenOptions={{
        headerStyle: { backgroundColor: '#fff' },
        headerTintColor: colors.ink,
        headerTitleStyle: { fontWeight: '700' },
        contentStyle: { backgroundColor: colors.bg },
      }}
    >
      <Stack.Protected guard={!clinic}>
        <Stack.Screen name="institucion" options={{ headerShown: false }} />
      </Stack.Protected>
      <Stack.Protected guard={Boolean(clinic) && !user}>
        <Stack.Screen name="login" options={{ headerShown: false }} />
        <Stack.Screen name="register" options={{ title: 'Crear cuenta' }} />
      </Stack.Protected>
      <Stack.Protected guard={Boolean(user)}>
        <Stack.Screen name="index" options={{ title: 'SYNESIS movil' }} />
        <Stack.Screen name="turnos" options={{ title: 'Turnos' }} />
        <Stack.Screen name="reservar" options={{ title: 'Sacar turno' }} />
        <Stack.Screen name="pedidos" options={{ title: 'Mis pedidos' }} />
        <Stack.Screen name="turno/[id]" options={{ title: 'Detalle del turno' }} />
        <Stack.Screen name="informes/index" options={{ title: 'Informes' }} />
        <Stack.Screen name="informes/[id]" options={{ title: 'Informe' }} />
        <Stack.Screen name="consultas" options={{ title: 'Consultas anteriores' }} />
        <Stack.Screen name="estudios/index" options={{ title: 'Mis estudios' }} />
        <Stack.Screen name="estudios/[id]" options={{ title: 'Estudio' }} />
        <Stack.Screen name="lab/index" options={{ title: 'Laboratorio' }} />
        <Stack.Screen name="lab/nueva" options={{ title: 'Nuevo pedido' }} />
        <Stack.Screen name="ajustes" options={{ title: 'Mi cuenta' }} />
        <Stack.Screen name="configurar-consultas" options={{ title: 'Consultas online' }} />
      </Stack.Protected>
      {/* TURNOS-M06: pagos CBU. Cada pantalla revalida rol y capacidad; el servidor decide. */}
      <Stack.Protected guard={user?.rol === 'paciente'}>
        <Stack.Screen name="reserva-online" options={{ title: 'Reservar consulta online' }} />
        <Stack.Screen name="mis-pagos" options={{ title: 'Mis pagos' }} />
        <Stack.Screen name="finanzas" options={{ title: 'Caja y cierres' }} />
        <Stack.Screen name="transferencia" options={{ title: 'Pago de la reserva' }} />
      </Stack.Protected>
      <Stack.Protected guard={user?.puede_verificar_transferencias === true}>
        <Stack.Screen name="pagos-verificar" options={{ title: 'Transferencias' }} />
      </Stack.Protected>
    </Stack>
    </>
  );
}

export default function Root() {
  return (
    <SafeAreaProvider>
      <SessionProvider>
        <Navigation />
      </SessionProvider>
    </SafeAreaProvider>
  );
}
