# SYNESIS móvil — Push Android (Expo + FCM V1)

## Diagnóstico del error actual

```
Unable to get Firebase Messaging instance.
Default FirebaseApp is not initialized in this process net.sytes.emr.synesismovil
```

**Causa:** el AAB/APK se compiló **sin** `google-services.json` embebido. Sin ese archivo, el SDK de Firebase no arranca y `getExpoPushTokenAsync` falla.

Arquitectura vigente (no cambiar):

| Capa | Rol |
|------|-----|
| App (`expo-notifications`) | Permisos, canal `turnos`, Expo Push Token |
| Expo Push Service | Enruta a FCM V1 (Android) |
| Backend Django (`movil` / `recepcion`) | Guarda token, envía via `exp.host` si `MOBILE_PUSH_ENABLED=true` |
| Polling `/llamado-activo/` | Aviso de llamado con app abierta **sin** FCM |

## Qué tenés que bajar de Firebase (manual)

### A) `google-services.json` (cliente Android) — obligatorio en el build

1. Abrí [Firebase Console](https://console.firebase.google.com/).
2. Usá el proyecto Firebase **ya asociado** a SYNESIS si existe; **no** crees uno nuevo si ya hay uno correcto.
3. ⚙ **Project settings** → **Your apps**.
4. Si no hay app Android: **Add app** → Android → package exactamente:
   `net.sytes.emr.synesismovil`
5. Descargá **`google-services.json`**.
6. Colocalo en:
   ```text
   /home/diego/proyectos/emr/mobile/google-services.json
   ```
7. Verificá:
   ```bash
   cd ~/proyectos/emr/mobile
   npm run check:fcm
   ```

Ese archivo **debe** estar en el working tree al correr `eas build` (o como secret file `GOOGLE_SERVICES_JSON` en Expo). Expo permite **commitearlo** (IDs públicos). La clave privada de service account **nunca** va a Git.

### B) Cuenta de servicio FCM V1 (privada) — solo en EAS, nunca en Git

Para que **Expo** pueda entregar a FCM:

1. Firebase Console → ⚙ **Project settings** → **Service accounts**.
2. **Generate new private key** → JSON (ej. `synesis-fcm-adminsdk.json`).
3. **No** lo commits. Guardalo fuera del repo.
4. En la PC:
   ```bash
   cd ~/proyectos/emr/mobile
   npx eas-cli@latest credentials
   ```
   - Android → aplicación `net.sytes.emr.synesismovil`
   - Perfiles **production** (y **preview** si usás APK QR)
   - **Google Service Account** → **FCM V1** → subir el JSON

   O en expo.dev → proyecto `synesis-movil` → Credentials → Android → FCM V1 service account key.

Si la API key del `google-services.json` está restringida en Google Cloud, habilitá **FCM Registration API** y **Firebase Installations API**, y en restricciones de app usá el SHA-1 de **Play App Signing** (no solo el upload key).

## Configuración ya hecha en el repo

- `app.config.js` → `android.googleServicesFile` desde `GOOGLE_SERVICES_JSON` o `./google-services.json`
- Perfiles EAS `production` / `preview`: fallan temprano si falta el archivo
- Plugin `expo-notifications` con canal default `turnos`
- Mensajes de usuario sin stack de Firebase (`src/lib/pushErrors.ts`)
- `npm run check:fcm`

## Backend (producción) — requiere tu OK

Por defecto:

```env
MOBILE_PUSH_ENABLED=false
```

Cuando el build con FCM esté instalado y probado:

```env
MOBILE_PUSH_ENABLED=true
# Opcional si el proyecto Expo tiene Push Security:
# EXPO_ACCESS_TOKEN=...
```

Cron existente:

```cron
*/5 * * * * ... recordatorios_turnos ...
```

**No** activar en el server hasta tu autorización explícita.

## Nueva compilación (pedir confirmación)

Después de colocar `google-services.json` y subir FCM V1 a EAS:

```bash
cd ~/proyectos/emr/mobile
npm run check:fcm
npm run check:production
npx eas-cli@latest build --profile production --platform android
```

Hace falta **rebuild nativo** (AAB/APK). Un `eas update` OTA **no** alcanza para agregar Firebase.

No iniciar build ni Play Submit desde el agente sin tu OK.

## Prueba en dispositivo

1. Instalá el build nuevo.
2. Login paciente → Mi cuenta → **Activar avisos push**.
3. Debería registrar `ExpoPushToken[...]` sin el error de Firebase.
4. Tool de Expo: https://expo.dev/notifications (pegar el token).
5. Con `MOBILE_PUSH_ENABLED=true`: llamado desde recepción / recordatorio.

Con la app abierta, el polling de llamado sigue funcionando aunque el push falle.
