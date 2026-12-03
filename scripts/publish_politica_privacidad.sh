#!/usr/bin/env bash
# Publica páginas estáticas de Play Store (privacidad + eliminar cuenta + términos) sin rebuild FE.
#
# Uso (en el server, desde /srv/emr/app):
#   bash scripts/publish_politica_privacidad.sh
#
# URLs:
#   https://emr.icpueblodeluis.com.ar:8080/politica-privacidad
#   https://emr.icpueblodeluis.com.ar:8080/eliminar-cuenta
#   https://emr.icpueblodeluis.com.ar:8080/terminos-servicio
set -euo pipefail
umask 022

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST_DIR=/srv/emr/public
NGINX_CANDIDATES=(emr_nginx_server emr_nginx_prod)

publish_one() {
  local src="$1"
  local dest_name="$2"
  local dest_file="$DEST_DIR/$dest_name"
  if [[ ! -f "$src" ]]; then
    echo "No encuentro el HTML: $src" >&2
    exit 1
  fi
  sudo mkdir -p "$DEST_DIR"
  sudo cp -f "$src" "$dest_file"
  sudo chmod 644 "$dest_file"
  sudo chown root:root "$dest_file" 2>/dev/null || true
  echo "Publicado: $dest_file ($(wc -c < "$dest_file") bytes)"
}

publish_one \
  "${1:-$ROOT/deploy/public/politica-privacidad-synesis-movil.html}" \
  "politica-privacidad-synesis-movil.html"
publish_one \
  "$ROOT/deploy/public/eliminar-cuenta-synesis-movil.html" \
  "eliminar-cuenta-synesis-movil.html"
publish_one \
  "$ROOT/deploy/public/terminos-servicio-synesis-movil.html" \
  "terminos-servicio-synesis-movil.html"

for name in "${NGINX_CANDIDATES[@]}"; do
  if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "$name"; then
    echo "Recargando nginx en contenedor $name (si el location ya está en la conf)…"
    docker exec "$name" nginx -t && docker exec "$name" nginx -s reload || true
    break
  fi
done

echo "Verificar:"
echo "  curl -sSI 'https://emr.icpueblodeluis.com.ar:8080/politica-privacidad' | head -15"
echo "  curl -sSI 'https://emr.icpueblodeluis.com.ar:8080/eliminar-cuenta' | head -15"
echo "  curl -sSI 'https://emr.icpueblodeluis.com.ar:8080/terminos-servicio' | head -15"
echo "Si 404/HTML de login: copiar deploy/nginx/nginx.emr.conf a conf.d/default.conf y nginx -s reload."
