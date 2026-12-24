import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { Alert, Text, View } from 'react-native';
import { api, capturarVigenciaSesion } from '../../lib/api';
import { AnuncioRecepcion, RecepcionHoy, Turno } from '../../lib/types';
import { useSession } from '../../lib/session';
import {
  Action,
  Body,
  Card,
  colors,
  ErrorText,
  InfoRow,
  Loading,
  Notice,
  Page,
  Pill,
  SectionLabel,
  Small,
} from '../../components/ui';
import { formatHoraDisplay } from '../../utils/dateFieldFormat';
import { estadoTurno, fechaLarga, modalidadLabel } from '../../lib/turnoEstado';
import { useLiveRefresh } from '../../lib/useLiveRefresh';
import {
  crearResultadoLlegada,
  desfaseRecepcion,
  instantesLlegada,
  pagoDeTurno,
  puedeAnunciarse,
  type ResultadoLlegada,
  resultadoLlegadaVisible,
  textoLlegada,
  textoRespuestaAnuncio,
} from '../../lib/estoyEnSala';
import { claveContexto } from '../../lib/reservaCbu';
import {
  anuncioDeTurno,
  consultaCerrada,
  consultaEnAtencion,
  estadoVisible,
  puedeReprogramarAhora,
  textoPlazoReprogramacion,
  turnoVigente,
} from '../../lib/turnoPaciente';
import { revisionTurnos, useAhoraTurnos, useRefrescoPorInstantes } from '../../lib/turnoVivo';
import {
  accionTarjetaAviso,
  avisoDe,
  desfaseAvisos,
  instantesRefresco,
  puedeReagendarDesdeAviso,
  respuestasDisponibles,
  type RespuestaAsistencia,
  textoRespuestaOk,
} from '../../lib/avisoAsistencia';
import AvisoTurnoRespuesta, { enviarRespuestaAsistencia } from '../../components/AvisoTurnoRespuesta';

