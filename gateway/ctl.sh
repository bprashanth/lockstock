#!/bin/bash
# start|stop|restart the IO gateway in the background, tracked by a pidfile; config NAME makes a person's file.
cd "$(dirname "$0")/.."
# Settings that must survive a restart (LOCKSTOCK_PUBLIC_URL, LOCKSTOCK_ROUTES, ...), one KEY=value per line.
ENV=$HOME/.config/lockstock/gateway.env; [ -f "$ENV" ] && set -a && . "$ENV" && set +a
RUN=$HOME/lockstock-data/run; mkdir -p "$RUN"
# Python: lockstock's own .venv (uv venv && uv pip install -r requirements.txt). io's privacy code still comes from ../io.
PY=${PY:-.venv/bin/python}
stop() { [ -f "$RUN/gateway.pid" ] && kill "$(cat "$RUN/gateway.pid")" 2>/dev/null; rm -f "$RUN/gateway.pid"; sleep 1; }
start() { nohup "$PY" -I gateway/gateway.py serve --port "${PORT:-8871}" ${RAW:+--raw-log} >> "$RUN/gateway.out" 2>&1 &
          echo $! > "$RUN/gateway.pid"; sleep 1; curl -s "localhost:${PORT:-8871}/health"; echo; }
# config NAME [BUDGET_USD]: one person's Desktop file, at this gateway's public address, with the Cloudflare token.
config() { [ -n "$1" ] || { echo "usage: ctl.sh config NAME [BUDGET_USD]"; exit 2; }
           "$PY" -I gateway/gateway.py event-config "$1" --budget-usd "${2:-3}" --out "$RUN/io-$1.json"; }
case "$1" in start) start;; stop) stop;; restart) stop; start;; config) shift; config "$@";; esac
