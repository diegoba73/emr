import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { AppState, Pressable, Text, View } from 'react-native';
import { router, useFocusEffect } from 'expo-router';
import { useSession } from '../lib/session';
import { api } from '../lib/api';
import {
  Action,
  Body,
  Card,
  colors,
  ErrorText,
  InfoRow,
  Loading,
  Notice,
  OptionCard,
  Page,
  Pill,
  SectionLabel,
  Small,
  Steps,
  Title,
} from '../components/ui';
import { decisionReservaConsulta, MSG_SIN_URGENCIAS } from '../lib/turnoReserva';
import {
  aplicarPlazo,
  avisosPrecio,
  claveContexto,
  Consentimiento,
  consentimientoVigente,
  CotizacionCbu,
  crearControlPedidos,
  cotizacionVencida,
  desfaseServidor,
  esErrorPlazo,
  especialidadesEnTramite,
  etiquetaFecha,
  fechaHoraArg,
  fechaPermitida,
  fechasReserva,
  horaArg,
  hoyArgKey,
  importeArs,
  MedicoCbu,
  MedicosCbuRespuesta,
  medicoTrasErrorPlazo,
  mensajeSeguro,
  MSG_ACEPTAR_CONDICIONES,
  MSG_HORARIO_RETENIDO,
  MSG_PLAZO_ACTUALIZADO,
  MSG_RECOTIZAR,
  MSG_SOLO_TRANSFERENCIA,
  Ocupados,
  plazoCambio,
  plazoDeRespuesta,
  puedeRetener,
  ReservaPacienteCbu,
  SlotCbu,
  SlotsCbuRespuesta,
  textoPlazo,
} from '../lib/reservaCbu';

/** Cada cuánto se revisa si cambió la fecha en Argentina (con la hora del servidor). */
const INTERVALO_DIA_MS = 30000;

type Paso = 'profesional' | 'horario' | 'confirmar';
const PASOS: Paso[] = ['profesional', 'horario', 'confirmar'];

/**
 * TURNOS-M06: alta de consulta particular con transferencia al CBU del médico.
 * Nunca usa el POST directo de reserva: cotizar → aceptar condiciones → retener.
 */
