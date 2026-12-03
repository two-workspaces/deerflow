#!/bin/sh
# DeerFlow Gateway on Railway. prepare.py checks the variables, writes config.yaml, checks the
# model key and creates the first admin; then the Gateway starts on a dual-stack socket. When
# a variable is wrong, or the Gateway stops before it first answers /health, a notice page
# takes its place (health 200, everything else 503 with what to fix) instead of a crash loop.
# A crash after that (say, out of memory in a run) exits, and Railway restarts the Gateway.
set -u

# Railway passes unset template variables as empty strings; treat them as unset.
for v in LLM_API_KEY LLM_BASE_URL LLM_MODEL LLM_MAX_TOKENS TAVILY_API_KEY JINA_API_KEY \
         ADMIN_EMAIL ADMIN_PASSWORD ADMIN_PASSWORD_RESET ALLOW_SIGNUP AUTH_JWT_SECRET \
         DEER_FLOW_CREDENTIALS_KEY DEER_FLOW_INTERNAL_AUTH_TOKEN GATEWAY_CORS_ORIGINS AUTH_TRUSTED_PROXIES; do
  eval "[ -n \"\${$v:-}\" ] || unset $v"
done
unset DEER_FLOW_AUTH_DISABLED
export DEER_FLOW_ENV=production

cd /app/backend || exit 1
mkdir -p "$DEER_FLOW_HOME"

if ! python /app/railway/prepare.py; then
  exec python /app/railway/notice.py
fi

rm -f /tmp/railway-ready
python /app/railway/serve.py &
pid=$!
stopping=0
trap 'stopping=1; kill -TERM "$pid" 2>/dev/null' TERM INT
wait "$pid"; rc=$?
[ "$stopping" = 1 ] && { wait "$pid"; exit $?; }
if [ ! -e /tmp/railway-ready ] && [ "$rc" -ne 0 ]; then
  if [ "$rc" -eq 137 ]; then
    echo "The Gateway ran out of memory while starting. Give the Gateway service at least 1 GB of memory (Settings, Resource limits), then redeploy." > /tmp/railway-notice.txt
  fi
  echo "railway: the Gateway exited with $rc before it was ready; serving the notice page" >&2
  exec python /app/railway/notice.py
fi
[ "$rc" -eq 137 ] && echo "railway: the Gateway was killed, most likely out of memory; Railway restarts it. It needs 1 GB." >&2
exit "$rc"
