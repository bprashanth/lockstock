#!/bin/bash
# Runs stock Claude Desktop on a headless display (Xvfb) with its own dbus session and an unlocked,
# empty-password keyring, so no unlock prompt blocks the window. For testing on the DGX only.
export DISPLAY=${DISPLAY:-:50}
KR=${LOCKSTOCK_KEYRING_DIR:-$HOME/.local/share/lockstock-desktop-keyring}
mkdir -p "$KR/keyrings"
exec dbus-run-session -- bash -c '
  export XDG_DATA_HOME="'"$KR"'"
  eval "$(printf "" | gnome-keyring-daemon --unlock --components=secrets --daemonize)"
  export GNOME_KEYRING_CONTROL
  exec /usr/lib/claude-desktop/claude-desktop "$@"' _ "$@"
