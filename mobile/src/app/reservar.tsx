import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Redirect, router, useLocalSearchParams } from 'expo-router';
import { Pressable, Text, View } from 'react-native';
import { allPages, api } from '../lib/api';
import { useSession } from '../lib/session';
import { Medico, ModalidadCobertura, Perfil, Slot, Turno } from '../lib/types';
import { dateKey } from '../lib/calendar';
import Calendar from '../components/Calendar';
import {
  Action,
  Body,
  Card,
  colors,
  ErrorText,
  Field,
  InfoRow,
  Loading,
  Notice,
  OptionCard,
  Page,
  Small,
  Steps,
  Subtitle,
  Title,
} from '../components/ui';
import { formatHoraDisplay } from '../utils/dateFieldFormat';
import { fechaLarga, modalidadLabel } from '../lib/turnoEstado';
import {
  especialidadesOcupadas,
  formatoLimite,
  medicoEnEspecialidadOcupada,
  mismoInstante,
  MSG_ESPECIALIDAD_OCUPADA,
  plazoVencido,
  puedeReprogramarAhora,
  turnoVigente,
} from '../lib/turnoPaciente';
import { decisionReservaConsulta, MSG_SIN_URGENCIAS, puedeSacarTurnoNuevo } from '../lib/turnoReserva';
import { revisionTurnos, useAhoraTurnos } from '../lib/turnoVivo';
import { useLiveRefresh } from '../lib/useLiveRefresh';

type Paso = 'cobertura' | 'profesional' | 'horario' | 'confirmar';
const PASOS_RESERVA: Paso[] = ['cobertura', 'profesional', 'horario', 'confirmar'];
const PASOS_REPROGRAMAR: Paso[] = ['horario', 'confirmar'];
const ETIQUETA_PASO: Record<Paso, string> = {
  cobertura: 'Cobertura',
  profesional: 'Profesional',
  horario: 'Horario',
  confirmar: 'Confirmar',
};
const DIAS_BUSQUEDA_PROXIMO = 21;

const normalizar = (texto: string) =>
  texto.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const nombreMedico = (m: Medico) => m.nombre_completo || `${m.apellido}, ${m.nombre}`;

