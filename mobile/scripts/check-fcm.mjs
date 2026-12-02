// Valida google-services.json local antes de un EAS build con push Android.
import {access, readFile} from 'node:fs/promises';
import {constants} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const root = path.dirname(fileURLToPath(new URL('.', import.meta.url)));
const mobileRoot = path.resolve(root, '..');
const expectedPackage = 'net.sytes.emr.synesismovil';
const envPath = process.env.GOOGLE_SERVICES_JSON?.trim();
const candidates = [
  envPath,
  path.join(mobileRoot, 'google-services.json'),
].filter(Boolean);

let filePath = null;
for (const candidate of candidates) {
  try {
    const resolved = path.isAbsolute(candidate)
      ? candidate
      : path.resolve(mobileRoot, candidate);
    await access(resolved, constants.R_OK);
    filePath = resolved;
    break;
  } catch {
    /* next */
  }
}

if (!filePath) {
  console.error(
    [
      'Falta google-services.json para inicializar Firebase/FCM en Android.',
      '',
      'Obtenerlo:',
      '1. Firebase Console → proyecto de SYNESIS (o creá uno) → Project settings',
      '2. Your apps → Android con package net.sytes.emr.synesismovil',
      '3. Descargar google-services.json',
      '4. Colocarlo en mobile/google-services.json (luego commit o secret EAS)',
      '',
      'Guía: docs/mobile-push-fcm.md',
    ].join('\n')
  );
  process.exitCode = 1;
  process.exit();
}

const raw = await readFile(filePath, 'utf8');
let json;
try {
  json = JSON.parse(raw);
} catch {
  console.error(`${filePath}: JSON inválido.`);
  process.exitCode = 1;
  process.exit();
}

const packages = (json.client || [])
  .map((c) => c?.client_info?.android_client_info?.package_name)
  .filter(Boolean);

if (!packages.includes(expectedPackage)) {
  console.error(
    `${filePath}: no incluye package_name "${expectedPackage}". Encontrado: ${
      packages.join(', ') || '(ninguno)'
    }`
  );
  process.exitCode = 1;
  process.exit();
}

if (!json.project_info?.project_id) {
  console.error(`${filePath}: falta project_info.project_id.`);
  process.exitCode = 1;
  process.exit();
}

console.log(
  `OK: ${path.relative(mobileRoot, filePath)} → package ${expectedPackage}, project ${json.project_info.project_id}`
);
console.log(
  'Recordá subir la clave de cuenta de servicio FCM V1 a EAS (eas credentials), sin commitearla.'
);
