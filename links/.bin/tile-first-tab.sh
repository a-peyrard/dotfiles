#!/bin/bash

# Ensure Homebrew bin is in PATH (aerospace exec-and-forget may not include it)
for p in /opt/homebrew/bin /usr/local/bin; do
  [[ ":$PATH:" != *":$p:"* ]] && export PATH="$p:$PATH"
done

# Usage: tile-first-tab.sh <app-id> <workspace>
# Example: tile-first-tab.sh com.mitchellh.ghostty G
#
# AeroSpace (up to 0.21) sees each native macOS tab as a window, so on-window-detected floats all
# the app's windows; this tiles the oldest one, so the app still shares its workspace with other
# windows. Does nothing while one is tiled. Drop it, with the floating rule, once a release treats
# a tab group as one window (on AeroSpace's main branch since 2026-11-04).

APP_ID="$1"
WS="$2"

if [ -z "$APP_ID" ] || [ -z "$WS" ]; then
    echo "Usage: $0 <app-id> <workspace>"
    exit 1
fi

LOG="/tmp/aerospace-tile-first-tab.log"

# A restored window brings all its tabs at once: let AeroSpace detect them all before choosing
sleep 1

WINDOWS=$(aerospace list-windows --workspace "$WS" --app-bundle-id "$APP_ID" --format '%{window-id} %{window-layout}')
if echo "$WINDOWS" | grep -qv ' floating$'; then
    echo "$(date): $APP_ID on $WS: one already tiled" >> "$LOG"
    exit 0
fi

FIRST=$(echo "$WINDOWS" | sort -n | head -1 | cut -d' ' -f1)
aerospace layout --window-id "$FIRST" tiling
echo "$(date): $APP_ID on $WS: tiled $FIRST" >> "$LOG"
