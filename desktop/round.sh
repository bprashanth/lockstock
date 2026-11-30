#!/bin/bash
# One refinement round in the open Desktop chat: send a message, approve io_publish when asked, screenshot.
# Usage: round.sh NAME "message" [wait-seconds]
D=$(dirname "$0")/drive.sh; export DISPLAY=:50
xdotool windowactivate --sync "$(xdotool search --name '^Claude$' | head -1)"
$D click 900 802; $D type "$2"; $D key Return
for i in $(seq 1 ${3:-24}); do
  sleep 5
  v=$(ls ~/lockstock-data/tester1/workspace/minis/*/v*.html 2>/dev/null | wc -l)
  [ "$v" != "${last:-$v}" ] && break; last=$v
  xdotool key ctrl+Return; sleep 0.5; xdotool key ctrl+Return   # approve io_publish if its prompt is up
done
sleep 25; $D shot "$1"
