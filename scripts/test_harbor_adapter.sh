#!/usr/bin/env bash
set -euo pipefail
umask 077

tmp=$(mktemp -d)
password=$(openssl rand -hex 24)
database_password=$(openssl rand -hex 24)
origin=http://127.0.0.1:5080
curl -fsSL https://github.com/goharbor/harbor/releases/download/v2.15.5/harbor-online-installer-v2.15.5.tgz |
  tar -xz -C "$tmp"
harbor="$tmp/harbor"
sed -e 's/^hostname:.*/hostname: harbor-ci.test/' \
    -e '/^hostname:/a external_url: http://127.0.0.1:5080' \
    -e 's/^  port: 80$/  port: 5080/' \
    -e '/^https:/,/^[^ #]/ { /^https:/d; /^  /d; }' \
    -e "s|^data_volume:.*|data_volume: $tmp/data|" \
    -e "s|^harbor_admin_password:.*|harbor_admin_password: $password|" \
    -e "s|^  password: root123$|  password: $database_password|" \
    "$harbor/harbor.yml.tmpl" > "$harbor/harbor.yml"
(cd "$harbor" && sudo ./prepare)
sudo find "$harbor/common/config" -type f -name env -exec chown "$(id -u):$(id -g)" {} +
keys="$tmp/keys"
sh scripts/generate_registry_keys.sh "$keys"
sudo chown 10001 "$keys/signing-key.pem"
gateway=http://127.0.0.1:5081
python scripts/harbor_compose.py "$harbor" --token-origin "$gateway" --token-keys "$keys" > "$tmp/harbor.json"
cat > "$tmp/test.yml" <<'YAML'
services:
  web:
    environment:
      SUPERADMIN_PASSWORD_FILE: /tmp/smoke-superadmin-password.txt
  proxy:
    networks:
      poc: {}
    ports:
      - "127.0.0.1:5080:8080"
networks:
  poc: {}
YAML
compose=(docker compose -p "registry-smoke-$(basename "$tmp" | tr A-Z a-z | tr -cd a-z0-9)" -f docker-compose.yml -f "$tmp/harbor.json" -f "$tmp/test.yml")
cleanup() {
  "${compose[@]}" down --volumes
  sudo rm -rf -- "$tmp"
}
trap cleanup EXIT
"${compose[@]}" up -d proxy registryctl jobservice
HARBOR_SMOKE_URL="$origin" HARBOR_SMOKE_ADMIN_PASSWORD="$password" \
  DOCKER_CONFIG="$tmp/docker-client" DJANGO_SETTINGS_MODULE=dockerhub.settings_unit DEBUG=False \
  python -m repositories.harbor_smoke "$gateway" "${compose[@]}"
