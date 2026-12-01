#!/bin/bash
# One person turn in the open Desktop chat, timed. Types the message, approves io_publish prompts, and waits until
# the gateway has been quiet for QUIET seconds after a model reply (Claude is done), then screenshots.
# Usage: turn.sh USER NAME "message" [MAX_SECONDS]      SHOTS=dir to choose where screenshots go
# Prints: NAME seconds model_calls tool_calls
D=$(dirname "$0")/drive.sh; export DISPLAY=:50
LOG=$HOME/lockstock-data/$1/gateway.jsonl; QUIET=${QUIET:-25}; MAX=${4:-900}
touch "$LOG"; start_lines=$(wc -l < "$LOG"); t0=$(date +%s)
xdotool windowactivate --sync "$(xdotool search --name '^Claude$' | head -1)"
$D click 940 802; sleep 0.3; $D type "$3"; sleep 0.3; $D key Return
last=$start_lines; quiet_since=$(date +%s)
while :; do
  sleep 4
  xdotool key ctrl+Return   # approve io_publish if its prompt is up (the input box is empty while Claude works)
  n=$(wc -l < "$LOG"); now=$(date +%s)
  if [ "$n" != "$last" ]; then last=$n; quiet_since=$now; fi
  tail_path=$(tail -1 "$LOG" | python3 -c 'import json,sys; print(json.loads(sys.stdin.read() or "{}").get("path",""))' 2>/dev/null)
  if [ "$n" -gt "$start_lines" ] && [ "$tail_path" = /v1/messages ] && [ $((now - quiet_since)) -ge "$QUIET" ]; then break; fi
  [ $((now - t0)) -ge "$MAX" ] && { echo "TIMEOUT"; break; }
done
$D shot "$2" >/dev/null
calls=$(tail -n +$((start_lines + 1)) "$LOG" | grep -c '"/v1/messages"'); tools=$(tail -n +$((start_lines + 1)) "$LOG" | grep -c '"/mcp')
echo "$2 $(( $(date +%s) - t0 - QUIET ))s model_calls=$calls tool_calls=$tools"
