# Starts or stops the demo server in GitHub Codespaces and shows its public link:
#   powershell -ExecutionPolicy Bypass -File scripts/cloud.ps1          start it and show the link
#   powershell -ExecutionPolicy Bypass -File scripts/cloud.ps1 -Logins  also show the demo logins
#   powershell -ExecutionPolicy Bypass -File scripts/cloud.ps1 -Stop    stop it (saves the free hours, the data stays)
# Needs the GitHub CLI, logged in with the permission "codespace". The link is new after every start.
param([switch]$Stop, [switch]$Logins)
$title = "CropShield demo server"
$found = gh codespace list --json name,displayName,state
if ($LASTEXITCODE -ne 0) { Write-Host "GitHub does not answer. Are you online and logged in?  gh auth refresh -h github.com -s codespace"; exit 1 }
$server = $found | ConvertFrom-Json | ForEach-Object { $_ } | Where-Object { $_.displayName -eq $title } | Select-Object -First 1
if (-not $server) { Write-Host "There is no server named '$title' in this GitHub account."; exit 1 }
if ($Stop) {
  gh codespace stop -c $server.name
  if ($LASTEXITCODE -ne 0) { Write-Host "Stopping did not work. Stop it on https://github.com/codespaces"; exit 1 }
  Write-Host "The server is stopped. The data stays."; exit 0
}
Write-Host "Starting the server, this takes 1 to 3 minutes ..."
$folder = "/workspaces/crop-insurance-platform"
$lines = gh codespace ssh -c $server.name -- "cd $folder && timeout 120 sh -c 'until docker info >/dev/null 2>&1; do sleep 2; done'; sh scripts/start.sh >/tmp/start.log 2>&1 && sh scripts/tunnel.sh || tail -n 15 /tmp/start.log"
$link = $lines | Select-String -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' | Select-Object -First 1 | ForEach-Object { $_.Matches[0].Value }
if (-not $link) { $lines | Write-Host; Write-Host "The server did not start. Run this command once more."; exit 1 }
Write-Host "Checking the link ..."
$ready = $false
for ($i = 0; $i -lt 30 -and -not $ready; $i++) {
  try { $ready = (Invoke-WebRequest -UseBasicParsing -TimeoutSec 10 "$link/api/public/health").StatusCode -eq 200 } catch { }
  if (-not $ready) { Start-Sleep 3 }
}
if (-not $ready) { Write-Host "The link does not answer yet. Wait a minute and open it in the browser." }
Write-Host ""
Write-Host "Public link:    $link"
Write-Host "Farmer portal:  $link/login"
Write-Host "Officer portal: $link/officer/"
if ($Logins) { gh codespace ssh -c $server.name -- "cd $folder && docker compose exec -T api python -m app.cli demo-logins" }
Write-Host ""
Write-Host "It stops by itself after 4 hours without activity. Stop it yourself with -Stop to save the free hours."
