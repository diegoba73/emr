import React, { useEffect, useState } from 'react';
import { Modal, Text, View } from 'react-native';
import { Action, colors } from './ui';
import { suscribirLlamado, type VistaLlamado } from '../lib/llamadoPoll';
import { textoLlamado } from '../lib/notifications';

/**
 * TURNOS-M08d: aviso «Te están llamando» de un llamado validado por GET autorizado.
 * A diferencia de un diálogo nativo, desaparece en cuanto el llamado se invalida (otro
 * llamado, otra institución, sin autorización, cambio de sesión) y nunca se apila: hay
 * uno solo a la vez. El botón pertenece a su ficha; uno viejo no confirma nada.
 */
export default function AnuncioSalaLlamado() {
  const [vista, setVista] = useState<VistaLlamado | null>(null);
  useEffect(() => suscribirLlamado(setVista), []);
  if (!vista) return null;
  return (
    <Modal transparent animationType="fade" visible onRequestClose={() => undefined}>
      <View
        style={{
          flex: 1,
          backgroundColor: 'rgba(0,0,0,0.45)',
          justifyContent: 'center',
          padding: 24,
        }}
      >
        <View
          accessibilityRole="alert"
          style={{ backgroundColor: colors.surface, borderRadius: 16, padding: 20, gap: 14 }}
        >
          <Text style={{ color: colors.ink, fontSize: 22, fontWeight: '800' }}>Te están llamando</Text>
          <Text style={{ color: colors.ink, fontSize: 17, lineHeight: 24 }}>{textoLlamado(vista.destino)}</Text>
          <Action key={vista.ficha} title="Ya voy" onPress={vista.yaVoy} />
        </View>
      </View>
    </Modal>
  );
}
