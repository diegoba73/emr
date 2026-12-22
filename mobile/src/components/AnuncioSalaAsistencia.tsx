import React from 'react';
import { Modal, Text, View } from 'react-native';
import { Action, colors } from './ui';
import type { PanelAsistencia } from '../lib/avisoAsistencia';

/**
 * TURNOS-M08d: aviso de asistencia (M07) de Inicio controlado por React: pregunta,
 * confirmación de «No asistiré» y resultado. Inicio lo retira en cuanto llega un llamado
 * validado, pierde el foco o cambia la sesión; los botones llevan el id del panel y los de
 * uno anterior no actúan. Sin importes ni cuentas.
 */
export default function AnuncioSalaAsistencia({
  panel,
  busy,
  onBoton,
}: {
  panel: PanelAsistencia | null;
  busy: boolean;
  onBoton: (panelId: number, boton: string) => void;
}) {
  if (!panel) return null;
  return (
    <Modal
      transparent
      animationType="fade"
      visible
      onRequestClose={() => onBoton(panel.id, panel.cancelar)}
    >
      <View style={{ flex: 1, justifyContent: 'flex-end', padding: 16, backgroundColor: 'rgba(0,0,0,0.25)' }}>
        <View
          accessibilityRole="alert"
          accessibilityViewIsModal
          style={{ backgroundColor: colors.surface, borderRadius: 16, padding: 18, gap: 12 }}
        >
          <Text accessibilityRole="header" style={{ color: colors.ink, fontSize: 20, fontWeight: '800' }}>
            {panel.titulo}
          </Text>
          <Text style={{ color: colors.ink, fontSize: 16, lineHeight: 22 }}>{panel.texto}</Text>
          {panel.botones.map((b) => (
            <Action
              key={`${panel.id}-${b.id}`}
              title={b.texto}
              variant={b.variante}
              disabled={busy}
              onPress={() => onBoton(panel.id, b.id)}
            />
          ))}
        </View>
      </View>
    </Modal>
  );
}
