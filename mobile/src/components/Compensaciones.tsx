/**
 * TURNOS-M09b: turnos pagados que el profesional canceló. El paciente elige reubicar o
 * pedir la devolución; el médico o la secretaría confirma la que ya transfirió.
 */
import React, { useCallback, useRef, useState } from 'react';
import { Alert, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { api } from '../lib/api';
import { fechaHoraArg, horaArg, mensajeSeguro } from '../lib/reservaCbu';
import { Compensacion, estadoCompensacion, etiquetaPeriodo, hoyArg, moverFecha, pesosFirmados } from '../lib/finanzas';
import { Action, Body, Card, ErrorText, Field, Notice, SectionLabel, Small } from './ui';

type Slot = { horario_id: number; inicio: string };

function useLista(ruta: string, contexto: string) {
  const [dato, setDato] = useState<{ de: string; filas: Compensacion[] } | null>(null);
  const [error, setError] = useState('');
  const pedido = useRef(0);
  const cargar = useCallback(async () => {
    const n = ++pedido.current;
    try {
      const r = await api<{ compensaciones: Compensacion[] }>(ruta);
      if (n === pedido.current) {
        setDato({ de: contexto, filas: r.compensaciones });
        setError('');
      }
    } catch (e) {
      const m = mensajeSeguro(e, 'cargar');
      // Servidor sin este servicio: no hay nada que mostrar.
      if (n === pedido.current && !m.noEncontrada) setError(m.mensaje);
    }
  }, [ruta, contexto]);
  useFocusEffect(
    useCallback(() => {
      void cargar();
      return () => {
        pedido.current++;
      };
    }, [cargar])
  );
  // Nunca se muestran filas de otra sesión o clínica.
  return { filas: dato?.de === contexto ? dato.filas : [], error, setError, cargar };
}

export function CompensacionesPaciente({ contexto }: { contexto: string }) {
  const { filas, error, setError, cargar } = useLista('/compensaciones/', contexto);
  const [abierta, setAbierta] = useState<number | null>(null);
  const [fecha, setFecha] = useState('');
  const [slots, setSlots] = useState<Slot[] | null>(null);
  const [enviando, setEnviando] = useState(false);
  const lock = useRef(false);

  const enviar = async (ruta: string, body: unknown) => {
    if (lock.current) return;
    lock.current = true;
    setEnviando(true);
    setError('');
    try {
      await api(ruta, 'POST', body);
      setAbierta(null);
      await cargar();
    } catch (e) {
      setError(mensajeSeguro(e).mensaje);
    } finally {
      lock.current = false;
      setEnviando(false);
    }
  };

  const verDia = async (id: number, dia: string) => {
    setFecha(dia);
    setSlots(null);
    setError('');
    try {
      const r = await api<{ slots: Slot[] }>(`/compensaciones/${id}/horarios/?fecha=${dia}`);
      setSlots(r.slots);
    } catch (e) {
      setError(mensajeSeguro(e, 'cargar').mensaje);
    }
  };

  const confirmar = (titulo: string, cuerpo: string, accion: () => void) =>
    Alert.alert(titulo, cuerpo, [{ text: 'Volver', style: 'cancel' }, { text: 'Confirmar', onPress: accion }]);

  if (!filas.length && !error) return null;
  return (
    <>
      <SectionLabel>Turnos cancelados por el profesional</SectionLabel>
      <ErrorText text={error} />
      {filas.map((c) => (
        <Card key={c.id} tone={c.puede_elegir ? 'alive' : 'past'}>
          <Body>{`${c.medico_nombre} · ${fechaHoraArg(c.turno_cancelado_inicio)}`}</Body>
          <Small>{`Pagado: ${pesosFirmados(c.importe)} · ${estadoCompensacion(c)}`}</Small>
          {c.turno_nuevo ? <Small>{`Nuevo turno: ${fechaHoraArg(c.turno_nuevo.inicio)}`}</Small> : null}
          {c.puede_elegir ? (
            <View style={{ gap: 8 }}>
              <Action
                title="Elegir otro horario"
                disabled={enviando}
                onPress={() => {
                  setAbierta(c.id);
                  void verDia(c.id, hoyArg());
                }}
              />
              <Action
                title="Pedir la devolución"
                secondary
                disabled={enviando}
                onPress={() =>
                  confirmar(
                    'Pedir la devolución',
                    'El profesional te transfiere el importe. Después de pedirla ya no podés elegir otro horario.',
                    () => void enviar(`/compensaciones/${c.id}/devolucion/`, {})
                  )
                }
              />
            </View>
          ) : null}
          {abierta === c.id && c.puede_elegir ? (
            <View style={{ gap: 8 }}>
              <View style={{ flexDirection: 'row', gap: 8 }}>
                <Action title="‹ Antes" variant="ghost" disabled={fecha <= hoyArg()} onPress={() => void verDia(c.id, moverFecha(fecha, 'DIA', -1))} />
                <Body>{etiquetaPeriodo(fecha, 'DIA')}</Body>
                <Action title="Después ›" variant="ghost" onPress={() => void verDia(c.id, moverFecha(fecha, 'DIA', 1))} />
              </View>
              {slots && !slots.length ? <Small>No hay horarios libres ese día.</Small> : null}
              {(slots ?? []).map((s) => (
                <Action
                  key={`${s.horario_id}-${s.inicio}`}
                  title={horaArg(s.inicio)}
                  secondary
                  disabled={enviando}
                  onPress={() =>
                    confirmar('Reubicar el turno', fechaHoraArg(s.inicio), () =>
                      void enviar(`/compensaciones/${c.id}/reubicar/`, { horario_id: s.horario_id, inicio: s.inicio })
                    )
                  }
                />
              ))}
            </View>
          ) : null}
        </Card>
      ))}
    </>
  );
}

export function CompensacionesVerificador({ contexto }: { contexto: string }) {
  const { filas, error, setError, cargar } = useLista('/compensaciones/verificacion/', contexto);
  const [referencias, setReferencias] = useState<Record<number, string>>({});
  const [aviso, setAviso] = useState('');
  const [enviando, setEnviando] = useState(false);
  const lock = useRef(false);

  const confirmar = async (c: Compensacion) => {
    if (lock.current) return;
    lock.current = true;
    setEnviando(true);
    setError('');
    setAviso('');
    try {
      await api(`/compensaciones/${c.id}/confirmar-devolucion/`, 'POST', { referencia: referencias[c.id] ?? '' });
      setAviso('Devolución registrada.');
      await cargar();
    } catch (e) {
      setError(mensajeSeguro(e).mensaje);
    } finally {
      lock.current = false;
      setEnviando(false);
    }
  };

  if (!filas.length && !error) return aviso ? <Notice tone="success">{aviso}</Notice> : null;
  return (
    <>
      <SectionLabel>Devoluciones</SectionLabel>
      <ErrorText text={error} />
      {aviso ? <Notice tone="success">{aviso}</Notice> : null}
      {filas.map((c) => (
        <Card key={c.id}>
          <Body>{c.paciente ?? 'Paciente'}</Body>
          <Small>{`${c.medico_nombre} · ${fechaHoraArg(c.turno_cancelado_inicio)} · ${pesosFirmados(c.importe)}`}</Small>
          {c.puede_confirmar ? (
            <View style={{ gap: 8 }}>
              <Field
                label="Referencia de la transferencia realizada"
                value={referencias[c.id] ?? ''}
                onChangeText={(v) => setReferencias((r) => ({ ...r, [c.id]: v }))}
                autoCapitalize="characters"
                maxLength={80}
                hint="Transferí desde tu banco y después registrala acá. La app no mueve dinero."
              />
              <Action
                title="Confirmar devolución"
                disabled={enviando || !(referencias[c.id] ?? '').trim()}
                onPress={() =>
                  Alert.alert('Confirmar devolución', `¿Ya transferiste ${pesosFirmados(c.importe)}?`, [
                    { text: 'Volver', style: 'cancel' },
                    { text: 'Sí, confirmar', onPress: () => void confirmar(c) },
                  ])
                }
              />
            </View>
          ) : (
            <Small>El paciente todavía no eligió.</Small>
          )}
        </Card>
      ))}
    </>
  );
}
