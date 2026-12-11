import React, { useEffect, useMemo, useRef, useState } from 'react';
import { router, useLocalSearchParams } from 'expo-router';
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
  const [turnoVigente, setTurnoVigente] = useState<Turno | null>(null);
  const [bloqueoReprogramar, setBloqueoReprogramar] = useState('');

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
      try {
        if (user?.rol === 'paciente') {
          const me = await api<Perfil>('/me/');
          if (!active) return;
          setPerfil(me);
        }
        if (esReprogramar && reprogramarId) {
          const t = await api<Turno>(`/turnos/${reprogramarId}/`);
          if (!active) return;
          if (!t.puede_reprogramar) {
            setBloqueoReprogramar(t.motivo_bloqueo_reprogramar || 'No podés reprogramar este turno.');
            return;
          }
          setMedico({ id: t.medico_id, nombre: t.medico_nombre, apellido: '', nombre_completo: t.medico_nombre });
          return;
        }
        const propios = await allPages<Turno>('/turnos/');
        const ahora = Date.now();
        const vigente = propios.find(
          (t) =>
            new Date(t.fecha_hora_inicio).getTime() > ahora &&
            (t.estado === 'RESERVADO' || t.estado === 'CONFIRMADO')
        );
        if (vigente) {
          if (active) setTurnoVigente(vigente);
          return;
        }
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
      getRevision: async () => {
        const data = await api<{ revision: string }>('/turnos/revision/');
        return data.revision;
      },
    }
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
        router.replace({ pathname: '/turno/[id]', params: { id: t.id } });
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

  if (bloqueoReprogramar) {
    return (
      <Page>
        <Title>Reprogramar turno</Title>
        <Notice tone="warn">{bloqueoReprogramar}</Notice>
        <Action title="Volver" secondary onPress={() => router.back()} />
      </Page>
    );
  }

  if (turnoVigente) {
    return (
      <Page>
        <Title>Sacar turno</Title>
        <Notice tone="info" title="Ya tenés un turno próximo">
          {`${fechaLarga(turnoVigente.fecha_hora_inicio)} a las ${formatHoraDisplay(new Date(turnoVigente.fecha_hora_inicio))} con ${turnoVigente.medico_nombre}.\n\nDesde la app se puede tener un turno a la vez. Podés reprogramarlo una vez si faltan al menos 48 horas; para cancelarlo o sacar otro, contactá a secretaría.`}
        </Notice>
        <Action
          title="Ver mi turno"
          onPress={() => router.replace({ pathname: '/turno/[id]', params: { id: String(turnoVigente.id) } })}
        />
        <Action title="Volver al inicio" variant="ghost" onPress={() => router.replace('/')} />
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
          {!filtrados.length && <Body>No encontramos profesionales con esa búsqueda.</Body>}
          <View style={{ gap: 8 }}>
            {filtrados.slice(0, 40).map((m) => {
              const elegido = medico?.id === m.id;
              return (
                <Pressable
                  key={m.id}
                  accessibilityRole="radio"
                  accessibilityState={{ selected: elegido }}
                  onPress={() => {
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
                      opacity: pressed ? 0.85 : 1,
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
          ) : slots.length ? (
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
              {slots.map((sl) => {
                const elegido = slot?.inicio === sl.inicio;
                return (
                  <Pressable
                    key={sl.inicio}
                    accessibilityRole="button"
                    accessibilityState={{ selected: elegido }}
                    onPress={() => setSlot(sl)}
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
          {!loading && !buscandoProximo && !slots.length && (
            <Action title="Buscar el próximo día con horarios" secondary onPress={() => void buscarProximoDia()} />
          )}
          <Action title="Continuar" disabled={!slot} onPress={() => irA('confirmar')} />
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
            placeholder={esReprogramar ? 'Ej.: no puedo ese día' : 'Ej.: control, resultados, dolor de pecho'}
            value={motivo}
            onChangeText={setMotivo}
            maxLength={255}
            editable={!busy}
          />
          {esReprogramar && (
            <Notice tone="warn">Solo podés reprogramar una vez desde la app.</Notice>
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
