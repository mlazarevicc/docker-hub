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
python scripts/harbor_compose.py "$harbor" > "$tmp/harbor.json"
cat > "$tmp/test.yml" <<'YAML'
services:
  proxy:
    networks:
      poc: {}
    ports:
      - "127.0.0.1:5080:8080"
networks:
  poc: {}
YAML
compose=(docker compose -p registry-adapter-ci -f docker-compose.yml -f "$tmp/harbor.json" -f "$tmp/test.yml")
trap '"${compose[@]}" down --volumes' EXIT
"${compose[@]}" up -d proxy registryctl jobservice
HARBOR_SMOKE_URL="$origin" HARBOR_SMOKE_ADMIN_PASSWORD="$password" \
  DOCKER_CONFIG="$tmp/docker-client" DJANGO_SETTINGS_MODULE=dockerhub.settings_unit DEBUG=False \
  python -m repositories.harbor_smoke
