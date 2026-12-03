#!/bin/sh
# DeerFlow web on Railway: the Next.js app on 127.0.0.1:3000 behind Caddy on $PORT.
# Either one exiting stops the container, so Railway restarts it.
set -u
: "${GATEWAY_URL:?GATEWAY_URL must point at the DeerFlow Gateway, e.g. http://gateway.railway.internal:8001}"
export GATEWAY_URL="${GATEWAY_URL%/}"
export DEER_FLOW_INTERNAL_GATEWAY_BASE_URL="$GATEWAY_URL"
export NODE_ENV=production HOSTNAME=127.0.0.1

cd /app/frontend
node node_modules/next/dist/bin/next start -H 127.0.0.1 -p 3000 &
next_pid=$!
caddy run --config /etc/caddy/Caddyfile --adapter caddyfile &
caddy_pid=$!

trap 'kill -TERM "$next_pid" "$caddy_pid" 2>/dev/null' TERM INT
# Wait until either exits, then stop the other.
while kill -0 "$next_pid" 2>/dev/null && kill -0 "$caddy_pid" 2>/dev/null; do
  sleep 2
done
kill -TERM "$next_pid" "$caddy_pid" 2>/dev/null
wait
exit 1
