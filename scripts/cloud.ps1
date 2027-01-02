# Starts or stops the demo server in GitHub Codespaces and shows its public link:
#   powershell -ExecutionPolicy Bypass -File scripts/cloud.ps1          start it and show the link
#   powershell -ExecutionPolicy Bypass -File scripts/cloud.ps1 -Logins  also show the demo logins
#   powershell -ExecutionPolicy Bypass -File scripts/cloud.ps1 -Stop    stop it (saves the free hours, the data stays)
# Needs the GitHub CLI, logged in with the permission "codespace". The first link is always the same. Visitors see a warning
# page of GitHub once and tap "Continue". The second link is a reserve without that page, it is new after every start.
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
Write-Host "Opening the links ..."
# GitHub only knows the port after somebody connected to it once, and makes it private again after every restart
$fixed = "https://$($server.name)-8080.app.github.dev"
$connect = Start-Process gh -ArgumentList "codespace ports forward 8080:18080 -c $($server.name)" -WindowStyle Hidden -PassThru
for ($i = 0; $i -lt 15; $i++) {
  Start-Sleep 3
  $ErrorActionPreference = "SilentlyContinue"; gh codespace ports visibility 8080:public -c $server.name *> $null; $ok = $LASTEXITCODE -eq 0; $ErrorActionPreference = "Continue"
  if ($ok) { break }
}
if (-not $connect.HasExited) { Stop-Process -Id $connect.Id }
function Test-Link($address) {
  for ($i = 0; $i -lt 20; $i++) { if ("$(curl.exe -s -m 10 "$address/api/public/health")" -match '"ok":\s*true') { return $true }; Start-Sleep 3 }
  return $false
}
Write-Host ""
if (Test-Link $fixed) {
  Write-Host "Link (always the same):  $fixed"
  Write-Host "                         The first time, GitHub shows a warning page. Tap Continue."
} else { Write-Host "The fixed link does not answer. Please use the reserve link." }
if (Test-Link $link) { Write-Host "Reserve link (new):      $link" } else { Write-Host "The reserve link does not answer yet: $link" }
Write-Host "Farmer: /login   Officer: /officer/"
if ($Logins) { gh codespace ssh -c $server.name -- "cd $folder && docker compose exec -T api python -m app.cli demo-logins" }
Write-Host ""
Write-Host "It stops by itself after 4 hours without activity. Stop it yourself with -Stop to save the free hours."
