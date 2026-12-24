import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Image, Text, View } from 'react-native';
import { File } from 'expo-file-system';
import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { useSession } from '../lib/session';
import { api, apiUpload } from '../lib/api';
import { useLiveRefresh } from '../lib/useLiveRefresh';
import { Action, Body, Card, colors, ErrorText, InfoRow, Loading, Notice, Page, Small, Title } from '../components/ui';
import {
  ArchivoElegido,
  claveContexto,
  desfaseServidor,
  envioIncierto,
  fechaHoraArg,
  formatoRestante,
  importeArs,
  interpretarSelector,
  INTERVALO_SYNC_MS,
  mensajeSeguro,
  mostrarInstruccionesPago,
  MSG_COPIAR,
  MSG_ENVIO_INCIERTO,
  MSG_ENVIO_NO_LLEGO,
  MSG_PUSH_NO_GARANTIZADO,
  nombreGenerico,
  reconciliarEnvio,
  ReservaPacienteCbu,
  restanteMs,
  TIPOS_COMPROBANTE,
  validarDimensiones,
  vistaReserva,
} from '../lib/reservaCbu';

type Lista = { fecha_servidor: string; reservas: ReservaPacienteCbu[] };

function medirImagen(uri: string): Promise<{ ancho: number; alto: number }> {
  return new Promise((resolve) => {
    Image.getSize(
      uri,
      (ancho, alto) => resolve({ ancho, alto }),
      () => resolve({ ancho: 0, alto: 0 })
    );
  });
}

/**
 * TURNOS-M06: datos de transferencia (solo con el horario retenido) y envío del
 * comprobante. El archivo elegido vive solo en memoria de esta pantalla.
 */
