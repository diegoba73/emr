import React from 'react';
import { Image, Text, View, StyleSheet } from 'react-native';
import { useSession } from '../lib/session';

const icplLogo = require('../../assets/icpl-logo.png');
const cehtaLogo = require('../../assets/cehta-logo.png');

/**
 * Cabecera institucional.
 * ICPL: logos ICPL + CEHTA a los lados y nombre al centro (mismo criterio que el login web).
 * `compact`: una sola línea discreta para pantallas internas.
 */
export default function ClinicIdentity({ compact = false }: { compact?: boolean }) {
  const { clinic } = useSession();
  if (!clinic) return null;

  const isIcplPair = clinic.code === 'ICPL' && !clinic.logoUrl;

  if (compact) {
    return (
      <View accessibilityLabel={'Institución: ' + clinic.name} style={styles.compact}>
        {isIcplPair ? (
          <>
            <Image source={icplLogo} style={styles.compactLogo} resizeMode="contain" />
            <Image source={cehtaLogo} style={styles.compactLogo} resizeMode="contain" />
          </>
        ) : clinic.logoUrl ? (
          <Image source={{ uri: clinic.logoUrl }} style={styles.compactLogo} resizeMode="contain" />
        ) : null}
        <Text style={styles.compactName} numberOfLines={1}>
          {clinic.name}
        </Text>
      </View>
    );
  }

  if (isIcplPair) {
    return (
      <View
        accessibilityLabel="Instituciones: Pueblo de Luis y CEHTA"
        style={styles.wrap}
      >
        <Image
          source={icplLogo}
          accessibilityLabel="Instituto de Cardiología Pueblo de Luis"
          style={styles.sideLogo}
          resizeMode="contain"
        />
        <View style={styles.rule} accessibilityElementsHidden />
        <View style={styles.center}>
          <Text style={styles.eyebrow}>Institución seleccionada</Text>
          <Text style={styles.name} numberOfLines={3}>
            {clinic.name}
          </Text>
        </View>
        <View style={styles.rule} accessibilityElementsHidden />
        <Image
          source={cehtaLogo}
          accessibilityLabel="CEHTA Cardiovascular"
          style={styles.sideLogo}
          resizeMode="contain"
        />
      </View>
    );
  }

  const logo = clinic.logoUrl
    ? { uri: clinic.logoUrl }
    : null;

  return (
    <View
      accessibilityLabel={'Institución: ' + clinic.name}
      style={[styles.wrap, styles.wrapSingle]}
    >
      {logo ? (
        <Image
          source={logo}
          accessibilityLabel={'Logo de ' + clinic.name}
          style={styles.singleLogo}
          resizeMode="contain"
        />
      ) : null}
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={styles.eyebrow}>Institución seleccionada</Text>
        <Text style={styles.name}>{clinic.name}</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    paddingVertical: 12,
    paddingHorizontal: 10,
    backgroundColor: '#fff',
    borderWidth: 1,
    borderColor: '#dbe6eb',
    borderRadius: 16,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  wrapSingle: {
    gap: 12,
    paddingHorizontal: 12,
  },
  sideLogo: {
    width: 72,
    height: 52,
    flexShrink: 0,
  },
  singleLogo: {
    width: 100,
    height: 64,
    flexShrink: 0,
  },
  rule: {
    width: StyleSheet.hairlineWidth,
    alignSelf: 'stretch',
    maxHeight: 40,
    backgroundColor: '#b7c9d1',
    opacity: 0.9,
  },
  center: {
    flex: 1,
    minWidth: 0,
    alignItems: 'center',
    paddingHorizontal: 2,
  },
  eyebrow: {
    fontSize: 11,
    color: '#5b7685',
    textAlign: 'center',
  },
  name: {
    fontSize: 15,
    fontWeight: '700',
    color: '#12324a',
    textAlign: 'center',
  },
  compact: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    opacity: 0.9,
  },
  compactLogo: {
    width: 34,
    height: 22,
  },
  compactName: {
    flex: 1,
    fontSize: 13,
    fontWeight: '600',
    color: '#5b7685',
  },
});
