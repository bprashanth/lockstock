#!/bin/bash
# Tiny helpers for driving Claude Desktop on the headless display. Usage:
#   drive.sh shot NAME            screenshot to $SHOTS/NAME.png
#   drive.sh click X Y            click at screen coords
#   drive.sh type "text"          type text into the focused field
#   drive.sh key KEYS             e.g. Return, ctrl+n
export DISPLAY=${DISPLAY:-:50}
SHOTS=${SHOTS:-$HOME/lockstock-data/shots}
mkdir -p "$SHOTS"
case "$1" in
  shot) import -window root "$SHOTS/$2.png" && echo "$SHOTS/$2.png" ;;
  click) xdotool mousemove "$2" "$3" click 1 ;;
  type) xdotool type --delay 8 -- "$2" ;;
  key) shift; xdotool key "$@" ;;
esac
