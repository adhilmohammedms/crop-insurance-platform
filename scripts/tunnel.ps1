# Makes a public HTTPS link to this computer, so that a phone can open the app:
#   powershell -ExecutionPolicy Bypass -File scripts\tunnel.ps1          start and show the link
#   powershell -ExecutionPolicy Bypass -File scripts\tunnel.ps1 -Stop    close the link
# Free, no account needed (Cloudflare quick tunnel). The link changes every time it is started. Everybody who has the
# link can open the login pages, so close it when you do not need it.
param([switch]$Stop)
Set-Location (Split-Path $PSScriptRoot)
if ($Stop) { docker compose --profile tunnel rm -sf tunnel; exit $LASTEXITCODE }
docker compose --profile tunnel up -d --no-build tunnel
if ($LASTEXITCODE -ne 0) { Write-Host "Please start the platform first: scripts\start.ps1" -ForegroundColor Yellow; exit 1 }
$link = $null
# after a restart the log still holds the old link, so only what was written since the last start counts
$since = docker inspect --format "{{.State.StartedAt}}" (docker compose --profile tunnel ps -q tunnel)
foreach ($i in 1..45) {
  $found = docker compose --profile tunnel logs --no-log-prefix --since $since tunnel | Select-String -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -AllMatches | Select-Object -Last 1
  if ($found) { $link = $found.Matches[0].Value; break }
  Start-Sleep -Seconds 1
}
if (-not $link) { Write-Host "No link yet. Is this computer online? Details: docker compose --profile tunnel logs tunnel" -ForegroundColor Yellow; exit 1 }
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
docker compose exec -T api python -m app.cli qr $link
Write-Host "Home page:      $link" -ForegroundColor Green
Write-Host "Farmer portal:  $link/login" -ForegroundColor Green
Write-Host "Officer portal: $link/officer/" -ForegroundColor Green
Write-Host "The link can need up to a minute before it works. It stays the same until the tunnel or the computer is restarted."
