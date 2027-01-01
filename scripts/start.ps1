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
# the port from .env, like docker compose does it
$port = $env:PORT
if (-not $port -and (Test-Path ".env")) { $port = (Select-String -Path ".env" -Pattern '^PORT=["\s]*(\d+)' | Select-Object -Last 1).Matches.Groups[1].Value }
if (-not $port) { $port = "8080" }
Write-Host "Waiting until the website answers ..."
$ready = $false
for ($i = 0; $i -lt 60 -and -not $ready; $i++) {
    docker compose exec -T web wget -qO /dev/null http://127.0.0.1/api/public/health *> $null
    $ready = $LASTEXITCODE -eq 0
    if (-not $ready) { Start-Sleep 2 }
}
if (-not $ready) { Write-Host "The website does not answer yet. Look at: docker compose logs api" -ForegroundColor Yellow; exit 1 }
Write-Host ""
Write-Host "Home page:      http://localhost:$port" -ForegroundColor Green
Write-Host "Farmer portal:  http://localhost:$port/login" -ForegroundColor Green
Write-Host "Officer portal: http://localhost:$port/officer/" -ForegroundColor Green
Write-Host "Demo logins:    docker compose exec api python -m app.cli demo-logins"
Write-Host "Link for a phone: powershell -ExecutionPolicy Bypass -File scripts\tunnel.ps1"
