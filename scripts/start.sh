#!/bin/sh
# Starts everything on this computer:  sh scripts/start.sh [--gpu]
# --gpu runs the flood model on an NVIDIA graphics card (downloads about 2 GB more the first time)
cd "$(dirname "$0")/.." || exit 1
docker info >/dev/null 2>&1 || { echo "Docker is not running. Please start it and try again."; exit 1; }
files="-f docker-compose.yml"
[ "$1" = "--gpu" ] && files="$files -f docker-compose.gpu.yml"
[ -f models/flood_infrared.onnx ] || echo "Note: the flood model files are missing, so flood checks will not run. See models/README.md"
docker compose $files up -d --build || { echo "Starting did not work. The lines above say why."; exit 1; }
port="${PORT:-8080}"
echo
echo "Farmer portal:    http://localhost:$port"
echo "Officer portal:   http://localhost:$port/officer/"
echo "Demo logins:      docker compose exec api python -m app.cli demo-logins"
echo "Link for a phone: sh scripts/tunnel.sh"
