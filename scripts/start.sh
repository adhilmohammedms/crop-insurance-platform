#!/bin/sh
# Starts everything on this computer:  sh scripts/start.sh [--gpu]
# --gpu runs the flood model on an NVIDIA graphics card (downloads about 2 GB more the first time)
cd "$(dirname "$0")/.." || exit 1
docker info >/dev/null 2>&1 || { echo "Docker is not running. Please start it and try again."; exit 1; }
files="-f docker-compose.yml"
[ "$1" = "--gpu" ] && files="$files -f docker-compose.gpu.yml"
[ -f models/flood_infrared.onnx ] || echo "Note: the flood model files are missing, so flood checks will not run. See models/README.md"
docker compose $files up -d --build || { echo "Starting did not work. The lines above say why."; exit 1; }
# the port from .env, like docker compose does it
[ -n "$PORT" ] || PORT=$(sed -n 's/^PORT=[" ]*\([0-9]*\).*/\1/p' .env 2>/dev/null | tail -n 1)
port="${PORT:-8080}"
printf "Waiting until the website answers "
tries=0
until docker compose exec -T web wget -qO /dev/null http://127.0.0.1/api/public/health 2>/dev/null; do
  tries=$((tries + 1))
  [ "$tries" -ge 60 ] && { echo; echo "The website does not answer yet. Look at: docker compose logs api"; exit 1; }
  printf "."; sleep 2
done
echo
echo
echo "Home page:        http://localhost:$port"
echo "Farmer portal:    http://localhost:$port/login"
echo "Officer portal:   http://localhost:$port/officer/"
echo "Demo logins:      docker compose exec api python -m app.cli demo-logins"
echo "Link for a phone: sh scripts/tunnel.sh"
