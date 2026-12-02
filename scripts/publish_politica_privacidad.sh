#!/usr/bin/env bash
# Publica la política de privacidad de SYNESIS móvil en URL fija (sin rebuild FE).
#
# Uso (en el server, desde /srv/emr/app o con ruta al HTML):
#   bash scripts/publish_politica_privacidad.sh
#   bash scripts/publish_politica_privacidad.sh /ruta/al/politica-privacidad-synesis-movil.html
#
# URL:
#   https://emr.icpueblodeluis.com.ar:8080/politica-privacidad
set -euo pipefail
umask 022

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${1:-$ROOT/deploy/public/politica-privacidad-synesis-movil.html}"
DEST_DIR=/srv/emr/public
DEST_FILE="$DEST_DIR/politica-privacidad-synesis-movil.html"
NGINX_CANDIDATES=(emr_nginx_server emr_nginx_prod)

if [[ ! -f "$SRC" ]]; then
  echo "No encuentro el HTML: $SRC" >&2
  exit 1
fi

sudo mkdir -p "$DEST_DIR"
sudo cp -f "$SRC" "$DEST_FILE"
sudo chmod 644 "$DEST_FILE"
sudo chown root:root "$DEST_FILE" 2>/dev/null || true

echo "Publicado: $DEST_FILE ($(wc -c < "$DEST_FILE") bytes)"

for name in "${NGINX_CANDIDATES[@]}"; do
  if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "$name"; then
    echo "Recargando nginx en contenedor $name (si el location ya está en la conf)…"
    docker exec "$name" nginx -t && docker exec "$name" nginx -s reload || true
    break
  fi
done

echo "Verificar:"
echo "  curl -sSI 'https://emr.icpueblodeluis.com.ar:8080/politica-privacidad' | head -15"
echo "Si 404/HTML de login: insertar deploy/nginx/synesis-privacidad.snippet.conf en el server{} de nginx prod y recrear/reload nginx."
