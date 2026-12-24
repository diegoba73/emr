import React, { useCallback, useMemo, useRef, useState } from 'react';
import { Alert, Pressable, Text, View } from 'react-native';
import { router, useFocusEffect } from 'expo-router';
import { useSession } from '../lib/session';
import { allPages, api, capturarVigenciaSesion } from '../lib/api';
import { AnuncioRecepcion, RecepcionHoy, Turno } from '../lib/types';
import {
  crearResultadoLlegada,
  desfaseRecepcion,
  fechaAR,
  fechaARDeIso,
  instantesLlegada,
  pagoDeTurno,
  puedeAnunciarse,
  type ResultadoLlegada,
  resultadoLlegadaVisible,
  textoLlegada,
  textoRespuestaAnuncio,
} from '../lib/estoyEnSala';
import Calendar from '../components/Calendar';
import { Action, Body, Card, colors, ErrorText, Loading, Notice, Page, Pill, SectionLabel, Small, Title } from '../components/ui';
import { formatHora } from '../utils/dateFieldFormat';
import { estadoTurno, modalidadLabel } from '../lib/turnoEstado';
import { useLiveRefresh } from '../lib/useLiveRefresh';
import {
  anuncioDeTurno,
  consultaCerrada,
  consultaEnAtencion,
  estadoVisible,
  formatoLimite,
  puedeReprogramarAhora,
} from '../lib/turnoPaciente';
import { decisionReservaConsulta } from '../lib/turnoReserva';
import { claveContexto, desfaseServidor, ReservaPacienteCbu, reservasEnTramite } from '../lib/reservaCbu';
import { revisionTurnos, useAhoraTurnos, useRefrescoPorInstantes } from '../lib/turnoVivo';
import {
  accionTarjetaAviso,
  desfaseAvisos,
  instantesRefresco,
  recordatorioPagado,
  type RespuestaAsistencia,
  respuestasDisponibles,
  textoRespuestaOk,
  tipoAviso,
} from '../lib/avisoAsistencia';
import AvisoTurnoRespuesta, { enviarRespuestaAsistencia } from '../components/AvisoTurnoRespuesta';

/**
 * Próximos: futuros no cerrados, consulta en atención aunque haya pasado el horario,
 * o anunciado en recepción que todavía espera el llamado.
 */
function esPendienteAtencion(t: Turno, nowMs: number, recepcion: RecepcionHoy | null): boolean {
  if (consultaEnAtencion(t)) return true;
  if (['CANCELADO', 'REALIZADO', 'NO_ASISTIO'].includes(estadoVisible(t))) return false;
  if (anuncioDeTurno(recepcion, t).esperaLlamado) return true;
  return new Date(t.fecha_hora_inicio).getTime() > nowMs;
}

/**
 * Lista / agenda de turnos (separada del menú de inicio).
 */
