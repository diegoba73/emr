import React from 'react';
import { Alert, View } from 'react-native';
import { api } from '../lib/api';
import type { RespuestaAsistenciaResultado, Turno } from '../lib/types';
import {
  cuerpoRespuesta,
  esTurnoEstudio,
  horaBA,
  respuestasDisponibles,
  type RespuestaAsistencia,
  textoConfirmarLiberacion,
} from '../lib/avisoAsistencia';
import { Action, Notice } from './ui';

/**
 * TURNOS-M07c: un único POST `respuesta-asistencia/` con la hora ISO original del turno.
 * Nunca usa `/confirmar/` + `/asistencia/` para turnos con aviso. El servidor es
 * idempotente (`applied=false` si ya estaba aplicada): reintentar tras un corte es seguro.
 */
export async function enviarRespuestaAsistencia(
  turno: Turno,
  respuesta: RespuestaAsistencia,
  liberacionConfirmada: boolean
): Promise<RespuestaAsistenciaResultado> {
  const body = cuerpoRespuesta(turno, respuesta, liberacionConfirmada);
  return api<RespuestaAsistenciaResultado>(`/turnos/${turno.id}/respuesta-asistencia/`, 'POST', body);
}

/** Pide confirmación explícita antes de liberar el horario. */
export function confirmarNoAsistire(turno: Turno, alConfirmar: () => void, alVolver?: () => void) {
  Alert.alert(
    '¿Liberar el horario?',
    textoConfirmarLiberacion(turno),
    [
      { text: 'Volver', style: 'cancel', onPress: alVolver },
      { text: 'Sí, liberar el horario', style: 'destructive', onPress: alConfirmar },
    ],
    { cancelable: true, onDismiss: alVolver }
  );
}

/**
 * Tarjeta «¿Vas a asistir?» del turno presencial (accesible aunque se haya cerrado el
 * emergente). Solo aparece si el servidor informó elegibilidad y la ventana sigue abierta.
 */
export default function AvisoTurnoRespuesta({
  turno,
  ahoraServidorMs,
  busy,
  onResponder,
}: {
  turno: Turno;
  ahoraServidorMs: number;
  busy: boolean;
  onResponder: (respuesta: RespuestaAsistencia) => void;
}) {
  const acciones = respuestasDisponibles(turno, ahoraServidorMs);
  if (!acciones.length) return null;
  return (
    <View style={{ gap: 8 }}>
      <Notice tone="warn" title="¿Vas a asistir?">
        {`Tu ${esTurnoEstudio(turno) ? 'estudio' : 'turno'} es a las ${horaBA(turno.fecha_hora_inicio)} h. Avisanos si vas a venir. Si no podés, liberá el horario para que lo use otra persona.`}
      </Notice>
      {acciones.includes('ASISTIRE') ? (
        <Action title="Sí, asistiré" disabled={busy} onPress={() => onResponder('ASISTIRE')} />
      ) : null}
      {acciones.includes('NO_ASISTIRE') ? (
        <Action
          title="No asistiré"
          secondary
          disabled={busy}
          onPress={() => confirmarNoAsistire(turno, () => onResponder('NO_ASISTIRE'))}
        />
      ) : null}
    </View>
  );
}