export default function Detail() {
  const { id, nuevo, reprogramado } = useLocalSearchParams<{
    id: string;
    nuevo?: string;
    reprogramado?: string;
  }>();
  const { user, clinic } = useSession();
  const [turno, setTurno] = useState<Turno | null>(null);
  // TURNOS-M07c: desfase servidor − teléfono (`hora_referencia`); 0 sin aviso (legacy).
  const [desfase, setDesfase] = useState(0);
  // Apertura/cierre del aviso, `reagendar_hasta` y `reprogramar_hasta` (14:00:00 inclusive)
  // en hora del teléfono ya corregida: la pantalla cambia al cruzarlos sin esperar revisión.
  const [recepcionHoy, setRecepcionHoy] = useState<RecepcionHoy | null>(null);
  // M08d: desfase de /recepcion/hoy/ (`servidor_ahora`): ventana «Estoy en sala» y medianoche
  // argentina con la hora del servidor, aunque el teléfono esté en otra zona.
  const [desfaseRecep, setDesfaseRecep] = useState(0);
  const instantes = useMemo(
    () => [...instantesRefresco([turno], desfase), ...instantesLlegada(recepcionHoy, desfaseRecep)],
    [turno, desfase, recepcionHoy, desfaseRecep]
  );
  const [nowTelefono, tocarReloj] = useAhoraTurnos(instantes);
  const now = nowTelefono + desfase;
  const [enFoco, setEnFoco] = useState(false);
  // M08d: resultado del anuncio ligado al turno exacto, la sesión y el día argentino.
  const [avisoLlegada, setAvisoLlegada] = useState<ResultadoLlegada | null>(null);
  // Turno anunciado con éxito (contexto|turno|inicio): «Estoy en sala» no vuelve aunque falle el refresco.
  const [anunciadoOk, setAnunciadoOk] = useState('');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const lock = useRef(false);
  const loadGen = useRef(0);
  const rol = user?.rol;
  const contexto = claveContexto(clinic?.code, user);
  // Turno y sesión en pantalla: una respuesta de A (o de otra sesión) nunca se aplica a B.
  const pantallaRef = useRef({ id, contexto });

  // Cambio de turno (A → B) o de sesión: nada de A queda en pantalla (éxito, código, pago ni
  // acción). Se ajusta en el render (patrón de React) y las cargas de A quedan inválidas.
  const clavePantalla = `${id}|${contexto}`;
  const [pantallaVista, setPantallaVista] = useState(clavePantalla);
  if (pantallaVista !== clavePantalla) {
    setPantallaVista(clavePantalla);
    setTurno(null);
    setRecepcionHoy(null);
    setDesfase(0);
    setDesfaseRecep(0);
    setAvisoLlegada(null);
    setAnunciadoOk('');
    setError('');
    setLoading(true);
  }
  useEffect(() => {
    pantallaRef.current = { id, contexto };
    loadGen.current += 1;
  }, [id, contexto]);

  /**
   * Cada carga captura sesión, turno y generación; tras cada GET (también en errores) se
   * revalida y una respuesta vieja se descarta. La última carga —normal o silenciosa— es la
   * que apaga el indicador, así una silenciosa sobre una normal no lo deja encendido.
   */
  const refresh = useCallback(async (opts?: { silent?: boolean }) => {
    const gen = ++loadGen.current;
    const turnoId = id;
    const ctx = contexto;
    const vigenteSesion = capturarVigenciaSesion();
    const vigente = () =>
      gen === loadGen.current &&
      vigenteSesion() &&
      pantallaRef.current.id === turnoId &&
      pantallaRef.current.contexto === ctx;
    tocarReloj();
    if (!opts?.silent) {
      setLoading(true);
      setError('');
    }
    try {
      const data = await api<Turno>(`/turnos/${turnoId}/`);
      if (!vigente()) return;
      if (String(data?.id) !== String(turnoId)) {
        setTurno(null);
        setError('No se pudo cargar el turno.');
        return;
      }
      if (rol === 'paciente') {
        const recepcion = await api<RecepcionHoy>('/recepcion/hoy/');
        if (!vigente()) return;
        setDesfaseRecep(desfaseRecepcion(recepcion, Date.now()));
        setRecepcionHoy(recepcion);
      } else {
        setRecepcionHoy(null);
        setDesfaseRecep(0);
      }
      setDesfase(desfaseAvisos([data], Date.now()));
      setTurno(data);
    } catch (e) {
      if (!vigente()) return;
      if (!opts?.silent) {
        setTurno(null);
        setError(e instanceof Error ? e.message : 'No se pudo cargar el turno.');
      }
    } finally {
      if (gen === loadGen.current) setLoading(false);
    }
  }, [id, rol, contexto, tocarReloj]);

  useFocusEffect(
    useCallback(() => {
      setEnFoco(true);
      void refresh();
      return () => setEnFoco(false);
    }, [refresh])
  );

  // Sin sondeo con la pantalla detrás de otra.
  useLiveRefresh(() => refresh({ silent: true }), {
    enabled: Boolean(id) && enFoco,
    getRevision: revisionTurnos,
  });
  useRefrescoPorInstantes(instantes, Boolean(id) && enFoco, () => void refresh({ silent: true }));

  /**
   * Un POST a la vez. `misma()` = sigue la misma sesión y el mismo turno en pantalla: si
   * cambió (A → B, logout, otra clínica) no se aplica ni éxito, ni error, ni refresco.
   */
  const run = async (
    fn: (misma: () => boolean) => Promise<void | 'skip-refresh'>,
    fail: string
  ) => {
    if (lock.current) return;
    lock.current = true;
    const turnoId = id;
    const ctx = contexto;
    const vigenteSesion = capturarVigenciaSesion();
    const misma = () =>
      vigenteSesion() && pantallaRef.current.id === turnoId && pantallaRef.current.contexto === ctx;
    setBusy(true);
    setError('');
    try {
      const outcome = await fn(misma);
      if (outcome !== 'skip-refresh' && misma()) {
        await refresh();
      }
    } catch (e) {
      if (misma()) setError(e instanceof Error ? e.message : fail);
    } finally {
      lock.current = false;
      setBusy(false);
    }
  };

  const confirmarTurno = () =>
    run(async () => {
      await api(`/turnos/${id}/confirmar/`, 'POST', {});
    }, 'No se pudo confirmar el turno.');

  const confirmarAsistencia = () =>
    run(async () => {
      await api(`/turnos/${id}/asistencia/`, 'POST', {});
    }, 'No se pudo confirmar la asistencia.');

  // M08d: id explícito del turno en pantalla; la respuesta de otra sesión se descarta y el
  // resultado queda en la pantalla (sin emergente que tape avisos o llamados).
  const estoyEnSala = () =>
    run(async (misma) => {
      const t = turno;
      const turnoId = t?.id;
      if (!t || !turnoId || String(turnoId) !== String(id)) return 'skip-refresh';
      setAvisoLlegada(null);
      const data = await api<AnuncioRecepcion>('/recepcion/estoy-en-sala/', 'POST', {
        turno_id: turnoId,
      });
      if (!misma()) return 'skip-refresh';
      // Tras el éxito la acción no se reactiva, aunque el refresco falle.
      setAnunciadoOk(`${contexto}|${turnoId}|${t.fecha_hora_inicio}`);
      setAvisoLlegada(
        crearResultadoLlegada(
          turnoId,
          'Estoy en sala',
          textoRespuestaAnuncio(data, turnoId),
          contexto,
          desfaseRecep
        )
      );
    }, 'No se pudo anunciarte en recepción.');

  // TURNOS-M07c: único POST `respuesta-asistencia/` (nunca /confirmar/ + /asistencia/).
  const responderAsistencia = (respuesta: RespuestaAsistencia) =>
    run(async (misma) => {
      if (!turno) return 'skip-refresh';
      await enviarRespuestaAsistencia(turno, respuesta, respuesta === 'NO_ASISTIRE');
      if (!misma()) return 'skip-refresh';
      const ok = textoRespuestaOk(turno, respuesta);
      Alert.alert(ok.titulo, ok.texto);
    }, 'No se pudo registrar tu respuesta. Probá de nuevo.');

  const cerrada = Boolean(turno && consultaCerrada(turno));
  const enAtencion = Boolean(turno && consultaEnAtencion(turno));
  const visible = turno ? estadoVisible(turno) : '';
  const anuncio = turno ? anuncioDeTurno(recepcionHoy, turno) : null;
  // Acciones: reservado/confirmado a futuro y consulta sin pasar al médico.
  const activo = Boolean(turno && turnoVigente(turno, now)) && !cerrada;
  // Tarjeta vigente también en atención o si ya se anunció y espera, aunque haya pasado la hora.
  const vigente = Boolean(turno && turnoVigente(turno, now)) || Boolean(anuncio?.esperaLlamado);
  // Avisos de alta/reprogramación/propuesta solo mientras el turno sigue abierto.
  const avisosVigentes = activo && visible !== 'CANCELADO';
  const puedeEstoyEnSala =
    user?.rol === 'paciente' &&
    Boolean(turno) &&
    !cerrada &&
    ['RESERVADO', 'CONFIRMADO'].includes(turno!.estado) &&
    anunciadoOk !== `${contexto}|${turno!.id}|${turno!.fecha_hora_inicio}` &&
    puedeAnunciarse(
      recepcionHoy,
      turno!.id,
      turno!.fecha_hora_inicio,
      nowTelefono + desfaseRecep,
      nowTelefono
    );
  const textoLlegadaTurno =
    turno && anuncio
      ? textoLlegada({
          puede: puedeEstoyEnSala,
          esperaLlamado: anuncio.esperaLlamado,
          codigo: anuncio.codigo,
          mensajePago: pagoDeTurno(recepcionHoy, turno.id).mensajePago,
        })
      : null;

  const esEstudio =
    Boolean(turno?.viene_de_pedido_estudio) || Boolean(turno?.estudio_complementario?.id);
  const pideAceptacion = Boolean(turno?.requiere_aceptacion_paciente);
  // TURNOS-M07c: `null` = legacy o servidor anterior (sin objeto): flujo previo intacto.
  const tipoAvisoTurno = avisoDe(turno)?.tipo ?? null;
  const esPresencial = tipoAvisoTurno === 'PRESENCIAL';
  const esPagadoApp = tipoAvisoTurno === 'PAGADO_APP';
  const esPaciente = user?.rol === 'paciente';
  const puedeAceptarOConfirmar =
    Boolean(activo) &&
    esPaciente &&
    turno?.estado === 'RESERVADO' &&
    // Con aviso nunca se usa /confirmar/ salvo para aceptar la propuesta de secretaría.
    (tipoAvisoTurno === null || pideAceptacion) &&
    // Anunciado en sala ya se muestra «Confirmado»: no pedir «Confirmá» salvo propuesta pendiente.
    (pideAceptacion || visible === 'RESERVADO') &&
    (!esEstudio || pideAceptacion);
  // Rechazar la propuesta cancela el turno: nunca para una consulta pagada por app.
  const puedeRechazarReprogramacion =
    Boolean(activo) && esPaciente && !esPagadoApp && Boolean(turno?.puede_cancelar) && pideAceptacion;
  // Presencial con aviso: el cambio es por secretaría. Pagado por app: conserva el cambio
  // permitido antes del aviso (M01–M03) y durante la víspera (`REAGENDAR`, `reagendar_hasta`).
  const puedeReprogramar =
    Boolean(activo) &&
    esPaciente &&
    !esPresencial &&
    Boolean(
      turno &&
        (puedeReprogramarAhora(turno, now) || (esPagadoApp && puedeReagendarDesdeAviso(turno, now)))
    );
  const textoPlazo =
    esPaciente && activo && turno && !esPresencial ? textoPlazoReprogramacion(turno, now) : '';
  const mostrarAyudaCancel = Boolean(activo) && esPaciente && !pideAceptacion && !esEstudio;
  // Texto del aviso (antes, durante o ya respondido) cuando no hay botones de respuesta.
  const textoAviso =
    esPaciente && activo && turno && tipoAvisoTurno && !pideAceptacion && !respuestasDisponibles(turno, now).length
      ? accionTarjetaAviso(turno, now)?.texto ?? ''
      : '';
  const pasos = !turno
    ? []
    : esPagadoApp
      ? [
          { label: 'Consulta reservada', done: true },
          { label: 'Abonada y confirmada', done: true },
          { label: 'Anunciado en sala (el día del turno)', done: Boolean(anuncio?.anunciado) },
        ]
      : esPresencial
        ? [
            { label: 'Turno reservado', done: true },
            {
              label: user?.rol === 'medico' ? 'Paciente confirmó asistencia' : 'Asistencia confirmada',
              done: Boolean(avisoDe(turno)?.respondido || turno.asistencia_confirmada_en),
            },
            { label: 'Anunciado en sala (el día del turno)', done: Boolean(anuncio?.anunciado) },
          ]
        : [
            { label: 'Turno reservado', done: true },
            { label: 'Turno confirmado', done: visible === 'CONFIRMADO' },
            {
              label: user?.rol === 'medico' ? 'Paciente confirmó asistencia' : 'Asistencia confirmada',
              done: Boolean(turno.asistencia_confirmada_en),
            },
            { label: 'Anunciado en sala (el día del turno)', done: Boolean(anuncio?.anunciado) },
          ];

  return (
    <Page>
      <ErrorText text={error} />
      {loading ? (
        <Loading />
      ) : (
        turno && (
          <>
            {nuevo === '1' && reprogramado !== '1' && avisosVigentes && (
              <Notice tone="success" title="¡Listo! Tu turno quedó guardado">
                {tipoAvisoTurno
                  ? accionTarjetaAviso(turno, now)?.texto ?? 'Te esperamos.'
                  : visible === 'RESERVADO'
                    ? 'Confirmalo acá abajo. Cerca de la fecha te vamos a pedir que confirmes tu asistencia.'
                    : 'Te esperamos. Si no podés venir, avisá a secretaría.'}
              </Notice>
            )}
            {reprogramado === '1' && avisosVigentes && (
              <Notice tone="success" title="Cambio de horario guardado">
                Tu turno anterior quedó liberado y este es tu nuevo horario.
              </Notice>
            )}
            {user?.rol === 'paciente' && enAtencion && (
              <Notice tone="success" title="Tu consulta está en curso">
                Secretaría ya te pasó con el profesional. Este turno no admite cambios desde la app.
              </Notice>
            )}
            <Card tone={vigente ? 'alive' : 'past'}>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', gap: 8 }}>
                <Small>{turno.tipo === 'ESTUDIO' ? 'Estudio' : 'Consulta'}</Small>
                <Pill {...estadoTurno(turno, user?.rol)} />
              </View>
              <Text style={{ color: colors.ink, fontSize: 21, fontWeight: '800' }}>
                {fechaLarga(turno.fecha_hora_inicio)}
              </Text>
              <Text style={{ color: colors.primaryDark, fontSize: 30, fontWeight: '800' }}>
                {formatHoraDisplay(new Date(turno.fecha_hora_inicio))} h
              </Text>
              {turno.tipo === 'ESTUDIO' && (
                <InfoRow
                  label="Estudio"
                  value={
                    turno.estudio_nombre ||
                    turno.estudio_complementario?.tipo_estudio_nombre ||
                    (turno.motivo_reserva
                      ? turno.motivo_reserva.replace(/^(Estudio|Procedimiento)\s*:\s*/i, '')
                      : 'Estudio')
                  }
                />
              )}
              <InfoRow label="Profesional" value={turno.medico_nombre} />
              {user?.rol === 'medico' && <InfoRow label="Paciente" value={turno.paciente_nombre} />}
              {modalidadLabel(turno.modalidad_cobertura) ? (
                <InfoRow label="Cobertura" value={modalidadLabel(turno.modalidad_cobertura)} />
              ) : null}
              {turno.motivo_reserva && turno.tipo !== 'ESTUDIO' ? (
                <InfoRow label="Motivo" value={turno.motivo_reserva} />
              ) : null}
            </Card>

            {activo && !pideAceptacion && (
              <Card>
                <SectionLabel>Pasos del turno</SectionLabel>
                {pasos.map((p) => (
                  <View key={p.label} style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
                    <View
                      style={{
                        width: 22,
                        height: 22,
                        borderRadius: 11,
                        alignItems: 'center',
                        justifyContent: 'center',
                        backgroundColor: p.done ? colors.success : '#e2eaee',
                      }}
                    >
                      <Text style={{ color: '#fff', fontSize: 12, fontWeight: '800' }}>{p.done ? '✓' : ''}</Text>
                    </View>
                    <Text style={{ color: p.done ? colors.ink : colors.muted, fontSize: 15 }}>{p.label}</Text>
                  </View>
                ))}
              </Card>
            )}
            {pideAceptacion && avisosVigentes && (
              <Notice tone="warn" title="Nuevo horario propuesto">
                {esPagadoApp
                  ? 'Secretaría reprogramó esta consulta. Aceptá el nuevo horario o, si no te sirve, comunicate con secretaría.'
                  : 'Secretaría reprogramó este turno. Aceptá o rechazá el nuevo horario.'}
              </Notice>
            )}
            {esPaciente && activo && esPresencial && (
              <AvisoTurnoRespuesta
                turno={turno}
                ahoraServidorMs={now}
                busy={busy}
                onResponder={(r) => void responderAsistencia(r)}
              />
            )}
            {textoAviso ? (
              <Card>
                <Body>{textoAviso}</Body>
              </Card>
            ) : null}

            {puedeAceptarOConfirmar && (
              <Action
                title={pideAceptacion ? 'Aceptar nuevo horario' : 'Confirmar este turno'}
                disabled={busy}
                onPress={() =>
                  Alert.alert(
                    pideAceptacion ? 'Aceptar nuevo horario' : 'Confirmar este turno',
                    pideAceptacion
                      ? 'Secretaría cambió tu turno a este horario. ¿Estás de acuerdo? Si no, rechazalo con «Rechazar nuevo horario».'
                      : 'Esto confirma la reserva en la agenda. Después, cerca del día, te pediremos confirmar que vas a asistir. Si no podés venir, contactá a secretaría para cancelar.',
                    [
                      { text: 'Volver', style: 'cancel' },
                      {
                        text: pideAceptacion ? 'Sí, acepto el horario' : 'Sí, confirmo el turno',
                        onPress: () => void confirmarTurno(),
                      },
                    ]
                  )
                }
              />
            )}

            {activo && user?.rol === 'paciente' && esEstudio && !pideAceptacion && (
              <Card>
                <Body>
                  Este turno de estudio lo gestiona secretaría. Si necesitás cambiarlo, contactalos
                  (presencial o por teléfono).
                </Body>
              </Card>
            )}

            {activo &&
              esPaciente &&
              // Con aviso (M07c) la asistencia se responde solo con «Sí, asistiré» / «No asistiré».
              tipoAvisoTurno === null &&
              turno.estado === 'CONFIRMADO' &&
              !anuncio?.anunciado &&
              !turno.asistencia_confirmada_en && (
                <Action
                  title="Voy a asistir"
                  disabled={busy}
                  onPress={() =>
                    Alert.alert(
                      'Confirmar asistencia',
                      '¿Confirmás que vas a venir a este turno? (No es el anuncio de llegada: eso es «Estoy en sala» el día del turno.)',
                      [
                        { text: 'Volver', style: 'cancel' },
                        { text: 'Sí, voy a asistir', onPress: () => void confirmarAsistencia() },
                      ]
                    )
                  }
                />
              )}

            {esPaciente &&
            avisoLlegada &&
            resultadoLlegadaVisible(avisoLlegada, contexto, nowTelefono + desfaseRecep, [turno], recepcionHoy) ? (
              <Notice tone="success" title={avisoLlegada.titulo}>
                {avisoLlegada.texto}
              </Notice>
            ) : null}
            {esPaciente && textoLlegadaTurno ? (
              <Notice tone={anuncio?.esperaLlamado ? 'success' : 'info'}>{textoLlegadaTurno}</Notice>
            ) : null}
            {puedeEstoyEnSala && (
              <Action title="Estoy en sala" disabled={busy} onPress={() => void estoyEnSala()} />
            )}

            {puedeReprogramar && (
              <Action
                title="Reprogramar"
                secondary
                disabled={busy}
                onPress={() =>
                  router.push({
                    pathname: '/reservar',
                    params: { reprogramar: String(id) },
                  })
                }
              />
            )}
            {textoPlazo ? <Small>{textoPlazo}</Small> : null}
            {mostrarAyudaCancel &&
              !esPresencial &&
              !puedeReprogramar &&
              !textoPlazo &&
              Boolean(turno?.motivo_bloqueo_reprogramar) && (
              <Card>
                <Body>{turno?.motivo_bloqueo_reprogramar}</Body>
              </Card>
            )}
            {mostrarAyudaCancel && (
              <Notice tone="neutral">
                {esPagadoApp
                  ? 'Tu consulta está abonada: no se cancela desde la app. Si no podés venir, comunicate con secretaría (presencial o por teléfono).'
                  : 'Si no podés venir, avisá a secretaría (presencial o por teléfono) para cancelar el turno y liberar el horario.'}
              </Notice>
            )}
            {puedeRechazarReprogramacion && (
              <Action
                title="Rechazar nuevo horario"
                secondary
                disabled={busy}
                onPress={() =>
                  Alert.alert(
                    'Rechazar nuevo horario',
                    '¿Rechazás el horario que propuso secretaría? El turno se cancela y el horario queda libre. Después podés pedir otro turno o contactar a secretaría.',
                    [
                      { text: 'Volver', style: 'cancel' },
                      {
                        text: 'Sí, rechazar',
                        style: 'destructive',
                        onPress: () =>
                          void run(async (misma) => {
                            await api(`/turnos/${id}/cancelar/`, 'POST', {
                              motivo: 'Paciente rechazó el horario reprogramado desde la app',
                            });
                            if (!misma()) return 'skip-refresh';
                            Alert.alert(
                              'Listo',
                              'Rechazaste el nuevo horario. El turno quedó cancelado.'
                            );
                            router.replace('/');
                          }, 'No se pudo rechazar el horario.'),
                      },
                    ]
                  )
                }
              />
            )}
            {activo && user?.rol === 'medico' && (
              <Card>
                <Body>Para cancelar o cambiar de día, pedile a secretaría.</Body>
              </Card>
            )}
          </>
        )
      )}
      <Action
        title={user?.rol === 'medico' ? 'Ir a mi agenda' : 'Ir a mis turnos'}
        variant="ghost"
        disabled={busy}
        onPress={() => router.replace('/turnos')}
      />
    </Page>
  );
}