export default function ReservaOnline() {
  const { user, clinic, refreshUser } = useSession();
  const contexto = claveContexto(clinic?.code, user);
  const decision = decisionReservaConsulta(user);

  // Indicadores de carga en vuelo: los maneja el control de pedidos (una respuesta
  // vieja o invalidada nunca deja la pantalla trabada ni cierra un pedido nuevo).
  const [ocupados, setOcupados] = useState<Ocupados>({ carga: true, slots: false, coti: false });
  const [ctl] = useState(() => crearControlPedidos(contexto, setOcupados, { carga: true }));
  const cargando = ocupados.carga;
  const cargandoSlots = ocupados.slots;
  const cotizando = ocupados.coti;
  const [error, setError] = useState('');
  const [aviso, setAviso] = useState('');
  const [noDisponible, setNoDisponible] = useState('');
  const [medicos, setMedicos] = useState<MedicoCbu[]>([]);
  const [reservas, setReservas] = useState<ReservaPacienteCbu[]>([]);
  const [desfase, setDesfase] = useState(0);
  const [paso, setPaso] = useState<Paso>('profesional');
  const [medico, setMedico] = useState<MedicoCbu | null>(null);
  const [fecha, setFecha] = useState('');
  const [slots, setSlots] = useState<SlotCbu[]>([]);
  const [slot, setSlot] = useState<SlotCbu | null>(null);
  const [cotizacion, setCotizacion] = useState<CotizacionCbu | null>(null);
  const [consentimiento, setConsentimiento] = useState<Consentimiento | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [ahora, setAhora] = useState(() => Date.now());
  const lock = useRef(false);
  // Valores vigentes para los callbacks asíncronos (recarga al enfocar o al cambiar el día).
  // Se actualizan al fijar el valor (no en un efecto) para que no queden un render atrás.
  const medicoRef = useRef<MedicoCbu | null>(null);
  const fechaRef = useRef('');
  const desfaseRef = useRef(0);
  const diaRef = useRef('');
  const enfocadaRef = useRef(false);
  const cargarRef = useRef<() => Promise<void>>(async () => {});
  const fijarMedico = useCallback((m: MedicoCbu | null) => {
    medicoRef.current = m;
    setMedico(m);
    if (m) setMedicos((lista) => lista.map((x) => (x.id === m.id ? m : x)));
  }, []);
  const fijarFecha = useCallback((f: string) => {
    fechaRef.current = f;
    setFecha(f);
  }, []);

  /**
   * Descarta día, horarios, cotización y aceptación, y los pedidos en vuelo de esa
   * selección (con sus indicadores: nada queda inhabilitado esperando una respuesta vieja).
   */
  const invalidarSeleccion = useCallback(() => {
    ctl.nuevaSeleccion();
    fijarFecha('');
    setSlots([]);
    setSlot(null);
    setCotizacion(null);
    setConsentimiento(null);
  }, [ctl, fijarFecha]);

  /** Aplica el plazo vigente del servidor al médico elegido; invalida lo obsoleto. */
  const sincronizarMedico = useCallback(
    (fresco: MedicoCbu | null, hoy: string) => {
      const actual = medicoRef.current;
      if (!actual) return;
      if (!fresco) {
        invalidarSeleccion();
        medicoRef.current = null;
        setMedico(null);
        setPaso('profesional');
        setAviso('Este profesional ya no tiene turnos online disponibles. Elegí otro.');
        return;
      }
      const cambio = plazoCambio(actual, plazoDeRespuesta(fresco));
      fijarMedico(fresco);
      const dia = fechaRef.current;
      if (cambio || (dia && !fechaPermitida(fresco, dia, hoy))) {
        invalidarSeleccion();
        setPaso((p) => (p === 'profesional' ? p : 'horario'));
        setAviso(MSG_PLAZO_ACTUALIZADO);
      }
    },
    [invalidarSeleccion, fijarMedico]
  );

  // Cambio de clínica, usuario o rol: se descarta TODO lo cargado (nada de datos ajenos).
  const [contextoPrevio, setContextoPrevio] = useState(contexto);
  if (contextoPrevio !== contexto) {
    setContextoPrevio(contexto);
    setMedicos([]);
    setReservas([]);
    setMedico(null);
    setFecha('');
    setSlots([]);
    setSlot(null);
    setCotizacion(null);
    setConsentimiento(null);
    setError('');
    setAviso('');
    setPaso('profesional');
  }
  // Antes de que corra cualquier respuesta pendiente: los pedidos del contexto anterior
  // quedan descartados (y sus indicadores apagados).
  useLayoutEffect(() => {
    ctl.cambiarContexto(contexto);
    medicoRef.current = null;
    fechaRef.current = '';
    diaRef.current = '';
  }, [ctl, contexto]);

  const cargar = useCallback(async () => {
    const t = ctl.iniciar('carga');
    setError('');
    try {
      const perfil = await refreshUser();
      if (!ctl.vigente(t) || !perfil || decisionReservaConsulta(perfil).tipo !== 'cbu') return;
      const r = await api<MedicosCbuRespuesta>('/reservas-cbu/medicos/');
      if (!ctl.vigente(t)) return;
      // Hora del servidor (no la del teléfono) para "hoy" en Argentina.
      let desfaseNuevo = r.fecha_servidor ? desfaseServidor(r.fecha_servidor, Date.now()) : desfaseRef.current;
      setNoDisponible(r.disponible ? '' : r.mensaje || 'La reserva desde la app no está disponible en este momento.');
      const lista = r.disponible ? r.medicos : [];
      setMedicos(lista);
      let mias: ReservaPacienteCbu[] = [];
      try {
        const rm = await api<{ fecha_servidor: string; reservas: ReservaPacienteCbu[] }>('/reservas-cbu/');
        if (!r.fecha_servidor) desfaseNuevo = desfaseServidor(rm.fecha_servidor, Date.now());
        mias = rm.reservas;
      } catch {
        mias = [];
      }
      if (!ctl.vigente(t)) return;
      setReservas(mias);
      setDesfase(desfaseNuevo);
      desfaseRef.current = desfaseNuevo;
      setAhora(Date.now());
      const hoy = hoyArgKey(Date.now() + desfaseNuevo);
      diaRef.current = hoy;
      const elegido = medicoRef.current;
      // Si el paciente cambió de día o de médico mientras tanto, esta respuesta no toca
      // su selección nueva (los horarios de esa selección traen su propio plazo).
      if (elegido && ctl.mismaSeleccion(t)) sincronizarMedico(lista.find((m) => m.id === elegido.id) ?? null, hoy);
    } catch (e) {
      if (ctl.vigente(t)) setError(mensajeSeguro(e, 'cargar').mensaje);
    } finally {
      ctl.terminar(t);
    }
  }, [ctl, refreshUser, sincronizarMedico]);

  useEffect(() => {
    cargarRef.current = cargar;
  }, [cargar]);

  // Al volver de segundo plano (con esta pantalla enfocada): /me/, oferta y plazo vigentes.
  useEffect(() => {
    const sub = AppState.addEventListener('change', (estado) => {
      if (estado !== 'active' || !enfocadaRef.current || !diaRef.current) return;
      setAhora(Date.now());
      void cargarRef.current();
    });
    return () => sub.remove();
  }, []);

  // Cambio de fecha en Argentina (hora del servidor): se recalcula la fecha mínima.
  useEffect(() => {
    const id = setInterval(() => {
      if (!diaRef.current) return;
      const hoy = hoyArgKey(Date.now() + desfaseRef.current);
      if (hoy !== diaRef.current) {
        diaRef.current = hoy;
        void cargarRef.current();
      }
    }, INTERVALO_DIA_MS);
    return () => clearInterval(id);
  }, []);

  // Refrescar /me/ y la oferta al enfocar (sin pisar la selección en curso).
  useFocusEffect(
    useCallback(() => {
      enfocadaRef.current = true;
      if (contexto) void cargar();
      return () => {
        enfocadaRef.current = false;
      };
    }, [cargar, contexto])
  );

  // Reloj para la vigencia de la cotización.
  useEffect(() => {
    if (!cotizacion) return;
    const id = setInterval(() => setAhora(Date.now()), 1000);
    return () => clearInterval(id);
  }, [cotizacion]);

  const ocupadas = useMemo(
    () => especialidadesEnTramite(reservas, medicos, desfase, ahora),
    [reservas, medicos, desfase, ahora]
  );
  // Desde la primera fecha permitida por el servidor (nunca días previos).
  const fechas = useMemo(
    () => (medico ? fechasReserva(medico, hoyArgKey(ahora + desfase)) : []),
    // `ahora` se fija al cargar: la lista de días no salta mientras corre el reloj.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [medico, desfase]
  );

  const elegirMedico = (m: MedicoCbu) => {
    invalidarSeleccion();
    medicoRef.current = m;
    setMedico(m);
    setError('');
    setAviso('');
    setPaso('horario');
  };

  const cargarSlots = useCallback(
    async (m: MedicoCbu, f: string) => {
      const t = ctl.iniciar('slots');
      setSlots([]);
      setSlot(null);
      try {
        const r = await api<SlotsCbuRespuesta>(`/reservas-cbu/medicos/${m.id}/slots/?fecha=${encodeURIComponent(f)}`);
        if (!ctl.vigente(t)) return;
        const plazo = plazoDeRespuesta(r);
        if (plazoCambio(m, plazo)) {
          // Plazo desactualizado en la app: se aplica el del servidor y se invalida lo previo.
          fijarMedico(aplicarPlazo(m, plazo));
          setAviso(MSG_PLAZO_ACTUALIZADO);
          if (plazo && f < plazo.fechaMinima) {
            invalidarSeleccion();
            return;
          }
        }
        setSlots(r.slots);
      } catch (e) {
        if (ctl.vigente(t)) setError(mensajeSeguro(e, 'cargar').mensaje);
      } finally {
        ctl.terminar(t);
      }
    },
    [ctl, fijarMedico, invalidarSeleccion]
  );

  const elegirFecha = (f: string) => {
    if (!medico) return;
    // Otro día: lo que estuviera en vuelo (horarios o cotización) ya no corresponde.
    ctl.nuevaSeleccion();
    fijarFecha(f);
    setCotizacion(null);
    setConsentimiento(null);
    setError('');
    void cargarSlots(medico, f);
  };

  const cotizar = async (s: SlotCbu, motivoAviso = '') => {
    const t = ctl.iniciar('coti');
    setSlot(s);
    setCotizacion(null);
    setConsentimiento(null);
    setError('');
    setAviso(motivoAviso);
    try {
      const c = await api<CotizacionCbu>('/reservas-cbu/cotizar/', 'POST', { horario_id: s.horario_id, inicio: s.inicio });
      if (!ctl.vigente(t)) return;
      setCotizacion(c);
      setPaso('confirmar');
    } catch (e) {
      if (!ctl.vigente(t)) return;
      setSlot(null);
      if (esErrorPlazo(e)) {
        // Plazo vencido o ampliado: se descarta el día, se aplica el plazo del error (si
        // viene) y se recarga el vigente. El aviso no se borra al recargar.
        const fresco = medicoTrasErrorPlazo(medico, e);
        invalidarSeleccion();
        if (fresco && fresco !== medico) fijarMedico(fresco);
        setError('');
        setAviso(MSG_PLAZO_ACTUALIZADO);
        setPaso('horario');
        void cargar();
      } else {
        setError(mensajeSeguro(e).mensaje);
        if (medico && fecha) void cargarSlots(medico, fecha);
      }
    } finally {
      ctl.terminar(t);
    }
  };

  const volver = () => {
    setError('');
    setAviso('');
    if (paso === 'confirmar') {
      ctl.nuevaSeleccion();
      setCotizacion(null);
      setConsentimiento(null);
      setSlot(null);
      setPaso('horario');
      if (medico && fecha) void cargarSlots(medico, fecha);
    } else if (paso === 'horario') {
      invalidarSeleccion();
      medicoRef.current = null;
      setMedico(null);
      setPaso('profesional');
    } else {
      router.back();
    }
  };

  const alternarAceptacion = () => {
    if (!cotizacion) return;
    setConsentimiento((actual) =>
      consentimientoVigente(actual, cotizacion)
        ? null
        : { cotizacion: cotizacion.cotizacion, version: cotizacion.condiciones.version, hash: cotizacion.condiciones.hash }
    );
  };

  const retener = async () => {
    if (lock.current || !cotizacion || !slot) return;
    if (!consentimientoVigente(consentimiento, cotizacion)) {
      setError(MSG_ACEPTAR_CONDICIONES);
      return;
    }
    if (cotizacionVencida(cotizacion, desfase, ahora)) {
      void cotizar(slot, 'La cotización venció. Revisá los datos actualizados.');
      return;
    }
    lock.current = true;
    setEnviando(true);
    setError('');
    const sel = ctl.instantanea();
    try {
      // Revalidar el modo antes de reservar: si se apagó el piloto, no se envía nada.
      const perfil = await refreshUser();
      if (!ctl.mismaSeleccion(sel) || !perfil || decisionReservaConsulta(perfil).tipo !== 'cbu') return;
      const r = await api<ReservaPacienteCbu>('/reservas-cbu/retener/', 'POST', {
        cotizacion: cotizacion.cotizacion,
        acepta_condiciones: true,
        condiciones_version: cotizacion.condiciones.version,
      });
      // Retención hecha: se muestra aunque la pantalla haya cambiado, salvo otra sesión o clínica.
      if (ctl.instantanea().contexto !== sel.contexto) return;
      router.replace({ pathname: '/transferencia', params: { id: String(r.id) } });
    } catch (e) {
      const m = mensajeSeguro(e);
      if (ctl.instantanea().contexto !== sel.contexto) return;
      if (m.sesion) {
        setError(m.mensaje);
      } else if (!ctl.mismaSeleccion(sel)) {
        // La selección ya cambió (p. ej. recarga por cambio de día): no se pisa la nueva.
        setError(m.mensaje);
      } else if (esErrorPlazo(e)) {
        // Pasó la medianoche o el médico amplió su plazo: nada de lo elegido sigue valiendo.
        const fresco = medicoTrasErrorPlazo(medico, e);
        invalidarSeleccion();
        if (fresco && fresco !== medico) fijarMedico(fresco);
        setError('');
        setAviso(MSG_PLAZO_ACTUALIZADO);
        setPaso('horario');
        void cargar();
      } else if (/cotizaci|condiciones|precio|datos de pago/i.test(m.mensaje)) {
        // Cambió precio, destino o condiciones: recotizar y pedir nueva aceptación.
        void cotizar(slot, MSG_RECOTIZAR);
      } else {
        setError(m.mensaje);
        if (/horario|disponible|agenda/i.test(m.mensaje) && medico && fecha) {
          setCotizacion(null);
          setConsentimiento(null);
          setSlot(null);
          setPaso('horario');
          void cargarSlots(medico, fecha);
        }
      }
    } finally {
      lock.current = false;
      setEnviando(false);
    }
  };

  if (user?.rol !== 'paciente') {
    return (
      <Page>
        <Notice title="Solo para pacientes">La reserva de consultas online es para pacientes.</Notice>
      </Page>
    );
  }

  if (decision.tipo !== 'cbu') {
    // Servidor anterior, piloto apagado o servicio no listo: no se ofrece el alta con cobro.
    return (
      <Page>
        <Title>Reservar consulta online</Title>
        <Notice tone="neutral" title="No disponible">
          {decision.tipo === 'actual'
            ? 'La reserva con transferencia no está activa. Podés sacar turno como siempre.'
            : decision.mensaje}
        </Notice>
        {decision.tipo === 'actual' ? (
          <Action title="Sacar turno" onPress={() => router.replace('/reservar')} />
        ) : null}
        <Action title="Ver mis pagos" secondary onPress={() => router.replace('/mis-pagos')} />
      </Page>
    );
  }

  const conAceptacion = consentimientoVigente(consentimiento, cotizacion);
  const vencida = cotizacion ? cotizacionVencida(cotizacion, desfase, ahora) : false;
  const habilitado = puedeRetener({ cotizacion, consentimiento, desfaseMs: desfase, ahoraMs: ahora, enviando });

  return (
    <Page>
      <Title>Reservar consulta online</Title>
      <Steps steps={['Profesional', 'Día y horario', 'Confirmar']} current={PASOS.indexOf(paso)} />
      <Notice tone="warn" title="No es para urgencias">
        {MSG_SIN_URGENCIAS}
      </Notice>
      <ErrorText text={error} />
      {aviso ? <Notice tone="info">{aviso}</Notice> : null}

      {cargando && !medicos.length ? <Loading /> : null}

      {!cargando && noDisponible ? (
        <Notice tone="neutral" title="Reservas online">
          {noDisponible}
        </Notice>
      ) : null}

      {paso === 'profesional' && !noDisponible && !cargando ? (
        <>
          <SectionLabel>Elegí profesional</SectionLabel>
          {!medicos.length ? (
            <Card>
              <Body>No hay profesionales con turnos online por ahora.</Body>
            </Card>
          ) : null}
          {medicos.map((m) => {
            const ocupada = typeof m.especialidad_id === 'number' && ocupadas.has(m.especialidad_id);
            return (
              <OptionCard
                key={m.id}
                icon="🩺"
                title={m.nombre}
                description={
                  ocupada
                    ? 'Ya tenés una reserva en trámite en esta especialidad.'
                    : `${m.especialidad || 'Consulta'} · ${importeArs(m.importe)}`
                }
                selected={medico?.id === m.id}
                disabled={ocupada}
                onPress={() => elegirMedico(m)}
              />
            );
          })}
        </>
      ) : null}

      {paso === 'horario' && medico ? (
        <>
          <Card>
            <InfoRow label="Profesional" value={medico.nombre} />
            <InfoRow label="Especialidad" value={medico.especialidad} />
            {textoPlazo(medico) ? <Small>{textoPlazo(medico)}</Small> : null}
          </Card>
          <SectionLabel>Elegí el día</SectionLabel>
          {!fechas.length ? (
            <Card>
              <Body>Este profesional no tiene días online habilitados próximamente.</Body>
            </Card>
          ) : (
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
              {fechas.map((f) => (
                <Chip key={f} label={etiquetaFecha(f)} selected={fecha === f} onPress={() => elegirFecha(f)} />
              ))}
            </View>
          )}
          {fecha ? (
            <>
              <SectionLabel>Elegí el horario</SectionLabel>
              {cargandoSlots ? <Loading /> : null}
              {!cargandoSlots && !slots.length ? (
                <Card>
                  <Body>No quedan horarios libres ese día. Probá con otro día.</Body>
                </Card>
              ) : null}
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
                {slots.map((s) => (
                  <Chip
                    key={`${s.horario_id}-${s.inicio}`}
                    label={horaArg(s.inicio)}
                    selected={slot?.inicio === s.inicio}
                    disabled={cotizando}
                    onPress={() => void cotizar(s)}
                  />
                ))}
              </View>
              {cotizando ? <Loading /> : null}
            </>
          ) : null}
        </>
      ) : null}

      {paso === 'confirmar' && cotizacion && medico ? (
        <>
          <Card tone="alive">
            <InfoRow label="Profesional" value={medico.nombre} />
            <InfoRow label="Fecha y hora" value={`${fechaHoraArg(cotizacion.inicio)} (hora de Argentina)`} />
            <InfoRow label="Modalidad" value="Consulta particular" />
            <InfoRow label="Total a pagar" value={importeArs(cotizacion.importe)} />
            {avisosPrecio(cotizacion).map((t) => (
              <Small key={t}>{t}</Small>
            ))}
          </Card>
          <Notice tone="info" title="Pago solo por transferencia">
            {cotizacion.condiciones.aviso_piloto || MSG_SOLO_TRANSFERENCIA}
          </Notice>
          <Notice tone="neutral" title="Horario retenido, no confirmado">
            {`${MSG_HORARIO_RETENIDO} Tenés ${cotizacion.plazo_comprobante_horas} h para transferir y enviar el comprobante; los datos de la cuenta se muestran después de retener.`}
          </Notice>
          <Card>
            <Text accessibilityRole="header" style={{ color: colors.ink, fontWeight: '800', fontSize: 15 }}>
              {cotizacion.condiciones.titulo}
            </Text>
            {cotizacion.condiciones.clausulas.map((c) => (
              <Text key={c.numero} style={{ color: colors.ink, fontSize: 14, lineHeight: 20 }}>
                {`${c.numero}. ${c.texto}`}
              </Text>
            ))}
            <Small>{`Versión ${cotizacion.condiciones.version}`}</Small>
          </Card>
          <Pressable
            accessibilityRole="checkbox"
            accessibilityState={{ checked: conAceptacion }}
            accessibilityLabel="Leí y acepto las condiciones del servicio"
            onPress={alternarAceptacion}
            style={{ flexDirection: 'row', gap: 10, alignItems: 'center', paddingVertical: 8 }}
          >
            <View
              style={{
                width: 24,
                height: 24,
                borderRadius: 6,
                borderWidth: 2,
                borderColor: conAceptacion ? colors.primary : colors.muted,
                backgroundColor: conAceptacion ? colors.primary : '#fff',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              {conAceptacion ? <Text style={{ color: '#fff', fontWeight: '800' }}>✓</Text> : null}
            </View>
            <Text style={{ flex: 1, color: colors.ink, fontSize: 15 }}>Leí y acepto las condiciones del servicio</Text>
          </Pressable>
          {vencida ? <Pill tone="warn" label="La cotización venció: se va a actualizar al retener" /> : null}
          <Action
            title={enviando ? 'Reteniendo…' : 'Retener horario por 2 horas'}
            icon="⏳"
            disabled={!habilitado && !(vencida && conAceptacion && !enviando)}
            onPress={() => void retener()}
          />
        </>
      ) : null}

      <Action title="Volver" variant="ghost" disabled={enviando} onPress={volver} />
      <Action title="Mis pagos" variant="ghost" disabled={enviando} onPress={() => router.push('/mis-pagos')} />
    </Page>
  );
}

function Chip({
  label,
  selected,
  disabled,
  onPress,
}: {
  label: string;
  selected: boolean;
  disabled?: boolean;
  onPress: () => void;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected, disabled }}
      disabled={disabled}
      onPress={onPress}
      style={{
        paddingVertical: 10,
        paddingHorizontal: 14,
        borderRadius: 10,
        borderWidth: 1,
        borderColor: selected ? colors.primary : colors.border,
        backgroundColor: selected ? colors.primarySoft : '#fff',
        opacity: disabled ? 0.5 : 1,
      }}
    >
      <Text style={{ color: colors.ink, fontWeight: selected ? '800' : '600' }}>{label}</Text>
    </Pressable>
  );
}
