#!/bin/sh
# Puts the platform on a public Ubuntu server with its own https address:
#   sudo sh scripts/server.sh crop.example.com
# Before: the name must point to this server, the ports 80 and 443 must be open, and the two flood model files must be
# in the folder models/ (or add --without-model). Run it again after "git pull" to update. The data stays.
set -eu
cd "$(dirname "$0")/.."
host="${1:-}"
[ -n "$host" ] || { echo "Please give the public name of this server:  sudo sh scripts/server.sh crop.example.com"; exit 1; }
[ "$(id -u)" = 0 ] || { echo "Please run it with sudo."; exit 1; }
if [ "${2:-}" != "--without-model" ]; then
  for file in flood_infrared.onnx flood_colour.onnx; do
    [ -f "models/$file" ] || { echo "models/$file is missing. Copy it first, or add --without-model."; exit 1; }
  done
fi

if ! docker compose version >/dev/null 2>&1; then
  echo "Installing Docker ..."
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq docker.io docker-buildx docker-compose-v2 >/dev/null
fi
docker info >/dev/null 2>&1 || systemctl enable --now docker

# small servers need some room while the images are built
if [ "$(awk '/^MemTotal/ {print int($2 / 1000)}' /proc/meminfo)" -lt 6000 ] && [ -z "$(tail -n +2 /proc/swaps)" ] && [ ! -e /swapfile ]; then
  if fallocate -l 3G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile; then
    echo "/swapfile none swap sw 0 0" >> /etc/fstab
  else
    rm -f /swapfile; echo "Note: no swap space could be added."
  fi
fi

# with these two lines, the plain "docker compose" commands work here as well
touch .env && chmod 600 .env
sed -i '/^SITE_HOST=/d; /^COMPOSE_FILE=/d' .env
[ -z "$(tail -c 1 .env)" ] || echo >> .env
printf 'SITE_HOST=%s\nCOMPOSE_FILE=docker-compose.yml:docker-compose.server.yml\n' "$host" >> .env

docker compose up -d --build || { echo "Starting did not work. The lines above say why."; exit 1; }
printf "Waiting for https://%s " "$host"
tries=0
until curl -fs ${CURL_OPTIONS:-} -o /dev/null -m 10 "https://$host/api/public/health"; do
  tries=$((tries + 1))
  [ "$tries" -ge 60 ] && { echo; echo "No answer yet. Is the name right, and are the ports 80 and 443 open?  docker compose logs https"; exit 1; }
  printf "."; sleep 3
done
echo; echo
echo "Home page:      https://$host"
echo "Farmer portal:  https://$host/login"
echo "Officer portal: https://$host/officer/"
echo "Demo logins:    sudo docker compose exec api python -m app.cli demo-logins"
