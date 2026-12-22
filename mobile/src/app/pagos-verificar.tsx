import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Image, Pressable, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { useSession } from '../lib/session';
import { CompensacionesVerificador } from '../components/Compensaciones';
import { api, apiImagen } from '../lib/api';
import { useLiveRefresh } from '../lib/useLiveRefresh';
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
  Page,
  Pill,
  SectionLabel,
  Small,
  Title,
} from '../components/ui';
import {
  accionesPermitidas,
  AccionVerificacion,
  claveContexto,
  cuerpoAccion,
  etiquetaMedico,
  fechaHoraArg,
  importeArs,
  INTERVALO_SYNC_MS,
  mensajeSeguro,
  mismaRevision,
  motivoValido,
  MSG_MOTIVO,
  MSG_REFERENCIA,
  MSG_REVISION_CAMBIO,
  normalizarReferencia,
  puedeConfirmar,
  ReservaVerificacionCbu,
  RevisionCbu,
  revisionDe,
  revisionVigente,
} from '../lib/reservaCbu';

type Lista = { fecha_servidor: string; reservas: ReservaVerificacionCbu[] };

const ESTADO: Record<string, { label: string; tone: 'info' | 'warn' }> = {
  EN_REVISION: { label: 'Comprobante en revisión', tone: 'info' },
  CORRECCION: { label: 'Esperando corrección', tone: 'warn' },
};

/**
 * TURNOS-M06: bandeja de transferencias para el médico dueño y la secretaría
 * asignada. El servidor filtra por titularidad, asignación y sede; la app no
 * calcula totales ni guarda comprobantes.
 */
