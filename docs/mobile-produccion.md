# SYNESIS movil: APK para pacientes (ICPL)

Usa **datos reales de producción**. Reservar o cancelar modifica turnos reales.
El APK abre sin Metro ni PC; requiere Internet y HTTPS válido.

## Estado vigente

- API pública: `https://emr.icpueblodeluis.com.ar:8080/api/movil`
- Certificado: Let's Encrypt (confiable en Android)
- Perfiles EAS `preview` y `production`: misma URL pública (sin Tailscale)
- Descarga estable prevista: `https://emr.icpueblodeluis.com.ar:8080/synesis-movil.apk`
- Push: ver `docs/mobile-push-fcm.md` (hace falta `google-services.json` + FCM V1 en EAS; backend `MOBILE_PUSH_ENABLED`)

## 1. Verificar API

```bash
curl -sS "https://emr.icpueblodeluis.com.ar:8080/api/movil/institucion/"
# → {"code":"ICPL",...}
curl -sS -o /dev/null -w "%{http_code}\n" "https://emr.icpueblodeluis.com.ar:8080/api/movil/me/"
# → 401
```

En el server, `DJANGO_ALLOWED_HOSTS` debe incluir `emr.icpueblodeluis.com.ar`.

## 2. Actualizar backend (si hace falta)

```bash
ssh -p 2223 server@emr.sytes.net
cd /srv/emr/app
git fetch origin
git merge --no-edit origin/master
bash scripts/deploy_mobile_server.sh
```

Conservar la rama del server y los compose locales. Incluir `-f docker-compose.mobile.server.yml` en operaciones Compose del stack clínico.

## 3. Comprobar API antes de construir

Desde Ubuntu:

```bash
cd /home/diego/proyectos/emr/mobile
npm run check:production
```

`check:production` valida HTTPS, código ICPL y 401 en `/me/` sin sesión.

### 3a. Google Play (AAB — obligatorio para la tienda)

El perfil EAS `production` genera **`.aab`** con `distribution: store` (no se instala por QR).

```bash
npx eas-cli@latest login
npx eas-cli@latest build --profile production --platform android
```

- Versión visible: `mobile/app.json` → `expo.version` (**1.2.0**).
- `versionCode` lo incrementa EAS (`autoIncrement` + `appVersionSource: remote`).
- Primera subida: en Play Console crear la app con package `net.sytes.emr.synesismovil`, completar ficha, política de privacidad, cuestionario de contenido y Data safety.
- Luego descargar el `.aab` desde el dashboard de Expo **o** enviar con:

```bash
# Track interno + draft (eas.json submit.production). Pedirá service account JSON de Play.
npx eas-cli@latest submit --profile production --platform android --latest
```

Recomendación: publicar primero en **prueba interna**, validar login/reserva/PDF, después promover a producción en Play Console.

### 3b. APK por QR (sideload — sin Play Store)

El perfil `preview` sigue generando **APK** interno para el QR de instalación:

```bash
npx eas-cli@latest build --profile preview --platform android
```

Usar la clave de firma EAS existente. Descargar el APK del build (no emulador).

## 4. Publicar APK + QR (pacientes)

### Enlace y QR (ya fijos en el código)

| Qué | Valor |
|-----|--------|
| URL | `https://emr.icpueblodeluis.com.ar:8080/synesis-movil.apk` |
| Login web | distintivo de Google Play → `https://play.google.com/store/apps/details?id=net.sytes.emr.synesismovil` (constante `GOOGLE_PLAY_URL` en `Login.tsx`; ya no muestra el QR del APK) |
| QR imprimible | `mobile/assets/qr-instalacion-synesis-movil.png` |
| Nginx prod | `deploy/frontend-nginx.Dockerfile` + `deploy/nginx/nginx.emr.conf` (location APK) en el repo |

No regenerar el QR ni cambiar la URL al publicar una versión nueva de la app.
El distintivo del login va embebido en el bundle (los PNG servidos como archivo daban 403 tras redeploys).

### Por qué “se pierde” al regenerar

Si el APK se copia **dentro** del contenedor (`docker cp …:/usr/share/nginx/html/…`), al recrear/redeployar nginx el archivo desaparece. El QR sigue apuntando a la misma URL, pero el servidor responde 404.

**Solución:** el APK vive en el host en `/srv/emr/public/synesis-movil.apk` y nginx lo monta en solo lectura. Regenerar contenedores no lo borra.

### Una sola vez en el server (persistencia)

En el `docker-compose` real de prod (p. ej. `/srv/emr/app/docker-compose.server.yml`), servicio nginx:

```yaml
volumes:
  - /srv/emr/public:/srv/emr/public:ro
```

Incluir el location de `deploy/nginx/synesis-movil-apk.snippet.conf` en el `server { … }` del dominio clínico (**antes** del `try_files` / SPA). Si falta, nginx responde el `index.html` del login y el QR “no baja la app”.

Script recomendado (publica APK + verifica volumen + inserta location si falta + reload):

