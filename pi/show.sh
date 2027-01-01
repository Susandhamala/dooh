#!/usr/bin/env bash
# Opens the local player page full screen once the player is up.
set -euo pipefail
PAGE=http://127.0.0.1:5100
until python3 -c "import urllib.request; urllib.request.urlopen('$PAGE/now', timeout=2)" 2>/dev/null; do sleep 2; done
exec "$(command -v chromium || command -v chromium-browser)" --kiosk --noerrdialogs --no-first-run --disable-infobars \
  --password-store=basic --user-data-dir="$HOME/.local/share/adsrentcyber/browser" "$PAGE"