export default function PagosVerificar() {
  const { user, clinic } = useSession();
  const contexto = claveContexto(clinic?.code, user);
  const habilitado = user?.puede_verificar_transferencias === true;

  const [reservas, setReservas] = useState<ReservaVerificacionCbu[] | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState('');
  const [aviso, setAviso] = useState('');
  const [abierta, setAbierta] = useState<number | null>(null);
  const [accion, setAccion] = useState<AccionVerificacion | null>(null);
  const [imagen, setImagen] = useState<string | null>(null);
  const [cargandoImagen, setCargandoImagen] = useState(false);
  const [motivo, setMotivo] = useState('');
  const [referencia, setReferencia] = useState('');
  const [acreditada, setAcreditada] = useState(false);
  const [confirmo, setConfirmo] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const lock = useRef(false);
  const pedido = useRef(0);
  const pedidoImagen = useRef(0);
  // TURNOS-M06b: lo que se está revisando (id + estado + versión del comprobante). La
  // imagen y el formulario valen SOLO para esa revisión; la acción la envía explícita.
  const [revision, setRevision] = useState<RevisionCbu | null>(null);
  const revisionRef = useRef<RevisionCbu | null>(null);
  const contextoRef = useRef(contexto);
  useEffect(() => {
    contextoRef.current = contexto;
  }, [contexto]);

  const fijarRevision = useCallback((rev: RevisionCbu | null) => {
    revisionRef.current = rev;
    setRevision(rev);
  }, []);

  const limpiarDetalle = useCallback(() => {
    pedidoImagen.current++; // descarta descargas en vuelo
    setAccion(null);
    setImagen(null);
    setCargandoImagen(false);
    setMotivo('');
    setReferencia('');
    setAcreditada(false);
    setConfirmo(false);
  }, []);

  /** Cierra el detalle y borra todo dato privado de la revisión (imagen y formulario). */
  const cerrarRevision = useCallback(() => {
    limpiarDetalle();
    fijarRevision(null);
    setAbierta(null);
  }, [limpiarDetalle, fijarRevision]);

  const [contextoPrevio, setContextoPrevio] = useState(contexto);
  if (contextoPrevio !== contexto) {
    setContextoPrevio(contexto);
    // Otra sesión/clínica: nada de la cola ni del comprobante anterior queda visible
    // (una descarga en vuelo se rechaza en `apiImagen` porque cambió el token).
    setReservas(null);
    setAbierta(null);
    setAccion(null);
    setImagen(null);
    setRevision(null);
    setMotivo('');
    setReferencia('');
    setAcreditada(false);
    setConfirmo(false);
  }
  useEffect(() => {
    // Refs fuera del render: invalida descargas y revisión del contexto anterior.
    pedido.current++;
    pedidoImagen.current++;
    revisionRef.current = null;
  }, [contexto]);

  const refrescar = useCallback(
    async (opts?: { silencioso?: boolean }) => {
      if (!contexto || !habilitado) {
        setCargando(false);
        return;
      }
      const n = ++pedido.current;
      if (!opts?.silencioso) {
        setCargando(true);
        setError('');
      }
      try {
        const data = await api<Lista>('/reservas-cbu/verificacion/');
        if (n !== pedido.current || contextoRef.current !== contexto) return;
        setReservas(data.reservas);
        const rev = revisionRef.current;
        if (rev && !revisionVigente(rev, data.reservas)) {
          // Llegó otra versión, cambió el estado o ya no está: nada de lo visto vale.
          cerrarRevision();
          setAviso('');
          setError(MSG_REVISION_CAMBIO);
        } else if (!rev) {
          setAbierta((actual) => (actual && data.reservas.some((r) => r.id === actual) ? actual : null));
        }
      } catch (e) {
        if (n !== pedido.current) return;
        const m = mensajeSeguro(e, 'cargar');
        if (m.sesion || m.sinAcceso) {
          // Acceso revocado o sesión cambiada: se borran la cola y el comprobante.
          cerrarRevision();
          setReservas(null);
          setError(m.mensaje);
          return;
        }
        if (!opts?.silencioso) setError(m.mensaje);
      } finally {
        if (n === pedido.current && !opts?.silencioso) setCargando(false);
      }
    },
    [contexto, habilitado, cerrarRevision]
  );

  useFocusEffect(
    useCallback(() => {
      void refrescar();
      return () => {
        pedido.current++;
        pedidoImagen.current++;
        revisionRef.current = null;
        setRevision(null);
        setAbierta(null);
        setAccion(null);
        setImagen(null); // el comprobante no queda en memoria al salir
      };
    }, [refrescar])
  );

  // También con el formulario abierto: si entra otra versión, la revisión se invalida.
  useLiveRefresh(() => refrescar({ silencioso: true }), {
    enabled: habilitado && !enviando,
    intervalMs: INTERVALO_SYNC_MS,
  });

  const lista = reservas ?? [];
  const actual = lista.find((r) => r.id === abierta) ?? null;
  const varios = new Set(lista.map((r) => r.medico_id)).size > 1;

  const abrir = (r: ReservaVerificacionCbu) => {
    limpiarDetalle();
    setAviso('');
    setError('');
    if (abierta === r.id) {
      fijarRevision(null);
      setAbierta(null);
      return;
    }
    fijarRevision(revisionDe(r));
    setAbierta(r.id);
  };

  const verComprobante = async () => {
    const rev = revisionRef.current;
    const ctx = contextoRef.current;
    if (!rev) {
      setError(MSG_REVISION_CAMBIO);
      return;
    }
    const n = ++pedidoImagen.current;
    setCargandoImagen(true);
    setError('');
    try {
      // Siempre la versión revisada, nunca "la última" implícita.
      const res = await apiImagen(`/reservas-cbu/${rev.id}/comprobante/?version=${rev.version}`);
      if (n === pedidoImagen.current && ctx === contextoRef.current && mismaRevision(rev, revisionRef.current)) {
        setImagen(res.dataUri);
      }
    } catch (e) {
      if (n !== pedidoImagen.current) return;
      const m = mensajeSeguro(e, 'ver');
      setError(m.mensaje);
      if (m.noEncontrada || m.sinAcceso) {
        cerrarRevision();
        void refrescar({ silencioso: true });
      }
    } finally {
      if (n === pedidoImagen.current) setCargandoImagen(false);
    }
  };

  const ejecutar = async (rev: RevisionCbu, tipo: AccionVerificacion) => {
    if (lock.current) return; // doble clic
    const ctx = contextoRef.current;
    if (ctx !== contexto || !mismaRevision(rev, revisionRef.current)) {
      cerrarRevision();
      setError(MSG_REVISION_CAMBIO);
      return;
    }
    const body = cuerpoAccion(tipo, rev, { motivo, referencia });
    if (!body) {
      setError(tipo === 'confirmar' ? MSG_REFERENCIA : MSG_MOTIVO);
      return;
    }
    lock.current = true;
    setEnviando(true);
    setError('');
    try {
      const ruta = tipo === 'confirmar' ? 'confirmar' : tipo === 'corregir' ? 'corregir' : 'descartar';
      await api(`/reservas-cbu/${rev.id}/${ruta}/`, 'POST', body);
      if (ctx !== contextoRef.current) return;
      setAviso(
        tipo === 'confirmar'
          ? 'Transferencia confirmada. El turno quedó confirmado para el paciente.'
          : tipo === 'corregir'
            ? 'Pedimos un nuevo comprobante. El horario sigue retenido.'
            : 'Reserva descartada. El horario se liberó.'
      );
      cerrarRevision();
    } catch (e) {
      if (ctx !== contextoRef.current) return;
      const m = mensajeSeguro(e);
      setError(m.mensaje);
      // 409 (p. ej. versión obsoleta) / 404 / 403: se cierra y se pide revisar de nuevo.
      if (m.conflicto || m.noEncontrada || m.sinAcceso || m.sesion) cerrarRevision();
    } finally {
      lock.current = false;
      setEnviando(false);
      if (ctx === contextoRef.current) void refrescar({ silencioso: true });
    }
  };

  const pedirConfirmacion = (tipo: AccionVerificacion) => {
    const rev = revisionRef.current;
    if (!rev) {
      setError(MSG_REVISION_CAMBIO);
      return;
    }
    if (tipo === 'confirmar' && !puedeConfirmar({ acreditada, referencia, confirmoExplicito: confirmo })) {
      setError(normalizarReferencia(referencia) ? 'Marcá las dos verificaciones para confirmar.' : MSG_REFERENCIA);
      return;
    }
    if (tipo !== 'confirmar' && !motivoValido(motivo)) {
      setError(MSG_MOTIVO);
      return;
    }
    const ctx = contextoRef.current;
    const textos: Record<AccionVerificacion, [string, string, string]> = {
      confirmar: ['Confirmar transferencia', `Se confirma el turno del paciente con esta referencia bancaria (comprobante ${rev.version}).`, 'Confirmar'],
      corregir: ['Pedir corrección', 'El paciente va a ver el motivo y podrá enviar otro comprobante. El horario sigue retenido.', 'Pedir corrección'],
      descartar: ['Descartar reserva', 'Se libera el horario y el paciente verá el motivo. Esta acción no se puede deshacer.', 'Descartar'],
    };
    const [titulo, cuerpo, boton] = textos[tipo];
    Alert.alert(titulo, cuerpo, [
      { text: 'Cancelar', style: 'cancel' },
      {
        text: boton,
        style: tipo === 'descartar' ? 'destructive' : 'default',
        // Toque tardío en la alerta: si cambió el contexto o la revisión, no se envía nada.
        onPress: () => {
          if (ctx !== contextoRef.current || !mismaRevision(rev, revisionRef.current)) {
            cerrarRevision();
            setError(MSG_REVISION_CAMBIO);
            return;
          }
          void ejecutar(rev, tipo);
        },
      },
    ]);
  };

  if (!habilitado) {
    return (
      <Page>
        <Title>Transferencias</Title>
        <Notice tone="neutral" title="Sin acceso">
          Esta bandeja es para el profesional o la secretaría asignada.
        </Notice>
      </Page>
    );
  }

  return (
    <Page>
      <Title>Transferencias</Title>
      <Small>Reservas con comprobante para verificar. Confirmá solo después de ver la acreditación en el banco.</Small>
      <ErrorText text={error} />
      {aviso ? <Notice tone="success">{aviso}</Notice> : null}
      {cargando && reservas === null ? <Loading /> : null}
      <CompensacionesVerificador contexto={contexto} />
      {reservas !== null && !reservas.length && !error ? (
        <Card>
          <Body>No hay transferencias para revisar.</Body>
        </Card>
      ) : null}

      {lista.length ? <SectionLabel>Para revisar</SectionLabel> : null}
      {lista.map((r) => {
        const est = ESTADO[r.estado] ?? { label: r.estado, tone: 'info' as const };
        const medicoTxt = etiquetaMedico(r, varios);
        const abiertaEsta = abierta === r.id;
        // Sin revisión identificable (versión) no se ofrece ninguna decisión.
        const acciones = abiertaEsta && mismaRevision(revision, revisionDe(r)) ? accionesPermitidas(r) : [];
        return (
          <View key={r.id} style={{ gap: 8 }}>
            <Pressable accessibilityRole="button" accessibilityState={{ expanded: abiertaEsta }} onPress={() => abrir(r)}>
              <Card tone={abiertaEsta ? 'alive' : 'default'}>
                <View style={{ flexDirection: 'row', justifyContent: 'space-between', gap: 8, alignItems: 'center' }}>
                  <Text style={{ color: colors.ink, fontWeight: '800', fontSize: 16, flex: 1 }}>{r.paciente}</Text>
                  <Pill tone={est.tone} label={est.label} />
                </View>
                {medicoTxt ? <Small>{`Profesional: ${medicoTxt}`}</Small> : null}
                <Small>{`${fechaHoraArg(r.fecha_hora_inicio)}${r.sede ? ` · ${r.sede}` : ''}`}</Small>
                <Small>{`Monto: ${importeArs(r.importe)}`}</Small>
              </Card>
            </Pressable>
            {abiertaEsta && actual ? (
              <Card>
                <InfoRow label="Comprobantes recibidos" value={String(r.comprobantes)} />
                {r.motivo ? <InfoRow label="Último motivo" value={r.motivo} /> : null}
                {imagen ? (
                  <>
                    <Image
                      source={{ uri: imagen }}
                      resizeMode="contain"
                      accessibilityLabel="Comprobante de transferencia"
                      style={{ width: '100%', height: 360, borderRadius: 10, backgroundColor: '#edf2f5' }}
                    />
                    <Action title="Ocultar comprobante" variant="ghost" onPress={() => setImagen(null)} />
                  </>
                ) : r.comprobantes > 0 && revision ? (
                  <Action
                    title={cargandoImagen ? 'Abriendo…' : 'Ver comprobante'}
                    icon="🧾"
                    secondary
                    disabled={cargandoImagen}
                    onPress={() => void verComprobante()}
                  />
                ) : null}
                {revision && revision.version > 1 ? (
                  <Small>{`Comprobante ${revision.version} (el más reciente).`}</Small>
                ) : null}

                {!accionesPermitidas(r).length ? (
                  <Small>Esperando que el paciente envíe un nuevo comprobante. El horario sigue retenido.</Small>
                ) : null}
                {acciones.includes('descartar') && accion === null ? (
                  <View style={{ gap: 6 }}>
                    {acciones.includes('confirmar') ? (
                      <Action title="Confirmar transferencia" icon="✅" onPress={() => setAccion('confirmar')} />
                    ) : null}
                    {acciones.includes('corregir') ? (
                      <Action title="Pedir corrección" secondary onPress={() => setAccion('corregir')} />
                    ) : null}
                    <Action title="Descartar" variant="danger" onPress={() => setAccion('descartar')} />
                  </View>
                ) : null}

                {accion === 'confirmar' ? (
                  <View style={{ gap: 10 }}>
                    <Casilla
                      checked={acreditada}
                      label="Verifiqué en el banco que el importe está acreditado"
                      onPress={() => setAcreditada((v) => !v)}
                    />
                    <Field
                      label="Referencia bancaria de la transferencia"
                      value={referencia}
                      onChangeText={setReferencia}
                      autoCapitalize="characters"
                      autoCorrect={false}
                      maxLength={60}
                      hint="Número de operación o comprobante del banco (4 a 40 letras o números)."
                    />
                    <Casilla
                      checked={confirmo}
                      label="Confirmo que esta referencia corresponde a esta reserva"
                      onPress={() => setConfirmo((v) => !v)}
                    />
                    <Action
                      title={enviando ? 'Confirmando…' : 'Confirmar'}
                      disabled={enviando || !puedeConfirmar({ acreditada, referencia, confirmoExplicito: confirmo })}
                      onPress={() => pedirConfirmacion('confirmar')}
                    />
                    <Action title="Cancelar" variant="ghost" disabled={enviando} onPress={limpiarDetalle} />
                  </View>
                ) : null}

                {accion === 'corregir' || accion === 'descartar' ? (
                  <View style={{ gap: 10 }}>
                    <Field
                      label={accion === 'corregir' ? 'Qué tiene que corregir el paciente' : 'Motivo del descarte'}
                      value={motivo}
                      onChangeText={setMotivo}
                      multiline
                      maxLength={500}
                      hint="Entre 5 y 500 caracteres. El paciente va a ver este texto: no incluyas datos bancarios."
                    />
                    <Action
                      title={enviando ? 'Enviando…' : accion === 'corregir' ? 'Pedir corrección' : 'Descartar reserva'}
                      variant={accion === 'descartar' ? 'danger' : 'primary'}
                      disabled={enviando || !motivoValido(motivo)}
                      onPress={() => pedirConfirmacion(accion)}
                    />
                    <Action title="Cancelar" variant="ghost" disabled={enviando} onPress={limpiarDetalle} />
                  </View>
                ) : null}
              </Card>
            ) : null}
          </View>
        );
      })}

      <Action title="Actualizar" variant="ghost" disabled={cargando || enviando} onPress={() => void refrescar()} />
    </Page>
  );
}

function Casilla({ checked, label, onPress }: { checked: boolean; label: string; onPress: () => void }) {
  return (
    <Pressable
      accessibilityRole="checkbox"
      accessibilityState={{ checked }}
      accessibilityLabel={label}
      onPress={onPress}
      style={{ flexDirection: 'row', gap: 10, alignItems: 'center', paddingVertical: 4 }}
    >
      <View
        style={{
          width: 24,
          height: 24,
          borderRadius: 6,
          borderWidth: 2,
          borderColor: checked ? colors.primary : colors.muted,
          backgroundColor: checked ? colors.primary : '#fff',
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        {checked ? <Text style={{ color: '#fff', fontWeight: '800' }}>✓</Text> : null}
      </View>
      <Text style={{ flex: 1, color: colors.ink, fontSize: 15 }}>{label}</Text>
    </Pressable>
  );
}
