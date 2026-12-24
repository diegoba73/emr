import React, { useCallback, useMemo, useRef, useState } from 'react';
import { Alert, Text, View } from 'react-native';
import { router, useFocusEffect } from 'expo-router';
import { allPages, api, capturarVigenciaSesion } from '../../lib/api';
import {
  AnuncioRecepcion,
  EstudioResumen,
  RecepcionHoy,
  Turno,
} from '../../lib/types';
import { useSession } from '../../lib/session';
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
} from '../../lib/estoyEnSala';
import { claveContexto } from '../../lib/reservaCbu';
import { anuncioDeTurno, consultaCerrada } from '../../lib/turnoPaciente';
import { useRefrescoPorInstantes } from '../../lib/turnoVivo';
import { Action, Body, Card, colors, ErrorText, Field, Loading, Notice, Page, Pill, Title } from '../../components/ui';
import { formatFechaHoraDisplay } from '../../utils/dateFieldFormat';
import { estadoTurno } from '../../lib/turnoEstado';
import {
  desfaseAvisos,
  type RespuestaAsistencia,
  textoRespuestaOk,
  tipoAviso,
} from '../../lib/avisoAsistencia';
import AvisoTurnoRespuesta, { enviarRespuestaAsistencia } from '../../components/AvisoTurnoRespuesta';

function esTurnoEstudio(t: Turno): boolean {
  if (t.tipo === 'ESTUDIO') return true;
  if (t.viene_de_pedido_estudio) return true;
  return Boolean(t.estudio_complementario?.id);
}

