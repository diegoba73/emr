// JavaScript keeps Expo/EAS config readable on Node builds without TypeScript support.
const fs = require('fs');
const path = require('path');

const isDevClient = process.env.EAS_BUILD_PROFILE === 'development';
const easProfile = process.env.EAS_BUILD_PROFILE || '';

function resolveGoogleServicesFile() {
  const fromEnv = (process.env.GOOGLE_SERVICES_JSON || '').trim();
  if (fromEnv) {
    return fromEnv;
  }
  const local = path.join(__dirname, 'google-services.json');
  if (fs.existsSync(local)) {
    return './google-services.json';
  }
  return null;
}

const googleServicesFile = resolveGoogleServicesFile();

// En builds EAS store/preview el archivo es obligatorio para FCM; fallar temprano.
if (
  !googleServicesFile &&
  (easProfile === 'production' || easProfile === 'preview')
) {
  throw new Error(
    [
      'Falta google-services.json para el perfil EAS "' + easProfile + '".',
      'Colocá mobile/google-services.json (package net.sytes.emr.synesismovil)',
      'o definí GOOGLE_SERVICES_JSON (ruta o secret tipo file en EAS).',
      'Ver docs/mobile-push-fcm.md',
    ].join(' ')
  );
}

module.exports = ({ config }) => ({
  ...config,
  name: isDevClient ? 'SYNESIS Dev' : 'SYNESIS movil',
  slug: 'synesis-movil',
  scheme: isDevClient ? 'synesismovil-dev' : (config.scheme || 'synesismovil'),
  plugins: [
    ...(config.plugins || []),
    [
      'expo-build-properties',
      {
        android: {
          usesCleartextTraffic:
            isDevClient || process.env.EXPO_PUBLIC_ALLOW_LOCAL_HTTP === 'true',
        },
      },
    ],
  ],
  ios: {
    ...config.ios,
    bundleIdentifier:
      process.env.SYNESIS_IOS_BUNDLE_ID ||
      (isDevClient
        ? 'net.sytes.emr.synesismovil.dev'
        : config.ios?.bundleIdentifier),
  },
  android: {
    ...config.android,
    package:
      process.env.SYNESIS_ANDROID_PACKAGE ||
      (isDevClient
        ? 'net.sytes.emr.synesismovil.dev'
        : config.android?.package),
    ...(googleServicesFile ? { googleServicesFile } : {}),
  },
  extra: {
    ...config.extra,
    ...(process.env.EXPO_PUBLIC_EAS_PROJECT_ID
      ? {
          eas: {
            ...config.extra?.eas,
            projectId: process.env.EXPO_PUBLIC_EAS_PROJECT_ID,
          },
        }
      : {}),
  },
});
