#!/usr/bin/env bash
# Deploy de producción por pasos. Se corre desde la PC local, un paso por vez:
#   bash scripts/deploy_prod_pasos.sh estado|preparar|migrar|build-web|avance|activar|volver
#
#   estado     solo lectura: versión, contenedores, memoria, disco
#   preparar   backup de la base, guarda imágenes actuales, pull de master, build backend (~2 min)
#   migrar     muestra y aplica migraciones pendientes
#   build-web  build del frontend en segundo plano (30-90+ min; el sistema sigue en uso)
#   avance     solo lectura: muestra cómo va ese build
#   activar    recrea backend y nginx (corte de alrededor de 1 min)
#   volver     reactiva las imágenes guardadas en «preparar»; no toca la base
#
# Reglas: docs_synesis/reglas/produccion-servidor.md
set -euo pipefail

PASOS='estado|preparar|migrar|build-web|avance|activar|volver'
if [[ "${EN_SERVIDOR:-}" != 1 ]]; then
  [[ "${1:-}" =~ ^($PASOS)$ ]] || { echo "Uso: $0 $PASOS" >&2; exit 2; }
  exec ssh -p 2223 server@emr.sytes.net "EN_SERVIDOR=1 bash --noprofile --norc -s $1" < "$0"
fi

main() {
  cd "${APP_DIR:-/srv/emr/app}"
  local bk_root="${BACKUP_DIR:-/srv/emr/backups}" actual dir
  actual="$bk_root/deploy-actual"
  DC=(docker compose --env-file .env.server -f docker-compose.server.yml)
  if [[ -f docker-compose.actualizacion-runtime.yml ]]; then
    DC+=(-f docker-compose.actualizacion-runtime.yml)
  fi
  falla() { echo "ERROR: $*" >&2; exit 1; }
  requiere() { [[ -f "$actual/$1" ]] || falla "falta completar el paso «$2»"; }
  cont() { local id; id="$("${DC[@]}" ps -q "$1")"; [[ -n "$id" ]] || falla "no está corriendo $1"; echo "$id"; }
  salud() {
    local i
    for i in $(seq 1 30); do
      if docker exec "$(cont backend)" python -c 'import os,urllib.request as u
h=os.environ.get("DJANGO_HEALTHCHECK_HOST") or "localhost"
u.urlopen(u.Request("http://127.0.0.1:8000/api/health/",headers={"Host":h,"X-Forwarded-Proto":"https"}),timeout=5)' 2>/dev/null; then
        echo "API: responde"; return 0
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
      "${DC[@]}" build backend
      touch "$dir/preparado"; echo "LISTO. Respaldo en $dir"
      ;;
    migrar)
      requiere preparado preparar
      "${DC[@]}" run --rm -T --no-deps --entrypoint python backend manage.py migrate --plan
      "${DC[@]}" run --rm -T --no-deps --entrypoint python backend manage.py migrate --noinput
      touch "$actual/migrado"; echo LISTO
      ;;
    build-web)
      requiere migrado migrar
      rm -f "$actual/web_ok" "$actual/web_error"
      nohup setsid bash -c 'd="$1"; shift; if "$@" build nginx; then touch "$d/web_ok"; else touch "$d/web_error"; fi' \
        _ "$(readlink -f "$actual")" "${DC[@]}" > "$actual/build-web.log" 2>&1 < /dev/null &
      echo 'Build iniciado en segundo plano. Consultar con el paso «avance».'
      ;;
    avance)
      requiere build-web.log build-web
      tail -n 8 "$actual/build-web.log"
      if [[ -f "$actual/web_ok" ]]; then echo 'TERMINÓ BIEN'
      elif [[ -f "$actual/web_error" ]]; then echo 'FALLÓ: el sistema sigue con la versión anterior'
      else echo 'EN CURSO'; fi
      ;;
    activar)
      requiere web_ok build-web
      "${DC[@]}" up -d --no-deps --no-build --pull never --force-recreate backend nginx
      salud || falla 'la API no responde; correr el paso «volver»'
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