```bash
# En el server, con el APK a mano (p. ej. scp desde la PC)
cd /srv/emr/app
# asegurar volumen en compose, luego:
docker compose -f docker-compose.server.yml up -d nginx   # o el compose real del host
bash scripts/ensure_movil_apk_persistente.sh /ruta/al/app-release.apk
```

### Cada vez que haya APK nuevo

```bash
# En el server — NO uses solo docker cp al html del contenedor
bash scripts/publish_movil_apk.sh /ruta/al/app-release.apk
# (o de nuevo ensure_movil_apk_persistente.sh si preferís)
curl -sSI 'https://emr.icpueblodeluis.com.ar:8080/synesis-movil.apk' | head -15
# Esperado: HTTP 200 y Content-Type application/vnd.android.package-archive
```

Cartel sugerido: «Android → escanear → permitir instalar → abrir SYNESIS → código ICPL → su usuario».

## 5. Prueba

Abrir SYNESIS móvil → **ICPL** → usuario paciente/médico de producción.
Acordar reservas de prueba: tocan la base real.

## 6. Checklist mínimo Play Console (antes de revisión)

| Ítem | Nota |
|------|------|
| Package | `net.sytes.emr.synesismovil` (no cambiar tras la 1.ª publicación) |
| Artefacto | `.aab` del perfil `production` |
| Política de privacidad | URL: `https://emr.icpueblodeluis.com.ar:8080/politica-privacidad` (HTML en `/srv/emr/public`, sin rebuild FE; ver `scripts/publish_politica_privacidad.sh`) |
| Data safety | Declarar datos de cuenta, turnos/resultados y si hay compartición |
| Capturas | Teléfono; mínimo las que pide la consola |
| Push FCM | Tras `google-services.json` + credencial FCM V1 en EAS + rebuild AAB; backend `MOBILE_PUSH_ENABLED` solo con OK explícito |
| Firma | Dejar que EAS gestione el keystore (o Play App Signing) |

### 6a. Requisitos Play desde 15/02/2027: DEX ≤ 10 MB y memoria (Android vitals)

Configuración aplicada (diciembre 2026):

- **R8 activo en release** (`enableMinifyInReleaseBuilds` + `enableShrinkResourcesInReleaseBuilds` en `mobile/app.config.js`). Sin R8, el DEX del AAB supera los 10 MB: solo las librerías de Maven Central suman ~25 MB de bytecode, sin contar React Native, androidx, Material, Firebase ni los módulos Expo.
- **Fuera del build nativo**: `expo-image-picker` (no se usaba; también arrastraba Glide y un recortador de imágenes), y `react-native-reanimated` / `react-native-worklets` (excluidos en `mobile/react-native.config.js`). Worklets creaba un segundo runtime de JS al arrancar.
- **PDFs de informes**: se descargan con streaming nativo a la caché (`src/lib/pdfDownload.ts`) y ya no pasan por la memoria de JS.
- **R8 con optimizaciones**: el plugin `mobile/plugins/withR8Optimize.js` cambia `proguard-android.txt` (trae `-dontoptimize`) por `proguard-android-optimize.txt`. Medido: sin R8 44,4 MB; con R8 sin optimizar 15,6 MB.
- **mapping.txt** de R8 guardado como artefacto del build (`buildArtifactPaths` en `eas.json`, perfil `production`).
- **Logos** redimensionados al tamaño en que se muestran (los bitmaps decodificados pasaron de ~7 MB a ~1,7 MB).

Qué verificar en cada AAB nuevo (no se puede hacer sin el SDK de Android):

1. **Tamaño del DEX**: `python3 mobile/scripts/dex-report.py app.aab --mapping mapping.txt` (total + peso por paquete). También se puede sumar los `base/dex/*.dex` con `unzip -l app.aab 'base/dex/*'` (columna *Length*), o revisarlo en Play Console → *App bundle explorer*. Debe quedar **< 10 MB**.
2. **Que R8 no rompa nada** (probar el build `preview`/`production`, no el de desarrollo): login, turnos, reservar, informes + descarga de PDF, estudios, pedido de laboratorio, notificación push y llamado (vibración + voz).
   Si algo falla con `ClassNotFoundException` / `NoSuchMethodError`, agregar la regla de keep en `extraProguardRules` del plugin `expo-build-properties` (`app.config.js`).
3. **Mapping de R8**: subirlo a Play Console (*App bundle explorer → Downloads → ReTrace mapping file*) para que los crashes en Android vitals queden legibles. El build lo genera en `android/app/build/outputs/mapping/release/mapping.txt`; para descargarlo desde EAS hay que declararlo como artefacto del perfil (`buildArtifactPaths` en `eas.json`, ver docs de EAS).
4. **Memoria**: revisar en Play Console → *Android vitals* las métricas de memoria y de *low memory kills*. En un equipo de prueba: `adb shell dumpsys meminfo net.sytes.emr.synesismovil` con la app en primer plano (pantalla de turnos y de informe abierto) y después de 1 min en segundo plano.

## 7. Pendientes posteriores

APNs / iPhone (TestFlight/App Store); QR in-app para vincular clínica (distinto del QR de instalación). Push Android: `docs/mobile-push-fcm.md`.
