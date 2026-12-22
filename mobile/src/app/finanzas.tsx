/**
 * TURNOS-M09c/d: panel económico por profesional, cierres y garantía propia del médico.
 * Los permisos e importes los decide el servidor; la app solo los muestra.
 */
import React, { useCallback, useRef, useState } from 'react';
import { Alert, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { useSession } from '../lib/session';
import { api } from '../lib/api';
import { claveContexto, mensajeSeguro } from '../lib/reservaCbu';
import {
  Cierre,
  esFuturo,
  etiquetaPeriodo,
  hoyArg,
  importeTipeado,
  MedicoPanel,
  moverFecha,
  PeriodoTipo,
  pesosFirmados,
  RENGLONES,
  ResumenPanelData,
  Totales,
} from '../lib/finanzas';
import { Action, Body, Card, ErrorText, Field, InfoRow, Notice, OptionCard, Page, SectionLabel, Small, Title } from '../components/ui';

function Renglones({ totales }: { totales: Totales }) {
  return (
    <>
      {RENGLONES.map(([clave, etiqueta]) => (
        <InfoRow key={clave} label={etiqueta} value={pesosFirmados(totales[clave])} />
      ))}
    </>
  );
}

export default function Finanzas() {
  const { user, clinic } = useSession();
  const contexto = claveContexto(clinic?.code, user);
  // La clave descarta todo lo visto al cambiar de sesión o clínica.
  return <Panel key={contexto} habilitado={user?.puede_verificar_transferencias === true} medico={user?.rol === 'medico'} />;
}

function Panel({ habilitado, medico }: { habilitado: boolean; medico: boolean }) {
  const [medicos, setMedicos] = useState<MedicoPanel[] | null>(null);
  const [elegido, setElegido] = useState<number | null>(null);
  const [tipo, setTipo] = useState<PeriodoTipo>('DIA');
  const [fecha, setFecha] = useState(hoyArg());
  const [resumen, setResumen] = useState<ResumenPanelData | null>(null);
  const [cierres, setCierres] = useState<Cierre[]>([]);
  const [error, setError] = useState('');
  const [enviando, setEnviando] = useState(false);
  const pedido = useRef(0);
  const lock = useRef(false);

  const cargar = useCallback(async () => {
    if (!habilitado) return;
    const n = ++pedido.current;
    try {
      const lista = (await api<{ medicos: MedicoPanel[] }>('/finanzas/medicos/')).medicos;
      if (n !== pedido.current) return;
      setMedicos(lista);
      const id = lista.find((m) => m.medico_id === elegido)?.medico_id ?? lista[0]?.medico_id;
      if (!id) {
        setResumen(null);
        return;
      }
      const [r, c] = await Promise.all([
        api<ResumenPanelData>(`/finanzas/${id}/resumen/?tipo=${tipo}&fecha=${fecha}`),
        api<{ cierres: Cierre[] }>(`/finanzas/${id}/cierres/`),
      ]);
      if (n !== pedido.current) return;
      setElegido(id);
      setResumen(r);
      setCierres(c.cierres);
      setError('');
    } catch (e) {
      if (n !== pedido.current) return;
      setResumen(null);
      setError(mensajeSeguro(e, 'cargar').mensaje);
    }
  }, [habilitado, elegido, tipo, fecha]);

  useFocusEffect(
    useCallback(() => {
      void cargar();
      return () => {
        pedido.current++;
      };
    }, [cargar])
  );

  const cambiar = (accion: () => void) => {
    pedido.current++;
    setResumen(null);
    setError('');
    accion();
  };

  const cerrar = async (id: number, r: ResumenPanelData) => {
    if (lock.current) return;
    lock.current = true;
    setEnviando(true);
    try {
      await api(`/finanzas/${id}/cierres/`, 'POST', { tipo: r.tipo, fecha: r.desde, version: r.version });
      await cargar();
    } catch (e) {
      await cargar(); // si hubo movimientos nuevos, se revisa de nuevo antes de cerrar
      setError(mensajeSeguro(e).mensaje);
    } finally {
      lock.current = false;
      setEnviando(false);
    }
  };

  if (!habilitado) {
    return (
      <Page>
        <Title>Caja y cierres</Title>
        <Notice tone="neutral" title="Sin acceso">
          Esta pantalla es para el profesional o la secretaría autorizada.
        </Notice>
      </Page>
    );
  }

  const hoy = hoyArg();
  return (
    <Page>
      <Title>Caja y cierres</Title>
      <ErrorText text={error} />
      {medicos && !medicos.length ? (
        <Card>
          <Body>No tenés permiso para ver totales ni hacer cierres.</Body>
        </Card>
      ) : null}
      {medicos && medicos.length > 1
        ? medicos.map((m) => (
            <OptionCard key={m.medico_id} title={m.nombre} selected={m.medico_id === elegido} onPress={() => cambiar(() => setElegido(m.medico_id))} />
          ))
        : null}

      {medicos?.length ? (
        <>
          <View style={{ flexDirection: 'row', gap: 8 }}>
            <Action title="Día" variant={tipo === 'DIA' ? 'primary' : 'secondary'} onPress={() => cambiar(() => setTipo('DIA'))} />
            <Action title="Mes" variant={tipo === 'MES' ? 'primary' : 'secondary'} onPress={() => cambiar(() => setTipo('MES'))} />
          </View>
          <View style={{ flexDirection: 'row', gap: 8, alignItems: 'center' }}>
            <Action title="‹" variant="ghost" onPress={() => cambiar(() => setFecha((f) => moverFecha(f, tipo, -1)))} />
            <Body>{etiquetaPeriodo(fecha, tipo)}</Body>
            <Action title="›" variant="ghost" disabled={esFuturo(moverFecha(fecha, tipo, 1), tipo, hoy)} onPress={() => cambiar(() => setFecha((f) => moverFecha(f, tipo, 1)))} />
          </View>
        </>
      ) : null}

      {resumen ? (
        <Card>
          {resumen.cierre ? <Notice tone="success">Período cerrado.</Notice> : null}
          {resumen.cierre?.totales ? <Renglones totales={resumen.cierre.totales} /> : null}
          {!resumen.cierre && resumen.totales ? <Renglones totales={resumen.totales} /> : null}
          {!resumen.totales ? <Small>No tenés permiso para ver los importes.</Small> : null}
          {resumen.posteriores?.length ? (
            <>
              <SectionLabel>Después del cierre</SectionLabel>
              {resumen.posteriores.map((p) => (
                <Small key={p.id}>{`${p.fecha} · ${pesosFirmados(p.importe)} · ${p.motivo || 'Movimiento posterior'} · ${p.actor}`}</Small>
              ))}
              {resumen.totales ? <InfoRow label="Ingreso actualizado" value={pesosFirmados(resumen.totales.ingreso)} /> : null}
            </>
          ) : null}
          {resumen.puede_cerrar && elegido ? (
            <Action
              title={enviando ? 'Cerrando…' : 'Cerrar este período'}
              disabled={enviando}
              onPress={() =>
                Alert.alert('Cerrar período', 'El cierre no se puede modificar ni deshacer.', [
                  { text: 'Volver', style: 'cancel' },
                  { text: 'Cerrar', onPress: () => void cerrar(elegido, resumen) },
                ])
              }
            />
          ) : null}
        </Card>
      ) : null}

      {cierres.length ? (
        <>
          <SectionLabel>Cierres hechos</SectionLabel>
          {cierres.slice(0, 10).map((c) => (
            <Card key={c.id} tone="past">
              <Body>{`${c.tipo === 'DIA' ? 'Día' : 'Mes'} ${etiquetaPeriodo(c.desde, c.tipo)}`}</Body>
              {c.totales ? <Small>{`Ingreso: ${pesosFirmados(c.totales.ingreso)}`}</Small> : null}
            </Card>
          ))}
        </>
      ) : null}

      {medico ? <Garantia /> : null}
      <Action title="Actualizar" variant="ghost" onPress={() => void cargar()} />
    </Page>
  );
}

type Condicion = {
  consulta_habilitada: boolean;
  consulta_importe: string | null;
  estudio_habilitada: boolean;
  estudio_importe: string | null;
  version: number;
};

/** Garantía de asistencia (obra social) que define solo el médico. Visible con la caja encendida. */
function Garantia() {
  const [cond, setCond] = useState<Condicion | null>(null);
  const [consulta, setConsulta] = useState('');
  const [estudio, setEstudio] = useState('');
  const [aviso, setAviso] = useState('');
  const [error, setError] = useState('');
  const [enviando, setEnviando] = useState(false);

  const aplicar = (c: Condicion) => {
    setCond(c);
    setConsulta(c.consulta_habilitada ? (c.consulta_importe ?? '') : '');
    setEstudio(c.estudio_habilitada ? (c.estudio_importe ?? '') : '');
  };

  useFocusEffect(
    useCallback(() => {
      let vivo = true;
      void (async () => {
        try {
          if (!(await api<{ habilitada: boolean }>('/caja/estado/')).habilitada) return;
          const c = await api<Condicion>('/caja/garantia-config/');
          if (vivo) aplicar(c);
        } catch {
          // Sin caja en este servidor: no se ofrece.
        }
      })();
      return () => {
        vivo = false;
      };
    }, [])
  );

  if (!cond) return null;

  const guardar = async () => {
    const c = consulta.trim() ? importeTipeado(consulta) : null;
    const e = estudio.trim() ? importeTipeado(estudio) : null;
    setAviso('');
    setError('');
    if ((consulta.trim() && !c) || (estudio.trim() && !e)) {
      setError('Revisá el importe.');
      return;
    }
    setEnviando(true);
    try {
      aplicar(
        await api<Condicion>('/caja/garantia-config/', 'PUT', {
          consulta_habilitada: c !== null,
          consulta_importe: c,
          estudio_habilitada: e !== null,
          estudio_importe: e,
          version: cond.version,
        })
      );
      setAviso('Garantía guardada.');
    } catch (err) {
      setError(mensajeSeguro(err).mensaje);
    } finally {
      setEnviando(false);
    }
  };

  return (
    <Card>
      <SectionLabel>Garantía por obra social</SectionLabel>
      <Small>Dejá vacío para no pedirla. No cambia las prestaciones ya tomadas.</Small>
      <Field label="Consulta" value={consulta} onChangeText={setConsulta} keyboardType="decimal-pad" />
      <Field label="Estudio" value={estudio} onChangeText={setEstudio} keyboardType="decimal-pad" />
      <ErrorText text={error} />
      {aviso ? <Notice tone="success">{aviso}</Notice> : null}
      <Action title={enviando ? 'Guardando…' : 'Guardar garantía'} disabled={enviando} onPress={() => void guardar()} />
    </Card>
  );
}
