#!/usr/bin/env bash
# Start the application and the proxy that fronts it, as one service.
#
# Caddy listens on the port Render hands the container and serves the public
# pages itself; the application runs beside it on 127.0.0.1:8501 at its own
# root, and Caddy forwards to it whatever is the application's (its reserved
# prefixes, and the root when the query names a product — deploy/Caddyfile).
# The two live and die together: when either exits, the other is stopped and the container
# ends with that exit status, so the platform restarts the pair rather than
# leaving a proxy with nothing behind it, or an application nobody can reach.
#
# The Streamlit flags are the ones the Dockerfile used to pass directly;
# only the address is new (loopback, since Caddy is the only client). disconnectedSessionTTL is how long a session outlives its
# websocket (EL-111): two hours covers an upload's worth of outages.

set -euo pipefail
cd /app

streamlit run app.py \
  --server.port=8501 \
  --server.address=127.0.0.1 \
  --server.headless=true \
  --server.runOnSave=false \
  --server.disconnectedSessionTTL=7200 \
  --client.showErrorDetails=none &
streamlit_pid=$!

caddy run --config /app/deploy/Caddyfile --adapter caddyfile &
caddy_pid=$!

stop_both() {
  kill -TERM "$streamlit_pid" "$caddy_pid" 2>/dev/null || true
}
trap stop_both TERM INT

# Wait for whichever exits first.
set +e
wait -n "$streamlit_pid" "$caddy_pid"
status=$?
set -e

stop_both
wait "$streamlit_pid" "$caddy_pid" 2>/dev/null || true
exit "$status"
