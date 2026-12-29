# Starts everything on this computer:  powershell -ExecutionPolicy Bypass -File scripts\start.ps1
#   -Gpu    run the flood model on an NVIDIA graphics card (downloads about 2 GB more the first time)
param([switch]$Gpu)
Set-Location (Split-Path $PSScriptRoot)
docker info *> $null
if ($LASTEXITCODE -ne 0) { Write-Host "Docker is not running. Please start Docker Desktop, wait until it is ready, and try again." -ForegroundColor Yellow; exit 1 }
$files = @("-f", "docker-compose.yml")
if ($Gpu) { $files += @("-f", "docker-compose.gpu.yml") }
if (-not (Test-Path "models\flood_infrared.onnx")) { Write-Host "Note: the flood model files are missing, so flood checks will not run. See models\README.md" -ForegroundColor Yellow }
docker compose @files up -d --build
if ($LASTEXITCODE -ne 0) { Write-Host "Starting did not work. The lines above say why." -ForegroundColor Red; exit 1 }
$port = if ($env:PORT) { $env:PORT } else { "8080" }
Write-Host ""
Write-Host "Farmer portal:  http://localhost:$port" -ForegroundColor Green
Write-Host "Officer portal: http://localhost:$port/officer/" -ForegroundColor Green
Write-Host "Demo logins:    docker compose exec api python -m app.cli demo-logins"
Write-Host "Link for a phone: powershell -ExecutionPolicy Bypass -File scripts\tunnel.ps1"
