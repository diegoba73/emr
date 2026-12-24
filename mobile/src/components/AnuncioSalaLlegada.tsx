import React from 'react';
import { Modal, Text, View } from 'react-native';
import { Action, colors, Small } from './ui';
import type { CitaLlegada } from '../lib/estoyEnSala';

/**
 * TURNOS-M08d: aviso emergente «¿Ya llegaste?» de UNA cita en su ventana de llegada.
 * Controlado por Inicio: se quita en cuanto aparece un llamado o un aviso de asistencia,
 * o la cita deja de ser elegible. Nunca anuncia solo. Sin importes ni cuentas.
 */
export default function AnuncioSalaLlegada({
  cita,
  busy,
  onAnunciar,
  onAhoraNo,
}: {
  cita: CitaLlegada | null;
  busy: boolean;
  onAnunciar: (cita: CitaLlegada) => void;
  onAhoraNo: (cita: CitaLlegada) => void;
}) {
  if (!cita) return null;
  return (
    <Modal transparent animationType="fade" visible onRequestClose={() => onAhoraNo(cita)}>
      <View style={{ flex: 1, justifyContent: 'flex-end', padding: 16, backgroundColor: 'rgba(0,0,0,0.25)' }}>
        <View
          accessibilityRole="alert"
          style={{ backgroundColor: colors.surface, borderRadius: 16, padding: 18, gap: 12 }}
        >
          <Text style={{ color: colors.ink, fontSize: 20, fontWeight: '800' }}>¿Ya llegaste a la clínica?</Text>
          <Text style={{ color: colors.ink, fontSize: 16, lineHeight: 22 }}>
            {`Turno de las ${cita.hora} h · ${cita.etiqueta}.`}
          </Text>
          <Small>Si ya estás en la clínica, anunciate y esperá el llamado.</Small>
          <Action
            key={`anunciar-${cita.clave}`}
            title="Estoy en sala"
            icon="📍"
            disabled={busy}
            onPress={() => onAnunciar(cita)}
          />
          <Action
            key={`ahora-no-${cita.clave}`}
            title="Ahora no"
            variant="ghost"
            disabled={busy}
            onPress={() => onAhoraNo(cita)}
          />
        </View>
      </View>
    </Modal>
  );
}
