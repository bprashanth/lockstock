#!/bin/bash
# start|stop|restart the IO gateway in the background, tracked by a pidfile.
cd "$(dirname "$0")/.."
RUN=$HOME/lockstock-data/run; mkdir -p "$RUN"
PY=${PY:-../io/desktop/.venv/bin/python}
stop() { [ -f "$RUN/gateway.pid" ] && kill "$(cat "$RUN/gateway.pid")" 2>/dev/null; rm -f "$RUN/gateway.pid"; sleep 1; }
start() { nohup "$PY" -I gateway/gateway.py serve --port "${PORT:-8871}" ${RAW:+--raw-log} >> "$RUN/gateway.out" 2>&1 &
          echo $! > "$RUN/gateway.pid"; sleep 1; curl -s "localhost:${PORT:-8871}/health"; echo; }
case "$1" in start) start;; stop) stop;; restart) stop; start;; esac
