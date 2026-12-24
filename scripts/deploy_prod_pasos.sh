#!/usr/bin/env bash
# Deploy de producción por pasos. Se corre desde la PC local, un paso por vez:
#   bash scripts/deploy_prod_pasos.sh estado|preparar|migrar|build-web|activar|volver
#
#   estado     solo lectura: versión, contenedores, memoria, disco
#   preparar   backup de la base, guarda imágenes actuales, pull de master, build backend (~2 min)
#   migrar     muestra y aplica migraciones pendientes
#   build-web  arma el frontend EN ESTA PC (requiere Docker), lo prueba y copia la imagen al servidor.
#              Nunca se arma en el servidor: el 24/12/2026 eso lo dejó sin responder.
#   activar    recrea backend y nginx (corte de alrededor de 1 min)
#   volver     reactiva las imágenes guardadas en «preparar»; no toca la base
#
# Cada imagen lleva la etiqueta synesis.commit; no se avanza si no es la del código del servidor.
#
# Reglas: docs_synesis/reglas/produccion-servidor.md
set -euo pipefail

PASOS='estado|preparar|migrar|build-web|activar|volver'
URL_SALUD="${URL_SALUD:-https://emr.icpueblodeluis.com.ar:8080/api/health/}"

build_web_local() {
  local script commit img img_id sha copia fallos=0
  # El contenedor de prueba no tiene el backend al lado: se simula el nombre para validar nginx.
  local prueba=(docker run --rm --add-host backend:127.0.0.1 --add-host host.docker.internal:127.0.0.1)
  falla() { echo "ERROR: $*" >&2; exit 1; }
  remoto() { ssh -p 2223 server@emr.sytes.net "EN_SERVIDOR=1 bash --noprofile --norc -s $*" < "$script"; }

  script="$(realpath "$0")"
  commit="$(remoto commit-a-publicar)"
  [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || falla 'no se pudo leer la versión del servidor'
  cd "$(dirname "$script")/.."
  git cat-file -e "$commit^{commit}" 2>/dev/null || git fetch -q origin
  git cat-file -e "$commit^{commit}" 2>/dev/null || falla "este repositorio no tiene la versión ${commit:0:7}"

  dir="$(mktemp -d)"; trap 'rm -rf "$dir"' EXIT # global: el trap corre fuera de la función
  mkdir "$dir/src"
  git -c core.autocrlf=false archive "$commit" frontend deploy | tar -xf - -C "$dir/src"
  img="emr-web:${commit:0:12}"
  echo "== Armado de la web ${commit:0:7} en esta PC =="
  docker build --platform linux/amd64 -f "$dir/src/deploy/frontend-nginx.Dockerfile" \
    --build-arg REACT_APP_API_URL=/api --label "synesis.commit=$commit" -t "$img" "$dir/src"
  "${prueba[@]}" "$img" nginx -t || falla 'la configuración de nginx no es válida'
  "${prueba[@]}" "$img" sh -c 'grep -q /static/js/main /usr/share/nginx/html/index.html' || falla 'la imagen no contiene la web'

  echo '== Copia al servidor (vigilando que la clínica responda) =='
  docker save "$img" | gzip -1 > "$dir/web.tgz"
  sha="$(sha256sum "$dir/web.tgz" | cut -c1-64)"; img_id="$(docker image inspect -f '{{.Id}}' "$img")"
  scp -q -l "${LIMITE_KBITS:-24000}" -P 2223 "$dir/web.tgz" "server@emr.sytes.net:${BACKUP_DIR:-/srv/emr/backups}/deploy-actual/web.tgz" &
  copia=$!
  while kill -0 "$copia" 2>/dev/null; do
    if curl -fsS -m 8 -o /dev/null "$URL_SALUD"; then fallos=0; else fallos=$((fallos + 1)); fi
    if [[ "$fallos" -ge 2 ]]; then kill "$copia" 2>/dev/null || true; falla 'la clínica dejó de responder; copia cortada'; fi
    sleep "${PAUSA:-5}"
  done
  wait "$copia" || falla 'no se pudo copiar la imagen'
  remoto cargar-web "$sha" "$img"
  echo "Imagen ${img_id:7:12} lista en el servidor, sin activar."
}

if [[ "${EN_SERVIDOR:-}" != 1 ]]; then
  [[ "${1:-}" =~ ^($PASOS)$ ]] || { echo "Uso: $0 $PASOS" >&2; exit 2; }
  if [[ "$1" == build-web ]]; then build_web_local; exit; fi
  exec ssh -p 2223 server@emr.sytes.net "EN_SERVIDOR=1 bash --noprofile --norc -s $1" < "$0"
fi

main() {
  cd "${APP_DIR:-/srv/emr/app}"
  local bk_root="${BACKUP_DIR:-/srv/emr/backups}" actual dir
  actual="$bk_root/deploy-actual"
  # El segundo archivo apaga DEBUG y define la institución que usa la app: sin él no se publica.
  [[ -f docker-compose.mobile.server.yml ]] || { echo 'ERROR: falta docker-compose.mobile.server.yml' >&2; exit 1; }
  DC=(docker compose --env-file .env.server -f docker-compose.server.yml -f docker-compose.mobile.server.yml)
  if [[ -f docker-compose.actualizacion-runtime.yml ]]; then
    DC+=(-f docker-compose.actualizacion-runtime.yml)
  fi
  falla() { echo "ERROR: $*" >&2; exit 1; }
  requiere() { [[ -f "$actual/$1" ]] || falla "falta completar el paso «$2»"; }
  cont() { local id; id="$("${DC[@]}" ps -q "$1")"; [[ -n "$id" ]] || falla "no está corriendo $1"; echo "$id"; }
  # Nombre de la imagen que usa cada servicio, anotado en «preparar».
  imagen() { awk -v o="emr-rollback-$1:" 'index($2, o) == 1 { print $1 }' "$actual/imagenes"; }
  es_del_codigo() {
    local e
    e="$(docker image inspect -f '{{index .Config.Labels "synesis.commit"}}' "$1" 2>/dev/null || true)"
    [[ -n "$e" && "$e" == "$(git rev-parse HEAD)" ]]
  }
  salud() {
    local i
    for i in $(seq 1 30); do
      if docker exec "$(cont backend)" python -c 'import os,urllib.request as u
h=os.environ.get("DJANGO_HEALTHCHECK_HOST") or "localhost"
u.urlopen(u.Request("http://127.0.0.1:8000/api/health/",headers={"Host":h,"X-Forwarded-Proto":"https"}),timeout=5)' 2>/dev/null \
        && curl -fsS -m 5 -o /dev/null -H "Host: ${HOST_WEB:-emr.icpueblodeluis.com.ar}" http://127.0.0.1/api/health/ 2>/dev/null; then
        echo "API y web: responden"; return 0
      fi
      sleep 4
    done
    return 1
  }

  case "$1" in
    estado)
      git log -1 --format='Código: %h %cd %s'
      git status --short | grep -v '^??' || echo 'Sin cambios locales'
      "${DC[@]}" ps --format 'table {{.Service}}\t{{.Status}}'
      free -m; df -h .
      ;;
    preparar)
      # nginx.emr.test.conf lo regenera ensure_deploy_nginx_assets.sh en cada deploy.
      [[ -z "$(git status --porcelain --untracked-files=no -- . ':!deploy/nginx.emr.test.conf')" ]] || falla 'hay cambios locales en el servidor; revisarlos antes'
      dir="$bk_root/deploy-$(date +%Y%m%d-%H%M%S)"
      mkdir -p "$dir"; chmod 700 "$dir"
      local be ng db u n
      be="$(cont backend)"; ng="$(cont nginx)"; db="${DB_CONTAINER:-emr_postgres_server}"
      u="$(docker exec "$be" printenv DB_USER)"; n="$(docker exec "$be" printenv DB_NAME)"
      echo '== Backup de la base =='
      docker exec "$db" pg_dump -U "$u" -Fc "$n" > "$dir/base.dump"
      docker exec -i "$db" pg_restore -l < "$dir/base.dump" > /dev/null || falla 'el backup no se puede leer'
      chmod 600 "$dir/base.dump"; ls -lh "$dir/base.dump"
      echo '== Imágenes para volver atrás =='
      local s id nombre
      for s in backend nginx; do
        id="$be"; [[ "$s" == nginx ]] && id="$ng"
        nombre="$(docker inspect -f '{{.Config.Image}}' "$id")"
        docker tag "$(docker inspect -f '{{.Image}}' "$id")" "emr-rollback-$s:$(basename "$dir")"
        echo "$nombre emr-rollback-$s:$(basename "$dir")" >> "$dir/imagenes"
      done
      git rev-parse HEAD > "$dir/commit_anterior"
      ln -sfn "$dir" "$actual"
      echo '== Código =='
      git fetch origin; git pull --ff-only origin master
      bash scripts/ensure_deploy_nginx_assets.sh
      echo '== Build backend =='
      # COMPOSE_BAKE=false: con bake, un build fallido llegó a salir como exitoso.
      printf 'services:\n  backend:\n    build:\n      labels:\n        synesis.commit: "%s"\n' "$(git rev-parse HEAD)" > "$dir/etiqueta.yml"
      COMPOSE_BAKE=false "${DC[@]}" -f "$dir/etiqueta.yml" build backend || falla 'no se pudo armar el backend'
      es_del_codigo "$(imagen backend)" || falla 'la imagen del backend no es la del código nuevo'
      touch "$dir/preparado"; echo "LISTO. Respaldo en $dir"
      ;;
    migrar)
      requiere preparado preparar
      es_del_codigo "$(imagen backend)" || falla 'la imagen del backend no es la del código; repetir «preparar»'
      "${DC[@]}" run --rm -T --no-deps --entrypoint python backend manage.py migrate --plan
      "${DC[@]}" run --rm -T --no-deps --entrypoint python backend manage.py migrate --noinput
      touch "$actual/migrado"; echo LISTO
      ;;
    commit-a-publicar) # interno, lo usa build-web
      requiere migrado migrar
      git rev-parse HEAD
      ;;
    cargar-web) # interno, lo usa build-web: $2 = sha256 del archivo, $3 = imagen
      requiere migrado migrar
      rm -f "$actual/web_ok"
      echo "$2  $actual/web.tgz" | sha256sum -c --quiet - || falla 'la copia llegó incompleta'
      gunzip -c "$actual/web.tgz" | nice -n 19 docker load
      es_del_codigo "$3" || falla 'la imagen web no es la del código del servidor'
      docker tag "$3" "$(imagen nginx)"
      rm -f "$actual/web.tgz"; touch "$actual/web_ok"
      ;;
    activar)
      requiere web_ok build-web
      local s
      for s in backend nginx; do
        es_del_codigo "$(imagen "$s")" || falla "la imagen de $s no es la del código; repetir desde «preparar»"
      done
      # Se comprueba antes de cortar el servicio.
      "${DC[@]}" run --rm -T --no-deps --entrypoint python backend -c 'import os, django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "synesis.settings")
django.setup()
from django.conf import settings as s
assert not s.DEBUG and s.MOBILE_INSTITUTION_CODE and s.MOBILE_INSTITUTION_NAME' \
        || falla 'DEBUG encendido o institución sin definir; no se activó nada'
      "${DC[@]}" up -d --no-deps --no-build --pull never --force-recreate backend nginx
      salud || falla 'la API no responde; correr ya el paso «volver»'
      "${DC[@]}" ps --format 'table {{.Service}}\t{{.Status}}'
      git log -1 --format='Activo: %h %s'
      ;;
    volver)
      requiere imagenes preparar
      local destino origen
      while read -r destino origen; do docker tag "$origen" "$destino"; done < "$actual/imagenes"
      "${DC[@]}" up -d --no-deps --no-build --pull never --force-recreate backend nginx
      salud || falla 'la API no responde'
      echo "Volvió a la versión $(cut -c1-7 "$actual/commit_anterior"). La base no se modificó."
      ;;
    *) falla 'paso desconocido' ;;
  esac
}
main "$@" < /dev/null; exit