export default function MisTurnos() {
  const { user, clinic, refreshUser } = useSession();
  const puedeTurnos = Boolean(user?.puede_turnos ?? (user?.rol === 'paciente' || user?.rol === 'medico'));
  // Solo el alta de turnos nuevos depende del modo de /me/; la lista y la reagenda no.
  const decisionReserva = decisionReservaConsulta(user);
  const [turnos, setTurnos] = useState<Turno[]>([]);
  // TURNOS-M07c: hora del servidor (`hora_referencia`) para avisos y plazos.
  const [desfase, setDesfase] = useState(0);
  const [recepcionHoy, setRecepcionHoy] = useState<RecepcionHoy | null>(null);
  // M08d: desfase de /recepcion/hoy/ (`servidor_ahora`) para la ventana «Estoy en sala».
  const [desfaseRecep, setDesfaseRecep] = useState(0);
  const instantes = useMemo(
    () => [...instantesRefresco(turnos, desfase), ...instantesLlegada(recepcionHoy, desfaseRecep)],
    [turnos, desfase, recepcionHoy, desfaseRecep]
  );
  // «Podés reprogramarlo…» desaparece al vencer el plazo aunque no cambie la revisión.
  const [nowTelefono, tocarReloj] = useAhoraTurnos(instantes);
  const now = nowTelefono + desfase;
  const ahoraLlegada = nowTelefono + desfaseRecep;
  const [enFoco, setEnFoco] = useState(false);
  const enviando = useRef(false);
  const [loading, setLoading] = useState(puedeTurnos);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState('');
  // M08d: resultado ligado al turno exacto, la sesión y el día (se oculta en atención o al terminar).
  const [avisoLlegada, setAvisoLlegada] = useState<ResultadoLlegada | null>(null);
  const [anunciadosOk, setAnunciadosOk] = useState<string[]>([]);
  const loadGen = useRef(0);
  // Filtro por día con la fecha argentina (no la del teléfono).
  const [fecha, setFecha] = useState(() => fechaAR(Date.now()));
  const [porDia, setPorDia] = useState(user?.rol === 'medico');
  // TURNOS-M06: reservas con transferencia en trámite (horario retenido ≠ turno confirmado).
  const [pagosEnTramite, setPagosEnTramite] = useState<number | null>(null);
  const rol = user?.rol;
  const contexto = claveContexto(clinic?.code, user);

  // Cambio de sesión, usuario o clínica: el resultado y los anunciados llevan el contexto y
  // no se muestran en otro. Un GET anterior que llega después del posterior se descarta; la última carga apaga el indicador.
  const refresh = useCallback(async (opts?: { silent?: boolean }) => {
    const gen = ++loadGen.current;
    tocarReloj();
    if (!opts?.silent) {
      setLoading(true);
      setError('');
    }
    const vigenteSesion = capturarVigenciaSesion();
    const vigente = () => gen === loadGen.current && vigenteSesion();
    try {
      if (puedeTurnos) {
        const lista = await allPages<Turno>('/turnos/');
        if (!vigente()) return;
        setDesfase(desfaseAvisos(lista, Date.now()));
        setTurnos(lista);
      }
      if (rol === 'paciente') {
        const r = await api<RecepcionHoy>('/recepcion/hoy/');
        if (!vigente()) return;
        setDesfaseRecep(desfaseRecepcion(r, Date.now()));
        setRecepcionHoy(r);
      } else {
        setRecepcionHoy(null);
        setDesfaseRecep(0);
      }
    } catch (e) {
      if (!opts?.silent && vigente()) {
        setError(e instanceof Error ? e.message : 'No se pudo consultar la agenda.');
      }
    } finally {
      if (gen === loadGen.current) setLoading(false);
    }
  }, [puedeTurnos, rol, tocarReloj]);

  // Al enfocar: perfil (modo de reserva) y reservas CBU en trámite. Ningún fallo acá
  // bloquea la lista de turnos (servidores anteriores responden 404).
  const refreshPagos = useCallback(async () => {
    if (rol !== 'paciente') return;
    await refreshUser().catch(() => null);
    try {
      const data = await api<{ fecha_servidor: string; reservas: ReservaPacienteCbu[] }>('/reservas-cbu/');
      const desfase = desfaseServidor(data.fecha_servidor, Date.now());
      setPagosEnTramite(reservasEnTramite(data.reservas, desfase, Date.now()).length);
    } catch {
      setPagosEnTramite(null);
    }
  }, [rol, refreshUser]);

  useFocusEffect(
    useCallback(() => {
      setEnFoco(true);
      void refresh();
      void refreshPagos();
      return () => setEnFoco(false);
    }, [refresh, refreshPagos])
  );

  // Sin sondeo con la pantalla detrás de otra.
  useLiveRefresh(() => refresh({ silent: true }), {
    enabled: Boolean(puedeTurnos) && enFoco,
    getRevision: revisionTurnos,
  });
  // Apertura/cierre de avisos y límites de reagenda aunque la revisión no cambie.
  useRefrescoPorInstantes(instantes, Boolean(puedeTurnos) && enFoco, () => void refresh({ silent: true }));

  // TURNOS-M07c: respuesta presencial desde la tarjeta (si se cerró el emergente). Un solo
  // POST a la vez; tras éxito o conflicto se relee la lista.
  const responderAsistencia = async (t: Turno, respuesta: RespuestaAsistencia) => {
    if (enviando.current) return;
    enviando.current = true;
    setBusyId(t.id);
    setError('');
    try {
      await enviarRespuestaAsistencia(t, respuesta, respuesta === 'NO_ASISTIRE');
      const ok = textoRespuestaOk(t, respuesta);
      Alert.alert(ok.titulo, ok.texto);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo registrar tu respuesta. Probá de nuevo.');
    } finally {
      await refresh({ silent: true });
      enviando.current = false;
      setBusyId(null);
    }
  };

  const { pendientes, pasados } = useMemo(() => {
    const base = porDia
      ? turnos.filter((t) => fechaARDeIso(t.fecha_hora_inicio) === fecha)
      : turnos.filter((t) => t.estado !== 'CANCELADO');

    const pend = base
      .filter((t) => esPendienteAtencion(t, now, recepcionHoy))
      .sort(
        (a, b) =>
          new Date(a.fecha_hora_inicio).getTime() - new Date(b.fecha_hora_inicio).getTime()
      );
    const past = base
      .filter((t) => !esPendienteAtencion(t, now, recepcionHoy))
      .sort(
        (a, b) =>
          new Date(b.fecha_hora_inicio).getTime() - new Date(a.fecha_hora_inicio).getTime()
      )
      .slice(0, porDia ? 50 : 15);

    return { pendientes: pend, pasados: past };
  }, [turnos, porDia, fecha, now, recepcionHoy]);

  // M08d: solo con el ítem de ESTE turno (o `turno_hoy_id` exacto en servidores viejos) y
  // la hora del servidor; nunca se asume que se puede si falta el ítem entre varios.
  const puedeEstoyEnSala = (t: Turno) => {
    if (user?.rol !== 'paciente') return false;
    if (consultaCerrada(t)) return false;
    if (!['RESERVADO', 'CONFIRMADO'].includes(t.estado)) return false;
    if (anunciadosOk.includes(`${contexto}|${t.id}|${t.fecha_hora_inicio}`)) return false;
    return puedeAnunciarse(recepcionHoy, t.id, t.fecha_hora_inicio, ahoraLlegada, nowTelefono);
  };

  const estoyEnSala = async (turnoId: number) => {
    if (enviando.current) return;
    enviando.current = true;
    const vigente = capturarVigenciaSesion();
    const ctx = contexto;
    setBusyId(turnoId);
    setError('');
    setAvisoLlegada(null);
    try {
      const data = await api<AnuncioRecepcion>('/recepcion/estoy-en-sala/', 'POST', {
        turno_id: turnoId,
      });
      if (!vigente()) return;
      // En la pantalla, sin emergente que tape el aviso de asistencia o un llamado; tras el
      // éxito la acción de ese turno no se reactiva.
      const inicio = turnos.find((t) => t.id === turnoId)?.fecha_hora_inicio ?? '';
      setAnunciadosOk((prev) => [...prev, `${ctx}|${turnoId}|${inicio}`]);
      setAvisoLlegada(
        crearResultadoLlegada(
          turnoId,
          'Estoy en sala',
          textoRespuestaAnuncio(data, turnoId),
          ctx,
          desfaseRecep
        )
      );
      await refresh({ silent: true });
    } catch (e) {
      if (vigente()) setError(e instanceof Error ? e.message : 'No se pudo anunciarte en recepción.');
    } finally {
      enviando.current = false;
      setBusyId(null);
    }
  };

  const renderTurno = (t: Turno, tone: 'alive' | 'past') => {
    const d = new Date(t.fecha_hora_inicio);
    const estado = estadoTurno(t, user?.rol);
    const modalidad = modalidadLabel(t.modalidad_cobertura);
    return (
      <Card key={t.id} tone={tone}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`Ver turno del ${d.toLocaleDateString('es-AR')} a las ${formatHora(d)}`}
          onPress={() => router.push({ pathname: '/turno/[id]', params: { id: String(t.id) } })}
          style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 14, opacity: pressed ? 0.7 : 1 })}
        >
          <View
            style={{
              width: 56,
              paddingVertical: 6,
              borderRadius: 12,
              alignItems: 'center',
              backgroundColor: tone === 'past' ? '#e2eaee' : colors.primarySoft,
            }}
          >
            <Text style={{ fontSize: 12, color: colors.muted, textTransform: 'uppercase' }}>
              {d.toLocaleDateString('es-AR', { month: 'short' }).replace('.', '')}
            </Text>
            <Text style={{ fontSize: 22, fontWeight: '800', color: tone === 'past' ? colors.muted : colors.primaryDark }}>
              {d.getDate()}
            </Text>
          </View>
          <View style={{ flex: 1, gap: 2 }}>
            <Text style={{ fontWeight: '700', fontSize: 16, color: tone === 'past' ? colors.muted : colors.ink }}>
              {d.toLocaleDateString('es-AR', { weekday: 'long' })} · {formatHora(d)} h
            </Text>
            <Small>
              {user?.rol === 'medico' ? t.paciente_nombre : t.medico_nombre} ·{' '}
              {t.tipo === 'ESTUDIO' ? 'Estudio' : 'Consulta'}
              {modalidad ? ` · ${modalidad}` : ''}
            </Small>
          </View>
          <Text style={{ color: colors.primary, fontSize: 22 }}>›</Text>
        </Pressable>
        <Pill label={estado.label} tone={tone === 'past' && estado.tone !== 'danger' ? 'neutral' : estado.tone} />
        {user?.rol === 'paciente' && tone === 'alive' && t.reprogramar_hasta && puedeReprogramarAhora(t, now) ? (
          <Small>{`Podés reprogramarlo una vez hasta el ${formatoLimite(t.reprogramar_hasta)} h.`}</Small>
        ) : null}
        {user?.rol === 'paciente' && tone === 'alive' && tipoAviso(t) === 'PRESENCIAL' ? (
          <AvisoTurnoRespuesta
            turno={t}
            ahoraServidorMs={now}
            busy={busyId !== null}
            onResponder={(r) => void responderAsistencia(t, r)}
          />
        ) : null}
        {user?.rol === 'paciente' &&
        tone === 'alive' &&
        tipoAviso(t) === 'PRESENCIAL' &&
        !t.requiere_aceptacion_paciente &&
        !consultaCerrada(t) &&
        !respuestasDisponibles(t, now).length ? (
          <Small>{accionTarjetaAviso(t, now)?.texto}</Small>
        ) : null}
        {user?.rol === 'paciente' && tone === 'alive' && recordatorioPagado(t, now) ? (
          <Small>Mañana es tu consulta. Ya está abonada y confirmada: no hace falta que confirmes.</Small>
        ) : null}
        {user?.rol === 'paciente' && tone === 'alive' && t.requiere_aceptacion_paciente ? (
          <Small>Secretaría propuso un nuevo horario: entrá al turno para aceptarlo o rechazarlo.</Small>
        ) : null}
        {user?.rol === 'paciente' && consultaEnAtencion(t) ? (
          <Small>Tu consulta está en curso.</Small>
        ) : null}
        {(() => {
          // Mismo texto de llegada que Inicio, detalle y Mis estudios.
          const anuncio = anuncioDeTurno(recepcionHoy, t);
          const texto =
            user?.rol === 'paciente'
              ? textoLlegada({
                  puede: puedeEstoyEnSala(t),
                  esperaLlamado: anuncio.esperaLlamado,
                  codigo: anuncio.codigo,
                  mensajePago: pagoDeTurno(recepcionHoy, t.id).mensajePago,
                })
              : null;
          return texto ? (
            <Notice tone={anuncio.esperaLlamado ? 'success' : 'info'}>{texto}</Notice>
          ) : null;
        })()}
        {puedeEstoyEnSala(t) && (
          <Action
            title="Estoy en sala"
            icon="📍"
            disabled={busyId === t.id}
            onPress={() => void estoyEnSala(t.id)}
          />
        )}
      </Card>
    );
  };

  if (!puedeTurnos) {
    return (
      <Page>
        <Title>Mis turnos</Title>
        <Card>
          <Body>Con tu rol ({user?.rol}) no hay agenda de turnos en la app.</Body>
        </Card>
      </Page>
    );
  }

  return (
    <Page>
      <Title>{user?.rol === 'medico' ? 'Mi agenda' : 'Mis turnos'}</Title>

      <View style={{ flexDirection: 'row', gap: 8 }}>
        <View style={{ flex: 1 }}>
          <Action title="Lista" variant={porDia ? 'ghost' : 'secondary'} onPress={() => setPorDia(false)} />
        </View>
        <View style={{ flex: 1 }}>
          <Action title="Por día" variant={porDia ? 'secondary' : 'ghost'} onPress={() => setPorDia(true)} />
        </View>
      </View>

      {porDia && (
        <Card>
          <Calendar value={fecha} onChange={setFecha} />
        </Card>
      )}

      <ErrorText text={error} />
      {avisoLlegada && resultadoLlegadaVisible(avisoLlegada, contexto, ahoraLlegada, turnos, recepcionHoy) ? (
        <Notice tone="success" title={avisoLlegada.titulo}>
          {avisoLlegada.texto}
        </Notice>
      ) : null}
      {loading ? (
        <Loading />
      ) : (
        <>
          {!pendientes.length && !pasados.length && (
            <Card>
              <Body>No hay turnos {porDia ? 'para este día' : 'para mostrar'}.</Body>
            </Card>
          )}

          {user?.rol === 'paciente' && decisionReserva.tipo === 'actual' && (
            <Action
              title={pendientes.length ? 'Sacar turno de otra especialidad' : 'Sacar turno'}
              icon="📅"
              variant={pendientes.length ? 'ghost' : 'primary'}
              onPress={() => router.push('/reservar')}
            />
          )}
          {user?.rol === 'paciente' && decisionReserva.tipo === 'cbu' && (
            <Action
              title={pendientes.length ? 'Reservar consulta de otra especialidad' : 'Reservar consulta online'}
              icon="📅"
              variant={pendientes.length ? 'ghost' : 'primary'}
              onPress={() => router.push('/reserva-online')}
            />
          )}
          {user?.rol === 'paciente' && decisionReserva.tipo === 'pago_no_disponible' && (
            <Notice tone="neutral" title="Turnos nuevos">
              {decisionReserva.mensaje}
            </Notice>
          )}
          {user?.rol === 'paciente' && pagosEnTramite ? (
            <Notice tone="warn" title="Reservas en trámite">
              {pagosEnTramite === 1
                ? 'Tenés 1 horario retenido o en revisión. Todavía no es un turno confirmado.'
                : `Tenés ${pagosEnTramite} horarios retenidos o en revisión. Todavía no son turnos confirmados.`}
            </Notice>
          ) : null}
          {user?.rol === 'paciente' && (decisionReserva.tipo === 'cbu' || pagosEnTramite !== null) ? (
            <Action title="Mis pagos" icon="🧾" variant="ghost" onPress={() => router.push('/mis-pagos')} />
          ) : null}

          {pendientes.length > 0 && (
            <>
              <SectionLabel>Próximos</SectionLabel>
              {pendientes.map((t) => renderTurno(t, 'alive'))}
            </>
          )}

          {pasados.length > 0 && (
            <>
              <SectionLabel>Anteriores</SectionLabel>
              {pasados.map((t) => renderTurno(t, 'past'))}
            </>
          )}
        </>
      )}
      <Action title="Actualizar" variant="ghost" disabled={loading} onPress={() => void refresh()} />
    </Page>
  );
}
