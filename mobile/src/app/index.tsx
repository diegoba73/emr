import React, { useCallback, useMemo, useState } from 'react';
import { Alert, AppState, Text, View } from 'react-native';
import { router, useFocusEffect } from 'expo-router';
import { useSession } from '../lib/session';
import { allPages, api } from '../lib/api';
import { AnuncioRecepcion, RecepcionHoy, Turno } from '../lib/types';
import AnnouncementsBanner from '../components/AnnouncementsBanner';
import {
  Action,
  Card,
  colors,
  ErrorText,
  Loading,
  Notice,
  Page,
  Pill,
  SectionLabel,
  Small,
  Tile,
  TileGrid,
} from '../components/ui';
import { formatHoraDisplay } from '../utils/dateFieldFormat';
import { estadoTurno, fechaLarga, modalidadLabel } from '../lib/turnoEstado';
import { enVentanaEstoyEnSala } from '../lib/estoyEnSala';
import { turnoMananaSinRespuesta } from '../lib/turnoManana';
import type { AnnouncementAudience } from '../lib/announcements';

/** Turnos por los que ya se preguntó: una vez por apertura de la app. */
const asistenciaPreguntada = new Set<number>();

/** Turnos futuros activos (pendientes de atención / confirmación). */
function countTurnosPendientes(turnos: Turno[], nowMs: number): number {
  return turnos.filter((t) => {
    if (t.estado === 'CANCELADO' || t.estado === 'REALIZADO' || t.estado === 'NO_ASISTIO') {
      return false;
    }
    if (new Date(t.fecha_hora_inicio).getTime() <= nowMs) return false;
    return (
      t.estado === 'RESERVADO' ||
      t.estado === 'CONFIRMADO' ||
      Boolean(t.requiere_aceptacion_paciente)
    );
  }).length;
}

function saludo(): string {
  const h = new Date().getHours();
  if (h < 12) return 'Buen día';
  if (h < 20) return 'Buenas tardes';
  return 'Buenas noches';
}

/** Qué tiene que hacer el paciente con su próximo turno, en una línea. */
function proximaAccion(t: Turno, nowMs: number, puedeEstoyEnSala: boolean): string {
  if (puedeEstoyEnSala) return 'Cuando llegues a la clínica, tocá «Estoy en sala».';
  if (t.requiere_aceptacion_paciente) return 'Secretaría propuso un nuevo horario: aceptalo o rechazalo.';
  if (t.estado === 'RESERVADO') return 'Falta confirmar el turno.';
  if (t.estado === 'CONFIRMADO' && !t.asistencia_confirmada_en) return 'Avisanos si vas a asistir.';
  if (new Date(t.fecha_hora_inicio).getTime() - nowMs < 24 * 3600 * 1000) return 'Te esperamos. Llegá unos minutos antes.';
  return 'Todo listo. Te vamos a recordar el turno.';
}

