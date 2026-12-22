import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { router, useFocusEffect } from 'expo-router';
import { useSession } from '../lib/session';
import { CompensacionesPaciente } from '../components/Compensaciones';
import { api } from '../lib/api';
import { useLiveRefresh } from '../lib/useLiveRefresh';
import { Action, Body, Card, colors, ErrorText, Loading, Notice, Page, Pill, SectionLabel, Small, Title } from '../components/ui';
import { decisionReservaConsulta } from '../lib/turnoReserva';
import {
  claveContexto,
  desfaseServidor,
  fechaHoraArg,
  formatoRestante,
  importeArs,
  INTERVALO_SYNC_MS,
  mensajeSeguro,
  ReservaPacienteCbu,
  restanteMs,
  vistaReserva,
} from '../lib/reservaCbu';

type Lista = { fecha_servidor: string; reservas: ReservaPacienteCbu[] };

/**
 * TURNOS-M06: reservas con transferencia del paciente. Siempre accesible (aunque se
 * apaguen las ventas nuevas) para seguir las reservas en trámite y ver recibos.
 */
export default function MisPagos() {
  const { user, clinic } = useSession();
  const contexto = claveContexto(clinic?.code, user);
  const decision = decisionReservaConsulta(user);
  const [reservas, setReservas] = useState<ReservaPacienteCbu[] | null>(null);
  const [desfase, setDesfase] = useState(0);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState('');
  const [sinServicio, setSinServicio] = useState(false);
  const [ahora, setAhora] = useState(() => Date.now());
  const pedido = useRef(0);

  const [contextoPrevio, setContextoPrevio] = useState(contexto);
  if (contextoPrevio !== contexto) {
    setContextoPrevio(contexto);
    setReservas(null);
  }

  const refrescar = useCallback(
    async (opts?: { silencioso?: boolean }) => {
      if (!contexto) return;
      const n = ++pedido.current;
      if (!opts?.silencioso) {
        setCargando(true);
        setError('');
      }
      try {
        const data = await api<Lista>('/reservas-cbu/');
        if (n !== pedido.current) return;
        setDesfase(desfaseServidor(data.fecha_servidor, Date.now()));
        setAhora(Date.now());
        setReservas(data.reservas);
        setSinServicio(false);
      } catch (e) {
        if (n !== pedido.current) return;
        const m = mensajeSeguro(e, 'cargar');
        if (m.noEncontrada) {
          // Servidor anterior sin este servicio: no es un error, simplemente no hay pagos.
          setSinServicio(true);
          setReservas([]);
        } else if (!opts?.silencioso || m.sesion) {
          setError(m.mensaje);
        }
      } finally {
        if (n === pedido.current && !opts?.silencioso) setCargando(false);
      }
    },
    [contexto]
  );

  useFocusEffect(
    useCallback(() => {
      void refrescar();
      return () => {
        pedido.current++;
      };
    }, [refrescar])
  );

  const vistas = (reservas ?? []).map((r) => ({ r, v: vistaReserva(r, desfase, ahora) }));
  const enTramite = vistas.filter((x) => x.v.enTramite);
  const anteriores = vistas.filter((x) => !x.v.enTramite);
  const hayPendiente = vistas.some((x) => x.v.estado === 'PENDIENTE_COMPROBANTE');

  // Contador de retenciones con la hora del servidor (solo si hay alguna pendiente).
  useEffect(() => {
    if (!hayPendiente) return;
    const t = setInterval(() => setAhora(Date.now()), 1000);
    return () => clearInterval(t);
  }, [hayPendiente]);

  useLiveRefresh(() => refrescar({ silencioso: true }), {
    enabled: enTramite.length > 0,
    intervalMs: INTERVALO_SYNC_MS,
  });

  if (user?.rol !== 'paciente') {
    return (
      <Page>
        <Notice title="Solo para pacientes">Esta pantalla muestra los pagos de tus reservas.</Notice>
      </Page>
    );
  }

  const fila = ({ r, v }: (typeof vistas)[number]) => (
    <Pressable
      key={r.id}
      accessibilityRole="button"
      accessibilityLabel={`${v.titulo}, ${r.medico.nombre}`}
      onPress={() => router.push({ pathname: '/transferencia', params: { id: String(r.id) } })}
    >
      <Card tone={v.enTramite ? 'alive' : 'past'}>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
          <Text style={{ color: colors.ink, fontWeight: '800', fontSize: 16, flex: 1 }}>{r.medico.nombre}</Text>
          <Pill tone={v.tono} label={v.titulo} />
        </View>
        <Small>{`${r.medico.especialidad || 'Consulta'} · ${fechaHoraArg(r.fecha_hora_inicio)}`}</Small>
        <Small>{`Total: ${importeArs(r.importe)}`}</Small>
        {v.estado === 'PENDIENTE_COMPROBANTE' ? (
          <Small>{`Horario retenido · quedan ${formatoRestante(restanteMs(r.vence_en, desfase, ahora))}`}</Small>
        ) : null}
        {v.estado === 'CONFIRMADA' && r.turno_id ? (
          <Small>{`Recibo: pago verificado del turno N.º ${r.turno_id}`}</Small>
        ) : null}
      </Card>
    </Pressable>
  );

  return (
    <Page>
      <Title>Mis pagos</Title>
      <Small>
        Un horario retenido todavía no es un turno confirmado: se confirma cuando verificamos tu transferencia.
      </Small>
      <ErrorText text={error} />
      <CompensacionesPaciente contexto={contexto} />
      {cargando && reservas === null ? <Loading /> : null}

      {reservas !== null && !reservas.length && !error ? (
        <Card>
          <Body>{sinServicio ? 'No hay pagos online para mostrar.' : 'Todavía no tenés reservas con pago online.'}</Body>
        </Card>
      ) : null}

      {enTramite.length ? (
        <>
          <SectionLabel>En trámite</SectionLabel>
          {enTramite.map(fila)}
        </>
      ) : null}
      {anteriores.length ? (
        <>
          <SectionLabel>Anteriores</SectionLabel>
          {anteriores.map(fila)}
        </>
      ) : null}

      {decision.tipo === 'cbu' ? (
        <Action title="Reservar consulta online" icon="📅" onPress={() => router.push('/reserva-online')} />
      ) : null}
      <Action title="Actualizar" variant="ghost" disabled={cargando} onPress={() => void refrescar()} />
    </Page>
  );
}