export default function Transferencia() {
  const { id } = useLocalSearchParams<{ id?: string }>();
  const reservaId = /^\d{1,9}$/.test(String(id ?? '')) ? Number(id) : null;
  const { user, clinic } = useSession();
  const contexto = claveContexto(clinic?.code, user);

  const [reserva, setReserva] = useState<ReservaPacienteCbu | null>(null);
  const [desfase, setDesfase] = useState(0);
  const [cargando, setCargando] = useState(true);
  const [noEncontrada, setNoEncontrada] = useState(false);
  const [error, setError] = useState('');
  const [archivo, setArchivo] = useState<ArchivoElegido | null>(null);
  const [eligiendo, setEligiendo] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [ahora, setAhora] = useState(() => Date.now());
  // TURNOS-M06b: resultado del POST desconocido (red/timeout/5xx). Mientras tanto no se
  // muestran instrucciones de pago ni se sugiere transferir: se reconcilia con el servidor.
  const [envio, setEnvioState] = useState<'normal' | 'consultando' | 'reintentar'>('normal');
  const envioRef = useRef<'normal' | 'consultando' | 'reintentar'>('normal');
  const comprobantesAntes = useRef<number | null>(null);
  const lock = useRef(false);
  const pedido = useRef(0);
  // Se incrementa al cambiar usuario/clínica/reserva o salir de la pantalla: toda
  // respuesta, selector o alerta iniciada antes se descarta al volver.
  const vigencia = useRef(0);

  const setEnvio = useCallback((v: 'normal' | 'consultando' | 'reintentar') => {
    envioRef.current = v;
    setEnvioState(v);
  }, []);

  const [contextoPrevio, setContextoPrevio] = useState(`${contexto}|${reservaId ?? ''}`);
  if (contextoPrevio !== `${contexto}|${reservaId ?? ''}`) {
    setContextoPrevio(`${contexto}|${reservaId ?? ''}`);
    setReserva(null);
    setArchivo(null);
    setEnvioState('normal');
    setError('');
  }
  useEffect(() => {
    vigencia.current++;
    pedido.current++;
    envioRef.current = 'normal';
    comprobantesAntes.current = null;
  }, [contexto, reservaId]);

  const refrescar = useCallback(
    async (opts?: { silencioso?: boolean }) => {
      if (!reservaId || !contexto) return;
      if (lock.current) return; // con el POST en vuelo no se consulta (no pisa el resultado)
      const n = ++pedido.current;
      const v = vigencia.current;
      if (!opts?.silencioso) {
        setCargando(true);
        setError('');
      }
      try {
        const data = await api<Lista>('/reservas-cbu/');
        // Respuesta tardía: otra consulta, un envío iniciado después o cambio de contexto.
        if (n !== pedido.current || v !== vigencia.current || lock.current) return;
        const r = data.reservas.find((x) => x.id === reservaId) ?? null;
        setDesfase(desfaseServidor(data.fecha_servidor, Date.now()));
        setAhora(Date.now());
        setReserva(r);
        setNoEncontrada(!r);
        if (envioRef.current !== 'normal') {
          const resultado = reconciliarEnvio(r, comprobantesAntes.current);
          if (resultado === 'pendiente') {
            setEnvio('reintentar'); // no llegó: reintento del MISMO archivo, sin segundo pago
          } else {
            setEnvio('normal');
            setArchivo(null);
            setError('');
          }
        } else if (!r || !r.puede_cargar_comprobante) {
          setArchivo(null);
        }
      } catch (e) {
        if (n !== pedido.current || v !== vigencia.current) return;
        const m = mensajeSeguro(e, 'cargar');
        if (m.sesion || m.sinAcceso) {
          // Acceso revocado: no queda ningún dato de la reserva ni el archivo elegido.
          setReserva(null);
          setArchivo(null);
          setEnvio('normal');
          setError(m.mensaje);
          return;
        }
        if (m.noEncontrada) setNoEncontrada(true);
        if (!opts?.silencioso) setError(m.mensaje);
      } finally {
        if (n === pedido.current && !opts?.silencioso) setCargando(false);
      }
    },
    [reservaId, contexto, setEnvio]
  );

  useFocusEffect(
    useCallback(() => {
      void refrescar();
      return () => {
        pedido.current++;
        vigencia.current++;
      };
    }, [refrescar])
  );

  const vista = reserva ? vistaReserva(reserva, desfase, ahora) : null;
  const pendiente = vista?.estado === 'PENDIENTE_COMPROBANTE';
  const incierto = envio !== 'normal';

  // Sincronización en primer plano sin peticiones superpuestas; se detiene al salir.
  useLiveRefresh(() => refrescar({ silencioso: true }), {
    enabled: Boolean(vista?.enTramite) && !enviando,
    intervalMs: INTERVALO_SYNC_MS,
  });

  // Contador con la hora del servidor mientras el horario está retenido. Al vencer en
  // pantalla se retiran las instrucciones (la vista ya no las muestra) y se sincroniza
  // con el servidor; el archivo elegido se descarta al refrescar.
  const venceEn = pendiente ? reserva?.vence_en ?? null : null;
  useEffect(() => {
    if (!venceEn) return;
    const t = setInterval(() => {
      const ahoraTel = Date.now();
      setAhora(ahoraTel);
      if (restanteMs(venceEn, desfase, ahoraTel) <= 0) void refrescar({ silencioso: true });
    }, 1000);
    return () => clearInterval(t);
  }, [venceEn, desfase, refrescar]);

  const elegirArchivo = async () => {
    if (eligiendo || enviando) return;
    const v = vigencia.current;
    setEligiendo(true);
    setError('');
    try {
      const res = await File.pickFileAsync({ mimeTypes: [...TIPOS_COMPROBANTE] });
      if (v !== vigencia.current) return; // cambió usuario/clínica/reserva o se salió
      const r = interpretarSelector(res);
      if (r.tipo === 'cancelado') return;
      if (r.tipo === 'invalido') {
        setError(r.mensaje);
        return;
      }
      const { ancho, alto } = await medirImagen(r.archivo.uri);
      if (v !== vigencia.current) return;
      const problema = validarDimensiones(ancho, alto);
      if (problema) {
        setError(problema);
        return;
      }
      setArchivo(r.archivo);
    } catch {
      if (v === vigencia.current) setError('No se pudo abrir el selector de archivos. Intentá nuevamente.');
    } finally {
      if (v === vigencia.current) setEligiendo(false);
    }
  };

  const enviar = async (elegido: ArchivoElegido, v: number) => {
    if (lock.current || !reservaId || v !== vigencia.current) return;
    if (!vista?.puedeEnviarComprobante && envioRef.current === 'normal') return;
    lock.current = true;
    pedido.current++; // invalida toda consulta en vuelo: no puede pisar el resultado del envío
    if (envioRef.current === 'normal') comprobantesAntes.current = reserva?.comprobantes_cargados ?? null;
    setEnviando(true);
    setError('');
    let reconciliar = false;
    try {
      const form = new FormData();
      // React Native: parte de archivo por URI local, con nombre genérico (nunca el original).
      form.append('archivo', {
        uri: elegido.uri,
        name: nombreGenerico(elegido.tipo),
        type: elegido.tipo,
      } as unknown as Blob);
      const r = await apiUpload<ReservaPacienteCbu>(`/reservas-cbu/${reservaId}/comprobante/`, form);
      if (v !== vigencia.current) return;
      setArchivo(null);
      setEnvio('normal');
      setReserva(r);
      setDesfase(desfaseServidor(r.fecha_servidor, Date.now()));
    } catch (e) {
      if (v !== vigencia.current) return;
      if (envioIncierto(e)) {
        // Pudo haberse guardado: sin instrucciones de pago; se consulta el estado.
        setEnvio('consultando');
        reconciliar = true;
        return;
      }
      const m = mensajeSeguro(e, 'subir');
      setError(m.mensaje);
      if (m.sesion || m.sinAcceso) {
        setReserva(null);
        setArchivo(null);
        setEnvio('normal');
        return;
      }
      if (m.conflicto || m.noEncontrada) reconciliar = true;
    } finally {
      lock.current = false;
      setEnviando(false);
      if (reconciliar && v === vigencia.current) void refrescar({ silencioso: true });
    }
  };

  const confirmarEnvio = () => {
    if (!archivo || enviando) return;
    const elegido = archivo;
    const v = vigencia.current;
    Alert.alert(
      'Enviar comprobante',
      'Vamos a enviar la imagen elegida para que verifiquen tu transferencia. ¿Confirmás?',
      [
        { text: 'Cancelar', style: 'cancel' },
        // Toque tardío: si cambió el contexto o la reserva, no se envía nada.
        { text: 'Enviar', onPress: () => void enviar(elegido, v) },
      ]
    );
  };

  if (user?.rol !== 'paciente') {
    return (
      <Page>
        <Notice title="Solo para pacientes">Esta pantalla es para el paciente que hizo la reserva.</Notice>
      </Page>
    );
  }

  if (!reservaId || (noEncontrada && !cargando)) {
    return (
      <Page>
        <Title>Pago de la reserva</Title>
        <ErrorText text={error} />
        <Notice tone="neutral">No encontramos esa reserva.</Notice>
        <Action title="Ver mis pagos" onPress={() => router.replace('/mis-pagos')} />
      </Page>
    );
  }

  if (!reserva || !vista) {
    return (
      <Page>
        <Title>Pago de la reserva</Title>
        <ErrorText text={error} />
        {cargando ? <Loading /> : <Action title="Reintentar" onPress={() => void refrescar()} />}
      </Page>
    );
  }

  const restante = restanteMs(reserva.vence_en, desfase, ahora);

  return (
    <Page>
      <Title>Pago de la reserva</Title>
      {!incierto ? (
        <Notice tone={vista.tono} title={vista.titulo}>
          {vista.descripcion}
        </Notice>
      ) : null}
      {reserva.motivo && (vista.estado === 'CORRECCION' || vista.estado === 'DESCARTADA') ? (
        <Card>
          <Text style={{ color: colors.ink, fontWeight: '700' }}>Motivo</Text>
          <Body>{reserva.motivo}</Body>
        </Card>
      ) : null}

      <Card tone={vista.enTramite ? 'alive' : 'past'}>
        <InfoRow label="Profesional" value={reserva.medico.nombre} />
        <InfoRow label="Especialidad" value={reserva.medico.especialidad} />
        <InfoRow label="Fecha y hora" value={`${fechaHoraArg(reserva.fecha_hora_inicio)} (hora de Argentina)`} />
        <InfoRow label="Total" value={importeArs(reserva.importe)} />
      </Card>

      {incierto ? (
        <Notice tone="warn" title={envio === 'consultando' ? 'Consultando tu envío' : 'Reintentá el envío'}>
          {envio === 'consultando' ? MSG_ENVIO_INCIERTO : MSG_ENVIO_NO_LLEGO}
        </Notice>
      ) : null}
      {incierto ? (
        <Card>
          <Action
            title={cargando ? 'Consultando…' : 'Consultar estado'}
            icon="🔄"
            secondary
            disabled={cargando || enviando}
            onPress={() => void refrescar()}
          />
          {archivo ? (
            <Action
              title={enviando ? 'Enviando…' : 'Reintentar envío del mismo comprobante'}
              icon="📤"
              disabled={enviando}
              onPress={confirmarEnvio}
            />
          ) : null}
        </Card>
      ) : null}

      {mostrarInstruccionesPago(vista, incierto) && reserva.transferencia ? (
        <Card>
          <Text accessibilityRole="header" style={{ color: colors.ink, fontWeight: '800', fontSize: 16 }}>
            Transferí el total a esta cuenta
          </Text>
          <Text style={{ color: colors.muted, fontSize: 13 }}>CBU</Text>
          <Text selectable style={{ color: colors.ink, fontSize: 18, fontWeight: '700', letterSpacing: 0.5 }}>
            {reserva.transferencia.cbu}
          </Text>
          <Text style={{ color: colors.muted, fontSize: 13 }}>Titular</Text>
          <Text selectable style={{ color: colors.ink, fontSize: 16, fontWeight: '600' }}>
            {reserva.transferencia.titular}
          </Text>
          <Text style={{ color: colors.muted, fontSize: 13 }}>Importe total</Text>
          <Text selectable style={{ color: colors.ink, fontSize: 18, fontWeight: '800' }}>
            {importeArs(reserva.transferencia.importe)}
          </Text>
          <Small>{MSG_COPIAR}</Small>
          <View style={{ backgroundColor: colors.warnSoft, borderRadius: 10, padding: 10, gap: 2 }}>
            <Text style={{ color: colors.warn, fontWeight: '800' }}>{`Quedan ${formatoRestante(restante)}`}</Text>
            <Small>{`Enviá el comprobante antes de: ${fechaHoraArg(reserva.vence_en)} (hora de Argentina).`}</Small>
          </View>
        </Card>
      ) : null}

      {vista.puedeEnviarComprobante && !incierto ? (
        <Card>
          <Text style={{ color: colors.ink, fontWeight: '800', fontSize: 16 }}>
            {vista.estado === 'CORRECCION' ? 'Enviar un nuevo comprobante' : 'Enviar comprobante'}
          </Text>
          <Small>Imagen JPG o PNG de hasta 8 MB (no PDF). Elegí la captura o foto del comprobante.</Small>
          {archivo ? (
            <>
              <Image
                source={{ uri: archivo.uri }}
                resizeMode="contain"
                accessibilityLabel="Vista previa del comprobante elegido"
                style={{ width: '100%', height: 260, borderRadius: 10, backgroundColor: '#edf2f5' }}
              />
              <Action
                title={enviando ? 'Enviando…' : 'Enviar comprobante'}
                icon="📤"
                disabled={enviando}
                onPress={confirmarEnvio}
              />
              <Action title="Elegir otra imagen" variant="ghost" disabled={enviando} onPress={() => void elegirArchivo()} />
            </>
          ) : (
            <Action
              title={eligiendo ? 'Abriendo…' : 'Elegir imagen del comprobante'}
              icon="📎"
              secondary
              disabled={eligiendo || enviando}
              onPress={() => void elegirArchivo()}
            />
          )}
        </Card>
      ) : null}

      <ErrorText text={error} />

      {vista.turnoVigenteId ? (
        <Action
          title="Ver mi turno"
          icon="🗓️"
          onPress={() => router.push({ pathname: '/turno/[id]', params: { id: String(vista.turnoVigenteId) } })}
        />
      ) : null}
      {vista.estado === 'CONFIRMADA' && !vista.turnoVigenteId ? (
        <Small>El turno de esta reserva ya no está vigente. Revisá «Mis turnos».</Small>
      ) : null}
      {vista.volverAgenda ? (
        <Action title="Elegir otro horario" icon="📅" onPress={() => router.replace('/reserva-online')} />
      ) : null}
      {vista.enTramite ? <Small>{MSG_PUSH_NO_GARANTIZADO}</Small> : null}

      <Action title="Actualizar" variant="ghost" disabled={cargando || enviando} onPress={() => void refrescar()} />
      <Action title="Mis pagos" variant="ghost" disabled={enviando} onPress={() => router.replace('/mis-pagos')} />
    </Page>
  );
}
