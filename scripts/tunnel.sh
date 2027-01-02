#!/bin/sh
# Makes a public HTTPS link to this computer, so that a phone can open the app:
#   sh scripts/tunnel.sh          start and show the link
#   sh scripts/tunnel.sh --stop   close the link
# Free, no account needed (Cloudflare quick tunnel). The link changes every time it is started. Everybody who has the
# link can open the login pages, so close it when you do not need it.
cd "$(dirname "$0")/.." || exit 1
[ "$1" = "--stop" ] && exec docker compose --profile tunnel rm -sf tunnel
docker compose --profile tunnel up -d --no-build tunnel || { echo "Please start the platform first: sh scripts/start.sh"; exit 1; }
# after a restart the log still holds the old link, so only what was written since the last start counts
since=$(docker inspect --format "{{.State.StartedAt}}" "$(docker compose --profile tunnel ps -q tunnel)")
i=0
while [ $i -lt 45 ]; do
  link=$(docker compose --profile tunnel logs --no-log-prefix --since "$since" tunnel | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1)
  [ -n "$link" ] && break
  i=$((i + 1)); sleep 1
done
[ -n "$link" ] || { echo "No link yet. Is this computer online? Details: docker compose --profile tunnel logs tunnel"; exit 1; }
docker compose exec -T api python -m app.cli qr "$link"
echo "Home page:      $link"
echo "Farmer portal:  $link/login"
echo "Officer portal: $link/officer/"
echo "The link can need up to a minute before it works. It stays the same until the tunnel or the computer is restarted."
