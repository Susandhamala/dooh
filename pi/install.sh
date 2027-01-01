#!/usr/bin/env bash
# Turns a Raspberry Pi (Raspberry Pi OS, with or without desktop) into an AdsRentCyber screen.
#
#   ./pi/install.sh http://LAPTOP:5051 PAIRING-CODE   pair this Pi and start showing ads
#   ./pi/install.sh http://LAPTOP:5051                the laptop's address changed; keep the pairing
#   ./pi/install.sh --remove                          stop, and delete this Pi's key and ads
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
DATA=$HOME/.local/share/adsrentcyber
UNIT=$HOME/.config/systemd/user/adsrentcyber.service
AUTOSTART=$HOME/.config/autostart/adsrentcyber.desktop
DISPLAY_UNIT=/etc/systemd/system/adsrentcyber-display.service  # only on a Pi without a desktop

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
stop() { printf '\n%s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || stop "Run this as your normal user, without sudo."

if [ "${1:-}" = "--remove" ]; then
  systemctl --user disable --now adsrentcyber.service 2>/dev/null || true
  if [ -f "$DISPLAY_UNIT" ]; then
    sudo systemctl disable --now adsrentcyber-display.service
    sudo rm -f -- "$DISPLAY_UNIT"
    sudo systemctl daemon-reload
  fi
  rm -rf -- "$UNIT" "$AUTOSTART" "$DATA"
  systemctl --user daemon-reload
  say "Removed. Restart the Pi to close the ad window. In the portal, press Revoke for this screen."
  exit
fi

SERVER=${1:-}
CODE=${2:-}
[[ $SERVER =~ ^https?://[A-Za-z0-9.:-]+$ ]] || stop "Copy the whole command from the portal: My boards, Pair a screen."
[[ -z $CODE || $CODE =~ ^[0-9a-f]{16}\.[0-9a-f]{32}$ ]] || stop "That pairing code is not complete. Copy it again from the portal."
[ -n "$CODE" ] || [ -f "$DATA/state.json" ] || stop "This Pi is not paired yet, so it needs a pairing code from the portal."

say "1 of 4  Checking the connection to $SERVER"
ANSWER=$(python3 - "$SERVER" <<'PY'
import sys, urllib.error, urllib.request
try:
    urllib.request.urlopen(sys.argv[1] + "/device/manifest", timeout=6)
except urllib.error.HTTPError as error:
    print("ok" if error.code == 401 else f"wrong:{error.code}")
except OSError as error:
    print(f"none:{error}")
PY
)
[ "$ANSWER" = ok ] || stop "Can't reach the portal ($ANSWER).
 - On the laptop, is './start.sh pi' running?
 - Are the Pi and the laptop on the same Wi-Fi?
 - Did you allow the port in the laptop's firewall? './start.sh pi' prints the command."
if command -v timedatectl >/dev/null && [ "$(timedatectl show -p NTPSynchronized --value)" != yes ]; then
  echo "Note: this Pi's clock is not set from the internet yet. Pairing works, but ads need a clock within 2 minutes."
fi

say "2 of 4  Installing what the screen needs"
DESKTOP=yes
[ "$(systemctl get-default)" = graphical.target ] || DESKTOP=no
NEED=()
python3 -c 'import ensurepip' 2>/dev/null || NEED+=(python3-venv)
command -v chromium >/dev/null || command -v chromium-browser >/dev/null || NEED+=(chromium)
[ $DESKTOP = yes ] || command -v cage >/dev/null || NEED+=(cage)  # shows one program full screen without a desktop
if [ ${#NEED[@]} -gt 0 ]; then sudo apt-get update -q && sudo apt-get install -y -q "${NEED[@]}"; fi
[ -x .venv-player/bin/python ] || python3 -m venv .venv-player
.venv-player/bin/pip install -q -r pi/requirements.txt

mkdir -p "$DATA" "$(dirname "$UNIT")" "$(dirname "$AUTOSTART")"
chmod 700 "$DATA"
if [ -n "$CODE" ]; then
  say "3 of 4  Pairing"
  systemctl --user stop adsrentcyber.service 2>/dev/null || true
  .venv-player/bin/python -m player --server "$SERVER" --folder "$DATA" --code "$CODE" --pair-only
else
  say "3 of 4  Keeping the pairing this Pi already has"
fi

say "4 of 4  Starting the screen now and at every boot"
cat > "$UNIT" <<UNIT_FILE
[Unit]
Description=AdsRentCyber screen player

[Service]
WorkingDirectory=$ROOT
ExecStart="$ROOT/.venv-player/bin/python" -m player --server "$SERVER" --folder "$DATA"
Restart=always
RestartSec=5
NoNewPrivileges=yes

[Install]
WantedBy=default.target
UNIT_FILE
systemctl --user daemon-reload
systemctl --user enable adsrentcyber.service
systemctl --user restart adsrentcyber.service
sudo loginctl enable-linger "$USER"

# The player from the first version of this repository would fight over the display. Its files stay.
if systemctl is-enabled --quiet dooh-player.service 2>/dev/null; then
  sudo systemctl disable --now dooh-player.service
  echo "Turned off the old dooh-player. To bring it back: sudo systemctl enable --now dooh-player"
fi

if [ $DESKTOP = yes ]; then
  cat > "$AUTOSTART" <<DESKTOP_FILE
[Desktop Entry]
Type=Application
Name=AdsRentCyber screen
Exec="$ROOT/pi/show.sh"
DESKTOP_FILE
  if command -v raspi-config >/dev/null; then sudo raspi-config nonint do_blanking 1; fi  # 1 = never turn the display off
  say "Done. Restart the Pi and the ads fill the display:  sudo reboot"
else
  rm -f -- "$AUTOSTART"
  # Its own terminal (7), so the login on terminal 1 still works with a keyboard: Ctrl+Alt+F1.
  sudo tee "$DISPLAY_UNIT" >/dev/null <<DISPLAY_FILE
[Unit]
Description=AdsRentCyber ads on the display
After=systemd-user-sessions.service systemd-logind.service

[Service]
User=$USER
PAMName=login
TTYPath=/dev/tty7
TTYReset=yes
TTYVHangup=yes
StandardInput=tty-fail
StandardOutput=journal
StandardError=journal
UtmpIdentifier=tty7
UtmpMode=user
ExecStartPre=+/usr/bin/chvt 7
ExecStart=/usr/bin/cage -s -- "$ROOT/pi/show.sh"
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
DISPLAY_FILE
  sudo systemctl daemon-reload
  sudo systemctl enable adsrentcyber-display.service
  sudo systemctl restart adsrentcyber-display.service
  say "Done. The ads fill the display in a few seconds, and after every start."
  echo "What the display is doing:  journalctl -u adsrentcyber-display -f"
fi
echo "What the player is doing:  journalctl --user -u adsrentcyber -f"