export default function Booking() {
  const { user, clinic } = useSession();
  const params = useLocalSearchParams<{ reprogramar?: string }>();
  const reprogramarId = params.reprogramar ? Number(params.reprogramar) : null;
  const esReprogramar = Boolean(reprogramarId && !Number.isNaN(reprogramarId));
  const pasos = esReprogramar ? PASOS_REPROGRAMAR : PASOS_RESERVA;

  const [paso, setPaso] = useState<Paso>(pasos[0]);
  const [perfil, setPerfil] = useState<Perfil | null>(null);
  const [modalidad, setModalidad] = useState<ModalidadCobertura | null>(null);
  const [medicos, setMedicos] = useState<Medico[]>([]);
  const [medico, setMedico] = useState<Medico | null>(null);
  const [busqueda, setBusqueda] = useState('');
  const [fecha, setFecha] = useState(dateKey(new Date()));
  const [calendarKey, setCalendarKey] = useState(0);
  const [slots, setSlots] = useState<Slot[]>([]);
  const [slot, setSlot] = useState<Slot | null>(null);
  const [motivo, setMotivo] = useState('');
  const [cargandoInicial, setCargandoInicial] = useState(true);
  const [loading, setLoading] = useState(false);
  const [buscandoProximo, setBuscandoProximo] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  const lock = useRef(false);
  /** Consultas vigentes del paciente: guía por especialidad (el servidor valida siempre). */
  const [propios, setPropios] = useState<{ lista: Turno[]; en: number }>({ lista: [], en: 0 });
  const [reprogramarHasta, setReprogramarHasta] = useState<string | null>(null);
  const [inicioOriginal, setInicioOriginal] = useState<string | null>(null);
  const [bloqueoReprogramar, setBloqueoReprogramar] = useState('');
  // Reloj del plazo: se actualiza al vencer (aunque la pantalla quede abierta) y al retomar la app.
  const [now, tocarReloj] = useAhoraTurnos(
    reprogramarHasta ? [new Date(reprogramarHasta).getTime() + 1000] : []
  );
  const plazoVencidoAhora = esReprogramar && plazoVencido(reprogramarHasta, now);
  /** Revisa el plazo con la hora real (al elegir horario, continuar y antes del POST). */
  const plazoSigueVigente = () => {
    if (esReprogramar && plazoVencido(reprogramarHasta, Date.now())) {
      tocarReloj();
      return false;
    }
    return true;
  };

  const cobertura = perfil?.cobertura;
  /** Servidores sin el campo nuevo no aceptan `modalidad_cobertura` en la reserva. */
  const servidorAdmiteModalidad = perfil?.cobertura !== undefined;
  const tieneObraSocial = Boolean(
    cobertura ? cobertura.obra_social_codigo && cobertura.obra_social_codigo !== 'PARTICULAR' : perfil?.cobertura_completa
  );
  const obraSocialCompleta = tieneObraSocial && perfil?.cobertura_completa !== false;

  useEffect(() => {
    let active = true;
    (async () => {
      let meCargado: Perfil | null = null;
      try {
        if (user?.rol === 'paciente') {
          const me = await api<Perfil>('/me/');
          if (!active) return;
          meCargado = me;
          setPerfil(me);
        }
        if (esReprogramar && reprogramarId) {
          const t = await api<Turno>(`/turnos/${reprogramarId}/`);
          if (!active) return;
          if (!puedeReprogramarAhora(t, Date.now())) {
            setBloqueoReprogramar(t.motivo_bloqueo_reprogramar || 'No podés reprogramar este turno.');
            return;
          }
          setReprogramarHasta(t.reprogramar_hasta || null);
          setInicioOriginal(t.fecha_hora_inicio);
          setMedico({ id: t.medico_id, nombre: t.medico_nombre, apellido: '', nombre_completo: t.medico_nombre });
          return;
        }
        // Modo con pago total sin integración: no se cargan agendas ni se ofrecen horarios.
        if (user?.rol === 'paciente' && !puedeSacarTurnoNuevo(meCargado)) return;
        // Sin tope global: un turno por especialidad. Se cargan los propios solo para guiar.
        const lista = await allPages<Turno>('/turnos/');
        if (active) setPropios({ lista, en: Date.now() });
        const m = await allPages<Medico>('/medicos/');
        if (active) {
          setMedicos(
            [...m].sort((a, b) =>
              `${a.apellido} ${a.nombre}`.localeCompare(`${b.apellido} ${b.nombre}`, 'es')
            )
          );
        }
      } catch (e) {
        if (active) setError(e instanceof Error ? e.message : 'No se pudo cargar la agenda.');
      } finally {
        if (active) setCargandoInicial(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [esReprogramar, reprogramarId, user?.rol]);

  const medicoId = medico?.id;
  // Al cambiar médico/fecha/reload se descartan los horarios previos antes de pedir los nuevos.
  const slotsKey = `${medicoId ?? ''}|${fecha}|${reload}`;
  const [slotsKeyPrevio, setSlotsKeyPrevio] = useState(slotsKey);
  if (slotsKeyPrevio !== slotsKey) {
    setSlotsKeyPrevio(slotsKey);
    setSlots([]);
    setSlot(null);
    setLoading(Boolean(medicoId));
  }
  useEffect(() => {
    if (!medicoId) return;
    let active = true;
    api<{ slots: Slot[] }>(`/medicos/${medicoId}/slots/?fecha=${fecha}&tipo=CONSULTA`)
      .then((r) => {
        if (active) setSlots(r.slots);
      })
      .catch((e) => {
        if (active) setError(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [medicoId, fecha, reload]);

  useLiveRefresh(
    () => {
      if (!medicoId || paso !== 'horario') return;
      return api<{ slots: Slot[] }>(`/medicos/${medicoId}/slots/?fecha=${fecha}&tipo=CONSULTA`)
        .then((r) => {
          setSlots(r.slots);
          setSlot((actual) => (actual && r.slots.some((x) => x.inicio === actual.inicio) ? actual : null));
        })
        .catch(() => undefined);
    },
    {
      enabled: Boolean(medicoId) && paso === 'horario',
      getRevision: revisionTurnos,
    }
  );

  // Al reprogramar no se ofrece el mismo instante del turno actual (el servidor también lo rechaza).
  const slotsVisibles = useMemo(
    () => (inicioOriginal ? slots.filter((sl) => !mismoInstante(sl.inicio, inicioOriginal)) : slots),
    [slots, inicioOriginal]
  );

  const ocupadas = useMemo(() => especialidadesOcupadas(propios.lista, propios.en), [propios]);
  const vigentesPropios = useMemo(
    () => propios.lista.filter((t) => turnoVigente(t, propios.en)).length,
    [propios]
  );

  const palabras = normalizar(busqueda).trim().split(/\s+/).filter(Boolean);
  const filtrados = useMemo(
    () =>
      palabras.length
        ? medicos.filter((m) =>
            palabras.every((p) =>
              normalizar(`${nombreMedico(m)} ${m.nombre} ${m.apellido} ${m.especialidad_nombre || ''}`).includes(p)
            )
          )
        : medicos,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [medicos, busqueda]
  );

  const buscarProximoDia = async () => {
    if (!medicoId) return;
    setBuscandoProximo(true);
    setError('');
    try {
      const base = new Date(`${fecha}T12:00:00`);
      for (let i = 1; i <= DIAS_BUSQUEDA_PROXIMO; i++) {
        const d = new Date(base);
        d.setDate(base.getDate() + i);
        const key = dateKey(d);
        const r = await api<{ slots: Slot[] }>(`/medicos/${medicoId}/slots/?fecha=${key}&tipo=CONSULTA`);
        if (r.slots.length) {
          setFecha(key);
          setCalendarKey((k) => k + 1);
          return;
        }
      }
      setError(`No encontramos horarios libres en los próximos ${DIAS_BUSQUEDA_PROXIMO} días. Probá con otro profesional o consultá a secretaría.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo buscar disponibilidad.');
    } finally {
      setBuscandoProximo(false);
    }
  };

  const confirmar = async () => {
    if (lock.current || !slot) return;
    if (!plazoSigueVigente()) return;
    // Alta nueva con pago total aún no integrado: nunca se envía el POST directo.
    if (!esReprogramar && !puedeSacarTurnoNuevo(perfil)) return;
    lock.current = true;
    setBusy(true);
    setError('');
    try {
      if (esReprogramar && reprogramarId) {
        const t = await api<Turno>(`/turnos/${reprogramarId}/reprogramar-horario/`, 'POST', {
          horario_id: slot.horario_id,
          inicio: slot.inicio,
          motivo: motivo.trim() || 'Reprogramación desde la app',
        });
        router.replace({ pathname: '/turno/[id]', params: { id: t.id, reprogramado: '1' } });
        return;
      }
      const body: Record<string, unknown> = { horario_id: slot.horario_id, inicio: slot.inicio, motivo: motivo.trim() };
      if (servidorAdmiteModalidad && modalidad) body.modalidad_cobertura = modalidad;
      const t = await api<Turno>('/turnos/reservar-horario/', 'POST', body);
      router.replace({ pathname: '/turno/[id]', params: { id: t.id, nuevo: '1' } });
    } catch (e) {
      const msg = e instanceof Error ? e.message : 'No se pudo guardar el turno.';
      setError(msg);
      if (/cobertura|afiliado|plan|obra social/i.test(msg) && !esReprogramar) {
        setPaso('cobertura');
      } else if (/especialidad/i.test(msg) && !esReprogramar) {
        // Tope por especialidad (validado en servidor): volver a elegir profesional.
        setPaso('profesional');
      } else {
        setPaso('horario');
        setReload((v) => v + 1);
      }
    } finally {
      lock.current = false;
      setBusy(false);
    }
  };

  if (user?.rol !== 'paciente') {
    return (
      <Page>
        <Notice title="Solo para pacientes">
          La reserva de turnos nuevos es para pacientes. La gestión de agenda corresponde a secretaría.
        </Notice>
      </Page>
    );
  }

  if (cargandoInicial) {
    return (
      <Page>
        <Loading />
      </Page>
    );
  }

  const decision = decisionReservaConsulta(perfil);
  // TURNOS-M06: con el piloto CBU el alta nueva va por retención + transferencia (nunca
  // el POST directo). La reprogramación de un turno ya pagado sigue acá, sin cobrar.
  if (!esReprogramar && decision.tipo === 'cbu') {
    return <Redirect href="/reserva-online" />;
  }
  if (!esReprogramar && decision.tipo === 'pago_no_disponible') {
    return (
      <Page>
        <Title>Sacar turno</Title>
        <Notice tone="warn" title="Consultas particulares con pago total">
          {decision.mensaje}
        </Notice>
        <Small>{MSG_SIN_URGENCIAS}</Small>
        <Action title="Ver mis turnos" secondary onPress={() => router.replace('/turnos')} />
        <Action title="Volver" variant="ghost" onPress={() => router.back()} />
      </Page>
    );
  }

  if (bloqueoReprogramar || plazoVencidoAhora) {
    return (
      <Page>
        <Title>Reprogramar turno</Title>
        <Notice tone="warn">
          {bloqueoReprogramar ||
            `El plazo para cambiar el horario venció el ${formatoLimite(reprogramarHasta || '')} h. Comunicate con secretaría.`}
        </Notice>
        <Action title="Volver" secondary onPress={() => router.back()} />
      </Page>
    );
  }

  const indice = pasos.indexOf(paso);
  const irA = (p: Paso) => {
    setError('');
    setPaso(p);
  };
  const anterior = () => (indice > 0 ? irA(pasos[indice - 1]) : router.back());

  const resumenCobertura = cobertura
    ? [
        cobertura.obra_social_nombre,
        cobertura.plan && (/^plan\b/i.test(cobertura.plan) ? cobertura.plan : `Plan ${cobertura.plan}`),
        cobertura.numero_afiliado && `Afiliado ${cobertura.numero_afiliado}`,
      ]
        .filter(Boolean)
        .join(' · ')
    : '';

  return (
    <Page>
      <Title>{esReprogramar ? 'Reprogramar turno' : 'Sacar turno'}</Title>
      <Steps steps={pasos.map((p) => ETIQUETA_PASO[p])} current={indice} />
      <ErrorText text={error} />

      {paso === 'cobertura' && (
        <>
          <Subtitle>¿Cómo vas a atenderte?</Subtitle>
          <OptionCard
            icon="💳"
            title="Particular"
            description="Abonás la consulta en la clínica. No necesitás datos de obra social."
            selected={modalidad === 'PARTICULAR'}
            onPress={() => setModalidad('PARTICULAR')}
          />
          <OptionCard
            icon="🏥"
            title="Obra social"
            description={
              tieneObraSocial
                ? resumenCobertura || 'Se usa la cobertura cargada en tu ficha.'
                : 'No tenés una obra social cargada en tu ficha.'
            }
            selected={modalidad === 'OBRA_SOCIAL'}
            disabled={!obraSocialCompleta}
            onPress={() => setModalidad('OBRA_SOCIAL')}
          />
          {!tieneObraSocial && (
            <Notice tone="neutral">
              Si tenés obra social, pedí en secretaría que la carguen en tu ficha. Mientras tanto podés sacar el turno como particular.
            </Notice>
          )}
          {tieneObraSocial && !obraSocialCompleta && (
            <Notice tone="warn" title="Faltan datos de tu obra social">
              {perfil?.cobertura_mensaje ||
                'Faltan el número de afiliado o el plan. Completalos en secretaría o sacá el turno como particular.'}
            </Notice>
          )}
          <Action title="Continuar" disabled={!modalidad} onPress={() => irA('profesional')} />
        </>
      )}

      {paso === 'profesional' && (
        <>
          <Subtitle>Elegí el profesional</Subtitle>
          <Field
            label="Buscar por nombre o especialidad"
            placeholder="Ej.: García o Cardiología"
            value={busqueda}
            autoCorrect={false}
            onChangeText={setBusqueda}
          />
          {vigentesPropios > 0 && (
            <Notice tone="info" title="Un turno por especialidad">
              Ya tenés turnos próximos. Podés sacar otro con un profesional de una especialidad distinta. Los que no podés elegir aparecen marcados.
            </Notice>
          )}
          {!filtrados.length && <Body>No encontramos profesionales con esa búsqueda.</Body>}
          <View style={{ gap: 8 }}>
            {filtrados.slice(0, 40).map((m) => {
              const elegido = medico?.id === m.id;
              const ocupada = medicoEnEspecialidadOcupada(m, ocupadas);
              return (
                <Pressable
                  key={m.id}
                  accessibilityRole="radio"
                  accessibilityState={{ selected: elegido, disabled: ocupada }}
                  accessibilityHint={ocupada ? MSG_ESPECIALIDAD_OCUPADA : undefined}
                  onPress={() => {
                    if (ocupada) {
                      setError(MSG_ESPECIALIDAD_OCUPADA);
                      return;
                    }
                    setMedico(m);
                    setFecha(dateKey(new Date()));
                    setCalendarKey((k) => k + 1);
                    irA('horario');
                  }}
                  style={({ pressed }) => [
                    {
                      flexDirection: 'row',
                      alignItems: 'center',
                      gap: 12,
                      padding: 12,
                      borderRadius: 14,
                      backgroundColor: elegido ? colors.primarySoft : '#fff',
                      borderWidth: 1,
                      borderColor: elegido ? colors.primary : colors.border,
                      opacity: ocupada ? 0.55 : pressed ? 0.85 : 1,
                    },
                  ]}
                >
                  <View
                    style={{
                      width: 40,
                      height: 40,
                      borderRadius: 20,
                      backgroundColor: colors.primarySoft,
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    <Text style={{ color: colors.primaryDark, fontWeight: '800' }}>
                      {(m.apellido || m.nombre || '?').charAt(0).toUpperCase()}
                    </Text>
                  </View>
                  <View style={{ flex: 1 }}>
                    <Text style={{ color: colors.ink, fontSize: 16, fontWeight: '700' }}>{nombreMedico(m)}</Text>
                    {m.especialidad_nombre ? <Small>{m.especialidad_nombre}</Small> : null}
                    {ocupada ? <Small>Ya tenés un turno de esta especialidad</Small> : null}
                  </View>
                  <Text style={{ color: colors.primary, fontSize: 20 }}>›</Text>
                </Pressable>
              );
            })}
          </View>
          {filtrados.length > 40 && <Small>Mostrando 40 de {filtrados.length}. Escribí para filtrar.</Small>}
          <Action title="Atrás" variant="ghost" onPress={anterior} />
        </>
      )}

      {paso === 'horario' && medico && (
        <>
          <Card>
            <Small>Profesional</Small>
            <Subtitle>{nombreMedico(medico)}</Subtitle>
            {medico.especialidad_nombre ? <Small>{medico.especialidad_nombre}</Small> : null}
          </Card>
          <Card>
            <Calendar
              key={calendarKey}
              value={fecha}
              onChange={(d) => {
                setFecha(d);
                setError('');
              }}
              futureOnly
            />
          </Card>
          <Subtitle>Horarios · {fechaLarga(`${fecha}T12:00:00`)}</Subtitle>
          {loading || buscandoProximo ? (
            <Loading />
          ) : slotsVisibles.length ? (
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
              {slotsVisibles.map((sl) => {
                const elegido = slot?.inicio === sl.inicio;
                return (
                  <Pressable
                    key={sl.inicio}
                    accessibilityRole="button"
                    accessibilityState={{ selected: elegido }}
                    onPress={() => {
                      if (plazoSigueVigente()) setSlot(sl);
                    }}
                    style={{
                      width: '23%',
                      paddingVertical: 12,
                      borderRadius: 12,
                      alignItems: 'center',
                      backgroundColor: elegido ? colors.primary : '#fff',
                      borderWidth: 1,
                      borderColor: elegido ? colors.primary : colors.border,
                    }}
                  >
                    <Text style={{ fontWeight: '700', fontSize: 15, color: elegido ? '#fff' : colors.ink }}>
                      {formatHoraDisplay(new Date(sl.inicio))}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
          ) : (
            <Notice tone="neutral">
              No hay horarios libres este día.
            </Notice>
          )}
          {!loading && !buscandoProximo && !slotsVisibles.length && (
            <Action title="Buscar el próximo día con horarios" secondary onPress={() => void buscarProximoDia()} />
          )}
          <Action
            title="Continuar"
            disabled={!slot}
            onPress={() => {
              if (plazoSigueVigente()) irA('confirmar');
            }}
          />
          <Action title="Atrás" variant="ghost" onPress={anterior} />
        </>
      )}

      {paso === 'confirmar' && medico && slot && (
        <>
          <Subtitle>Revisá tu turno</Subtitle>
          <Card tone="alive">
            <Text style={{ color: colors.ink, fontSize: 20, fontWeight: '800' }}>
              {fechaLarga(slot.inicio)}
            </Text>
            <Text style={{ color: colors.primaryDark, fontSize: 28, fontWeight: '800' }}>
              {formatHoraDisplay(new Date(slot.inicio))} h
            </Text>
            <InfoRow label="Profesional" value={nombreMedico(medico)} />
            {medico.especialidad_nombre ? <InfoRow label="Especialidad" value={medico.especialidad_nombre} /> : null}
            <InfoRow label="Duración" value={`${slot.duracion_min} minutos`} />
            {!esReprogramar && modalidad ? (
              <InfoRow
                label="Cobertura"
                value={
                  modalidad === 'OBRA_SOCIAL' && cobertura?.obra_social_nombre
                    ? `Obra social · ${cobertura.obra_social_nombre}`
                    : modalidadLabel(modalidad)
                }
              />
            ) : null}
          </Card>
          <Field
            label={esReprogramar ? 'Motivo del cambio (opcional)' : 'Motivo de la consulta (opcional)'}
            placeholder={esReprogramar ? 'Ej.: no puedo ese día' : 'Ej.: control anual, ver resultados'}
            value={motivo}
            onChangeText={setMotivo}
            maxLength={255}
            editable={!busy}
          />
          {!esReprogramar && <Small>{MSG_SIN_URGENCIAS}</Small>}
          {esReprogramar && (
            <Notice tone="warn">
              {reprogramarHasta
                ? `Solo podés reprogramar una vez desde la app, con el mismo profesional, hasta el ${formatoLimite(reprogramarHasta)} h.`
                : 'Solo podés reprogramar una vez desde la app.'}
            </Notice>
          )}
          <Action
            title={busy ? 'Guardando…' : esReprogramar ? 'Confirmar nuevo horario' : 'Confirmar turno'}
            disabled={busy}
            onPress={() => void confirmar()}
          />
          <Action title="Atrás" variant="ghost" disabled={busy} onPress={anterior} />
        </>
      )}
    </Page>
  );
}