export default function Home() {
  const { user } = useSession();
  const esPaciente = user?.rol === 'paciente';
  const puedeTurnos = Boolean(user?.puede_turnos ?? (user?.rol === 'paciente' || user?.rol === 'medico'));
  const puedeEstudios = user?.rol === 'paciente' || user?.rol === 'medico';
  const [turnos, setTurnos] = useState<Turno[]>([]);
  const [loadingHome, setLoadingHome] = useState(Boolean(esPaciente || puedeTurnos));
  const [error, setError] = useState('');
  const [recepcionHoy, setRecepcionHoy] = useState<RecepcionHoy | null>(null);
  const [busyAnuncio, setBusyAnuncio] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const rol = user?.rol;

  const audience: AnnouncementAudience = useMemo(() => {
    if (user?.rol === 'paciente') return 'paciente';
    if (user?.rol === 'medico' || user?.rol === 'bioquimico' || user?.rol === 'secretaria') return 'staff';
    return 'all';
  }, [user?.rol]);

  const refreshHome = useCallback(async (): Promise<Turno[]> => {
    let cargados: Turno[] = [];
    setNow(Date.now());
    setError('');
    setLoadingHome(true);
    try {
      const tasks: Array<Promise<void>> = [];
      if (puedeTurnos) {
        tasks.push(
          allPages<Turno>('/turnos/').then((lista) => {
            cargados = lista;
            setTurnos(lista);
          })
        );
      } else {
        setTurnos([]);
      }
      if (rol === 'paciente') {
        tasks.push(api<RecepcionHoy>('/recepcion/hoy/').then(setRecepcionHoy));
      } else {
        setRecepcionHoy(null);
      }
      await Promise.all(tasks);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo actualizar el inicio.');
    } finally {
      setNow(Date.now());
      setLoadingHome(false);
    }
    return cargados;
  }, [puedeTurnos, rol]);

  const confirmarAsistencia = useCallback(
    async (turno: Turno) => {
      let fallo = '';
      try {
        if (turno.estado === 'RESERVADO') await api(`/turnos/${turno.id}/confirmar/`, 'POST', {});
        await api(`/turnos/${turno.id}/asistencia/`, 'POST', {});
        Alert.alert('¡Gracias!', 'Tu asistencia quedó confirmada.');
      } catch (e) {
        fallo = e instanceof Error ? e.message : 'No se pudo confirmar la asistencia.';
      }
      await refreshHome();
      if (fallo) setError(fallo);
    },
    [refreshHome]
  );

  const preguntarAsistencia = useCallback(
    (lista: Turno[]) => {
      const turno = turnoMananaSinRespuesta(lista, Date.now());
      if (!turno || asistenciaPreguntada.has(turno.id)) return;
      asistenciaPreguntada.add(turno.id);
      const hora = formatHoraDisplay(new Date(turno.fecha_hora_inicio));
      const con = turno.medico_nombre ? ` con ${turno.medico_nombre}` : '';
      Alert.alert('Mañana tenés un turno', `A las ${hora} h${con}. ¿Vas a asistir?`, [
        { text: 'Ahora no', style: 'cancel' },
        {
          text: 'No puedo ir',
          onPress: () =>
            Alert.alert('No puedo ir', 'Comunicate con secretaría para liberar o cambiar el horario.'),
        },
        { text: 'Sí, voy a asistir', onPress: () => void confirmarAsistencia(turno) },
      ]);
    },
    [confirmarAsistencia]
  );

  useFocusEffect(
    useCallback(() => {
      let enfocada = true;
      const actualizar = () =>
        void refreshHome().then((lista) => {
          if (enfocada && esPaciente) preguntarAsistencia(lista);
        });
      actualizar();
      // La app puede quedar abierta en segundo plano desde que se sacó el turno.
      const sub = AppState.addEventListener('change', (estado) => {
        if (estado === 'active') actualizar();
      });
      return () => {
        enfocada = false;
        sub.remove();
      };
    }, [refreshHome, preguntarAsistencia, esPaciente])
  );

  const badgeTurnos = countTurnosPendientes(turnos, now);

  const proximoTurno = esPaciente
    ? turnos
        .filter(
          (t) =>
            new Date(t.fecha_hora_inicio).getTime() > now &&
            (t.estado === 'RESERVADO' || t.estado === 'CONFIRMADO')
        )
        .sort((a, b) => new Date(a.fecha_hora_inicio).getTime() - new Date(b.fecha_hora_inicio).getTime())[0]
    : undefined;

  const estadoRecepcionProximo = proximoTurno
    ? recepcionHoy?.turnos_estoy_en_sala?.find((x) => x.turno_id === proximoTurno.id)
    : undefined;
  const proximoPuedeEstoyEnSala = Boolean(
    proximoTurno &&
      enVentanaEstoyEnSala(proximoTurno.fecha_hora_inicio, now) &&
      (estadoRecepcionProximo ? estadoRecepcionProximo.puedo_estoy_en_sala : recepcionHoy?.turno_hoy_id === proximoTurno.id && recepcionHoy?.puedo_estoy_en_sala)
  );

  const mostrarAnuncio = (data: AnuncioRecepcion, titulo: string) => {
    Alert.alert(titulo, data.codigo_llamado ? `${data.mensaje}\n\nCódigo: ${data.codigo_llamado}` : data.mensaje);
  };

  const estoyEnSala = useCallback(async () => {
    setBusyAnuncio(true);
    setError('');
    try {
      const data = await api<AnuncioRecepcion>(
        '/recepcion/estoy-en-sala/',
        'POST',
        proximoTurno ? { turno_id: proximoTurno.id } : {}
      );
      mostrarAnuncio(data, 'Estoy en sala');
      await refreshHome();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo anunciarte en recepción.');
    } finally {
      setBusyAnuncio(false);
    }
  }, [refreshHome, proximoTurno]);

  const anuncioLab = useCallback(async () => {
    setBusyAnuncio(true);
    setError('');
    try {
      const data = await api<AnuncioRecepcion>('/recepcion/anuncio-lab/', 'POST', {});
      mostrarAnuncio(data, 'Laboratorio');
      await refreshHome();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo anunciarte al laboratorio.');
    } finally {
      setBusyAnuncio(false);
    }
  }, [refreshHome]);

  const confirmarAnuncioLab = () =>
    Alert.alert(
      'Anunciarme al laboratorio',
      'Usalo solo si ya estás en la clínica para hacerte un análisis. Vas a quedar en la fila de extracción.',
      [
        { text: 'Volver', style: 'cancel' },
        { text: 'Ya estoy en la clínica', onPress: () => void anuncioLab() },
      ]
    );

  const primerNombre = (user?.nombre || '').split(' ')[0];

  return (
    <Page compactClinic={false}>
      <View style={{ gap: 2 }}>
        <Small>{saludo()},</Small>
        <Text accessibilityRole="header" style={{ color: colors.ink, fontSize: 26, fontWeight: '800' }}>
          {primerNombre || 'Bienvenido'}
        </Text>
      </View>

      <AnnouncementsBanner audience={audience} />
      <ErrorText text={error} />

      {esPaciente && (
        <>
          <SectionLabel>Tu próximo turno</SectionLabel>
          {loadingHome && !turnos.length ? (
            <Loading />
          ) : proximoTurno ? (
            <Card tone="alive">
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
                <View style={{ flex: 1 }}>
                  <Text style={{ color: colors.ink, fontSize: 18, fontWeight: '800' }}>
                    {fechaLarga(proximoTurno.fecha_hora_inicio)}
                  </Text>
                  <Text style={{ color: colors.primaryDark, fontSize: 30, fontWeight: '800' }}>
                    {formatHoraDisplay(new Date(proximoTurno.fecha_hora_inicio))} h
                  </Text>
                </View>
                <Pill {...estadoTurno(proximoTurno)} />
              </View>
              <Text style={{ color: colors.ink, fontSize: 16, fontWeight: '600' }}>
                {proximoTurno.medico_nombre}
              </Text>
              <Small>
                {proximoTurno.tipo === 'ESTUDIO' ? proximoTurno.estudio_nombre || 'Estudio' : 'Consulta'}
                {modalidadLabel(proximoTurno.modalidad_cobertura) ? ` · ${modalidadLabel(proximoTurno.modalidad_cobertura)}` : ''}
              </Small>
              <Notice tone="info">{proximaAccion(proximoTurno, now, proximoPuedeEstoyEnSala)}</Notice>
              {proximoPuedeEstoyEnSala ? (
                <Action title="Estoy en sala" icon="📍" disabled={busyAnuncio} onPress={() => void estoyEnSala()} />
              ) : (
                <Action
                  title={
                    proximoTurno.requiere_aceptacion_paciente
                      ? 'Ver nuevo horario'
                      : proximoTurno.estado === 'RESERVADO'
                        ? 'Confirmar turno'
                        : proximoTurno.estado === 'CONFIRMADO' && !proximoTurno.asistencia_confirmada_en
                          ? 'Confirmar asistencia'
                          : 'Ver detalle'
                  }
                  secondary={proximoTurno.estado === 'CONFIRMADO' && Boolean(proximoTurno.asistencia_confirmada_en)}
                  onPress={() => router.push({ pathname: '/turno/[id]', params: { id: String(proximoTurno.id) } })}
                />
              )}
            </Card>
          ) : (
            <Card tone="hero">
              <Text style={{ color: '#fff', fontSize: 20, fontWeight: '800' }}>No tenés turnos próximos</Text>
              <Text style={{ color: '#d7f0f2', fontSize: 15, lineHeight: 21 }}>
                Elegí profesional, día y horario en pocos pasos. Podés atenderte como particular o con tu obra social.
              </Text>
              <View style={{ backgroundColor: '#fff', borderRadius: 12 }}>
                <Action title="Sacar turno" variant="secondary" icon="📅" onPress={() => router.push('/reservar')} />
              </View>
            </Card>
          )}
          {recepcionHoy?.estoy_en_sala ? (
            <Notice tone="success" title="Ya estás anunciado en recepción">
              {recepcionHoy.estoy_en_sala.codigo_llamado
                ? `Tu código es ${recepcionHoy.estoy_en_sala.codigo_llamado}. Esperá el llamado.`
                : 'Esperá el llamado.'}
            </Notice>
          ) : null}
          {recepcionHoy?.lab ? (
            <Notice tone="success" title="Estás en la fila del laboratorio">
              {recepcionHoy.lab.codigo_llamado
                ? `Tu código es ${recepcionHoy.lab.codigo_llamado}. Esperá el llamado.`
                : 'Esperá el llamado.'}
            </Notice>
          ) : null}
        </>
      )}

      <SectionLabel>{esPaciente ? 'Qué querés hacer' : 'Accesos'}</SectionLabel>
      <TileGrid>
        {puedeTurnos ? (
          <Tile
            icon="🗓️"
            title={user?.rol === 'medico' ? 'Mi agenda' : 'Mis turnos'}
            subtitle={user?.rol === 'medico' ? 'Pacientes del día' : 'Próximos y anteriores'}
            badge={badgeTurnos}
            onPress={() => router.push('/turnos')}
          />
        ) : null}
        {esPaciente ? (
          <Tile icon="🧪" title="Resultados de laboratorio" subtitle="Informes validados y PDF" onPress={() => router.push('/informes')} />
        ) : (
          <Tile icon="🧪" title="Informes de laboratorio" subtitle={user?.puede_validar_informes ? 'Ver y validar' : 'Ver informes'} onPress={() => router.push('/informes')} />
        )}
        {puedeEstudios ? (
          <Tile
            icon="🩺"
            title={esPaciente ? 'Mis estudios' : 'Estudios'}
            subtitle={esPaciente ? 'Turnos e informes de estudios' : 'Informes entregados'}
            onPress={() => router.push('/estudios')}
          />
        ) : null}
        {esPaciente ? (
          <Tile icon="📋" title="Consultas anteriores" subtitle="Fecha y profesional" onPress={() => router.push('/consultas')} />
        ) : null}
        {user?.puede_pedir_lab ? (
          <Tile icon="🧾" title="Pedir laboratorio" subtitle="Nueva orden" onPress={() => router.push('/lab')} />
        ) : null}
        <Tile icon="👤" title="Mi cuenta" subtitle={esPaciente ? 'Cobertura y avisos' : 'Sesión y clínica'} onPress={() => router.push('/ajustes')} />
      </TileGrid>

      {esPaciente && !recepcionHoy?.lab && (
        <Card>
          <Text style={{ color: colors.ink, fontSize: 16, fontWeight: '700' }}>¿Venís a sacarte sangre?</Text>
          <Small>Si ya estás en la clínica para un análisis, anunciate y esperá el llamado del laboratorio.</Small>
          <Action title="Anunciarme al laboratorio" secondary disabled={busyAnuncio} onPress={confirmarAnuncioLab} />
        </Card>
      )}

      {!puedeTurnos && !puedeEstudios && (
        <Notice tone="neutral">
          {`Con tu rol (${user?.rol}) podés consultar informes de laboratorio${user?.rol === 'bioquimico' ? ' y validar u informar parcialmente' : ''}.`}
        </Notice>
      )}
    </Page>
  );
}
