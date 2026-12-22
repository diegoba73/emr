import { Alert } from 'react-native';
import React, { useCallback, useState } from 'react';
import { useFocusEffect } from 'expo-router';
import { useSession } from '../lib/session';
import { api } from '../lib/api';
import type { Perfil } from '../lib/types';
import { enableReminders, probarAlertaLocal, pushUnavailableInExpoGo } from '../lib/notifications';
import { Action, Body, Card, ErrorText, InfoRow, Notice, Page, Small, Subtitle, Title } from '../components/ui';

export default function Settings() {
  const { user, logout, changeClinic } = useSession();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const run = async (fn: () => Promise<void | string>, text: string) => {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const custom = await fn();
      setMessage(custom || text);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo completar la operación.');
    } finally {
      setBusy(false);
    }
  };
  const expoGoPush = pushUnavailableInExpoGo();
  const [perfil, setPerfil] = useState<Perfil | null>(null);

  useFocusEffect(
    useCallback(() => {
      if (user?.rol !== 'paciente') return;
      void api<Perfil>('/me/').then(setPerfil).catch(() => undefined);
    }, [user?.rol])
  );
  const cobertura = perfil?.cobertura;
  const esParticular = !cobertura?.obra_social_codigo || cobertura.obra_social_codigo === 'PARTICULAR';

  return (
    <Page>
      <Title>Mi cuenta</Title>
      <Body>{user?.nombre}</Body>
      <ErrorText text={error} />
      {message ? <Notice tone="success">{message}</Notice> : null}
      {user?.rol === 'paciente' && perfil && (
        <Card>
          <Subtitle>Mi cobertura</Subtitle>
          {cobertura ? (
            esParticular ? (
              <InfoRow label="Obra social" value="Particular (sin obra social)" />
            ) : (
              <>
                <InfoRow label="Obra social" value={cobertura.obra_social_nombre} />
                <InfoRow label="Plan" value={cobertura.plan} />
                <InfoRow label="N.º de afiliado" value={cobertura.numero_afiliado} />
              </>
            )
          ) : null}
          {perfil.cobertura_completa === false && perfil.cobertura_mensaje && !esParticular ? (
            <Notice tone="warn">{perfil.cobertura_mensaje}</Notice>
          ) : null}
          <Small>
            Para cambiar tu obra social, plan o número de afiliado, acercate a secretaría con tu credencial.
            Igual podés sacar turnos como particular.
          </Small>
        </Card>
      )}
      {user?.rol === 'paciente' && (
        <Card>
          <Subtitle>Avisos y llamados</Subtitle>
          <Body>
            Con la app abierta, cuando te llamen el celular vibra y te muestra a qué consultorio ir.
          </Body>
          {expoGoPush ? (
            <Small>
              Versión de prueba: los avisos con la app cerrada no están disponibles en esta instalación.
            </Small>
          ) : (
            <Body>
              Activá las notificaciones para recibir el recordatorio del día anterior y el llamado
              aunque tengas la app cerrada.
            </Body>
          )}
          <Action
            title={
              expoGoPush
                ? 'Probar alerta (vibración)'
                : 'Activar notificaciones'
            }
            disabled={busy}
            onPress={() =>
              run(
                async () => {
                  if (expoGoPush) {
                    // Prueba solo local: no consulta ni confirma llamados reales ni toca sus avisos.
                    if (!probarAlertaLocal()) {
                      return 'Ahora hay un llamado en pantalla. Probá la alerta más tarde.';
                    }
                    return;
                  }
                  const { servicioActivo } = await enableReminders();
                  if (!servicioActivo) {
                    return 'Tu celular quedó registrado. Los avisos con la app cerrada se activan en cuanto la clínica habilite el servicio; no tenés que hacer nada más.';
                  }
                },
                expoGoPush
                  ? 'Si sentiste la vibración, los llamados del médico van a avisarte igual.'
                  : 'Notificaciones activadas en este celular.'
              )
            }
          />
          {!expoGoPush && (
            <Action
              title="Desactivar notificaciones"
              variant="ghost"
              disabled={busy}
              onPress={() =>
                run(async () => {
                  await api('/push/', 'DELETE');
                }, 'Notificaciones desactivadas.')
              }
            />
          )}
        </Card>
      )}
      {/* TURNOS-M07c: verificadores (médico/secretaría con la capacidad del servidor). Solo
          registra este celular para avisos con consentimiento; no da otras funciones ni
          activa el seguimiento de llamados de paciente. */}
      {user?.rol !== 'paciente' && user?.puede_verificar_transferencias === true && !expoGoPush && (
        <Card>
          <Subtitle>Avisos de transferencias</Subtitle>
          <Body>
            Recibí un aviso en este celular cuando un paciente cargue un comprobante o haya uno
            esperando revisión. El aviso no muestra datos del paciente, montos ni cuentas.
          </Body>
          <Action
            title="Activar avisos de transferencias"
            disabled={busy}
            onPress={() =>
              Alert.alert(
                'Activar avisos',
                '¿Querés recibir en este celular los avisos de comprobantes para verificar? Podés desactivarlos cuando quieras.',
                [
                  { text: 'Ahora no', style: 'cancel' },
                  {
                    text: 'Sí, activar',
                    onPress: () =>
                      void run(async () => {
                        const { servicioActivo } = await enableReminders();
                        if (!servicioActivo) {
                          return 'Tu celular quedó registrado. Los avisos se activan en cuanto la clínica habilite el servicio.';
                        }
                      }, 'Avisos de transferencias activados en este celular.'),
                  },
                ]
              )
            }
          />
          <Action
            title="Desactivar avisos"
            variant="ghost"
            disabled={busy}
            onPress={() =>
              run(async () => {
                await api('/push/', 'DELETE');
              }, 'Avisos desactivados en este celular.')
            }
          />
        </Card>
      )}
      <Action
        title="Cambiar clínica"
        secondary
        disabled={busy}
        onPress={() =>
          Alert.alert(
            'Cambiar clínica',
            'Se cerrará tu sesión. Deberás ingresar con el usuario de la otra institución.',
            [
              { text: 'Volver', style: 'cancel' },
              { text: 'Continuar', onPress: () => run(changeClinic, '') },
            ]
          )
        }
      />
      <Action title="Cerrar sesión" secondary disabled={busy} onPress={() => run(logout, '')} />
    </Page>
  );
}