export default function EstudiosList() {
  const { user, clinic } = useSession();
  const [rows, setRows] = useState<EstudioResumen[]>([]);
  const [turnosEstudio, setTurnosEstudio] = useState<Turno[]>([]);
  const [recepcionHoy, setRecepcionHoy] = useState<RecepcionHoy | null>(null);
  const [q, setQ] = useState('');
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [now, setNow] = useState(() => Date.now());
  // TURNOS-M07c: hora del servidor para el aviso presencial.
  const [desfase, setDesfase] = useState(0);
  // M08d: desfase de /recepcion/hoy/ (`servidor_ahora`) para la ventana «Estoy en sala».
  const [desfaseRecep, setDesfaseRecep] = useState(0);
  // M08d: resultado ligado al turno exacto, la sesión y el día (se oculta en atención o al terminar).
  const [avisoLlegada, setAvisoLlegada] = useState<ResultadoLlegada | null>(null);
  const [anunciadosOk, setAnunciadosOk] = useState<string[]>([]);
  const [enFoco, setEnFoco] = useState(false);
  const enviando = useRef(false);
  const loadGen = useRef(0);
  // Sesión de la API con la que se obtuvo el resultado (tras logout/login no se muestra).
  const [resultadoSesion, setResultadoSesion] = useState<{ vigente: () => boolean } | null>(null);
  const rol = user?.rol;
  const contexto = claveContexto(clinic?.code, user);

  // Cambio de sesión, usuario o clínica: el resultado y los anunciados llevan el contexto y
  // no se muestran en otro. Un GET anterior que llega después del posterior se descarta; la última carga apaga el indicador.
  const load = useCallback(
    async (search = q) => {
      const gen = ++loadGen.current;
      setLoading(true);
      setError('');
      setNow(Date.now());
      const vigenteSesion = capturarVigenciaSesion();
      const vigente = () => gen === loadGen.current && vigenteSesion();
      try {
        const path =
          search.trim() && rol === 'medico'
            ? `/estudios/?q=${encodeURIComponent(search.trim())}`
            : '/estudios/';
        const data = await api<{ results: EstudioResumen[] }>(path);
        if (!vigente()) return;
        setRows(data.results || []);

        if (rol === 'paciente') {
          const [lista, recepcion] = await Promise.all([
            allPages<Turno>('/turnos/'),
            api<RecepcionHoy>('/recepcion/hoy/'),
          ]);
          if (!vigente()) return;
          setDesfase(desfaseAvisos(lista, Date.now()));
          setDesfaseRecep(desfaseRecepcion(recepcion, Date.now()));
          setNow(Date.now());
          // Sin filtrar por el reloj del teléfono: el horario se decide en pantalla con la
          // hora del servidor (`servidor_ahora`), así un teléfono adelantado no oculta la cita.
          setTurnosEstudio(
            lista.filter((t) => esTurnoEstudio(t) && ['RESERVADO', 'CONFIRMADO'].includes(t.estado))
          );
          setRecepcionHoy(recepcion);
        } else {
          setTurnosEstudio([]);
          setRecepcionHoy(null);
          setDesfaseRecep(0);
        }
      } catch (e) {
        if (vigente()) setError(e instanceof Error ? e.message : 'No se pudieron cargar los estudios.');
      } finally {
        if (gen === loadGen.current) setLoading(false);
      }
    },
    [q, rol]
  );

  useFocusEffect(
    useCallback(() => {
      setEnFoco(true);
      void load('');
      return () => setEnFoco(false);
    }, [load])
  );

  // Medianoche argentina y apertura/cierre de la ventana: se relee aunque no cambie la revisión.
  const instantes = useMemo(
    () => instantesLlegada(recepcionHoy, desfaseRecep),
    [recepcionHoy, desfaseRecep]
  );
  useRefrescoPorInstantes(instantes, rol === 'paciente' && enFoco, () => void load(q));

  const ahoraLlegada = now + desfaseRecep;

  // M08d: solo con el ítem de ESTE turno (o `turno_hoy_id` exacto en servidores viejos).
  const puedeEstoyEnSala = (t: Turno) => {
    if (user?.rol !== 'paciente') return false;
    if (consultaCerrada(t) || !['RESERVADO', 'CONFIRMADO'].includes(t.estado)) return false;
    if (anunciadosOk.includes(`${contexto}|${t.id}|${t.fecha_hora_inicio}`)) return false;
    return puedeAnunciarse(recepcionHoy, t.id, t.fecha_hora_inicio, ahoraLlegada, now);
  };

  const anunciadoEnSala = (t: Turno) => anuncioDeTurno(recepcionHoy, t).anunciado;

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
      // El resultado queda ligado a la sesión de la API del pedido: tras logout/login (aunque
      // sea la misma cuenta) no se muestra.
      setResultadoSesion({ vigente });
      // En la pantalla, sin emergente que tape el aviso de asistencia o un llamado; tras el
      // éxito la acción de ese turno no se reactiva.
      const inicio = turnosEstudio.find((t) => t.id === turnoId)?.fecha_hora_inicio ?? '';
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
      await load(q);
    } catch (e) {
      if (vigente()) setError(e instanceof Error ? e.message : 'No se pudo anunciarte en recepción.');
    } finally {
      enviando.current = false;
      setBusyId(null);
    }
  };

  // Estudio presencial: «No asistiré» libera el horario y conserva la indicación.
  const responderAsistencia = async (t: Turno, respuesta: RespuestaAsistencia) => {
    if (enviando.current) return;
    enviando.current = true;
    setBusyId(t.id);
    setError('');
    let fallo = '';
    try {
      await enviarRespuestaAsistencia(t, respuesta, respuesta === 'NO_ASISTIRE');
      const ok = textoRespuestaOk(t, respuesta);
      Alert.alert(ok.titulo, ok.texto);
    } catch (e) {
      fallo = e instanceof Error ? e.message : 'No se pudo registrar tu respuesta. Probá de nuevo.';
    } finally {
      await load('');
      if (fallo) setError(fallo);
      enviando.current = false;
      setBusyId(null);
    }
  };

  // Hora del servidor: en ventana (la decide `puedeAnunciarse`, sin extenderla), anunciado y
  // esperando el llamado aunque haya pasado el horario, o de hoy (fecha argentina) y todavía
  // no pasado (1 min de gracia) para contexto, sin botón.
  const turnosEnVentanaOHoy = turnosEstudio.filter(
    (t) =>
      puedeEstoyEnSala(t) ||
      anunciadoEnSala(t) ||
      anuncioDeTurno(recepcionHoy, t).esperaLlamado ||
      (user?.rol === 'paciente' &&
        fechaARDeIso(t.fecha_hora_inicio) === fechaAR(ahoraLlegada) &&
        new Date(t.fecha_hora_inicio).getTime() > ahoraLlegada - 60_000)
  );

  return (
    <Page>
      <Title>Mis estudios</Title>
      <Body>
        {user?.rol === 'paciente'
          ? 'Turnos de estudio de hoy (con anuncio en sala) e informes ya entregados.'
          : 'Estudios validados o entregados. Podés buscar por paciente o tipo.'}
      </Body>

      {user?.rol === 'paciente' &&
      avisoLlegada &&
      resultadoSesion?.vigente() &&
      resultadoLlegadaVisible(avisoLlegada, contexto, ahoraLlegada, turnosEstudio, recepcionHoy) ? (
        <Notice tone="success" title={avisoLlegada.titulo}>
          {avisoLlegada.texto}
        </Notice>
      ) : null}
      {user?.rol === 'paciente' && turnosEnVentanaOHoy.length > 0 && (
        <>
          <Body>Turnos de estudio</Body>
          {turnosEnVentanaOHoy.map((t) => (
            <Card key={`turno-${t.id}`}>
              <Text style={{ fontWeight: '800', fontSize: 17, color: colors.ink }}>
                {t.estudio_nombre ||
                  t.estudio_complementario?.tipo_estudio_nombre ||
                  'Estudio'}
              </Text>
              <Body>{formatFechaHoraDisplay(t.fecha_hora_inicio)} h</Body>
              <Pill {...estadoTurno(t)} />
              {(() => {
                // Mismo texto de llegada que Inicio, Mis turnos y detalle.
                const a = anuncioDeTurno(recepcionHoy, t);
                const texto = textoLlegada({
                  puede: puedeEstoyEnSala(t),
                  esperaLlamado: a.esperaLlamado,
                  codigo: a.codigo,
                  mensajePago: pagoDeTurno(recepcionHoy, t.id).mensajePago,
                });
                return texto ? (
                  <Notice tone={a.esperaLlamado ? 'success' : 'info'}>{texto}</Notice>
                ) : null;
              })()}
              {puedeEstoyEnSala(t) && (
                <Action
                  title="Estoy en sala"
                  disabled={busyId === t.id}
                  onPress={() => void estoyEnSala(t.id)}
                />
              )}
              {!anunciadoEnSala(t) && tipoAviso(t) === 'PRESENCIAL' && (
                <AvisoTurnoRespuesta
                  turno={t}
                  ahoraServidorMs={now + desfase}
                  busy={busyId !== null}
                  onResponder={(r) => void responderAsistencia(t, r)}
                />
              )}
              <Action
                secondary
                title="Ver turno"
                onPress={() =>
                  router.push({ pathname: '/turno/[id]', params: { id: String(t.id) } })
                }
              />
            </Card>
          ))}
        </>
      )}

      {user?.rol === 'medico' && (
        <Card>
          <Field
            label="Buscar"
            placeholder="Paciente, DNI o tipo"
            value={q}
            onChangeText={setQ}
            autoCorrect={false}
            onSubmitEditing={() => void load(q)}
          />
          <Action title="Buscar" secondary disabled={loading} onPress={() => void load(q)} />
        </Card>
      )}
      <ErrorText text={error} />
      {loading ? (
        <Loading />
      ) : (
        <>
          <Body>Informes entregados</Body>
          {!rows.length && (
            <Card>
              <Body>No hay estudios para mostrar.</Body>
            </Card>
          )}
          {rows.map((r) => (
            <Card key={r.id}>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', gap: 8 }}>
                <Text style={{ fontWeight: '800', fontSize: 17, color: colors.ink, flex: 1 }}>
                  {r.tipo_nombre}
                </Text>
                <Text style={{ color: colors.muted, fontSize: 13 }}>{r.estado_display}</Text>
              </View>
              {user?.rol === 'medico' && <Body>{r.paciente_nombre}</Body>}
              <Body>
                {r.fecha_solicitud
                  ? new Date(r.fecha_solicitud).toLocaleDateString('es-AR')
                  : 'Sin fecha'}
              </Body>
              <Action
                secondary
                title="Ver estudio"
                onPress={() =>
                  router.push({ pathname: '/estudios/[id]', params: { id: String(r.id) } })
                }
              />
            </Card>
          ))}
        </>
      )}
      <Action title="Actualizar" secondary disabled={loading} onPress={() => void load(q)} />
      <Action title="Volver" secondary onPress={() => router.replace('/')} />
    </Page>
  );
}
