"""./start.sh             the portal plus one screen on this computer
./start.sh portal      the portal only
./start.sh pi [IP]     the portal, and a door on your Wi-Fi or LAN for Raspberry Pi screens
./start.sh reset       delete this prototype's local data and start clean"""

import ipaddress
import shutil
import signal
import socket
import subprocess
import sys
import threading
from pathlib import Path

from waitress import create_server

from adsrent import create_app, services
from adsrent.db import one
from adsrent.seed import person, seed

ROOT = Path(__file__).parent
DATA = ROOT / "instance"
DOOR_PORT = 5051


def lan_address() -> str:
    """This computer's address on the network it reaches the internet through. Sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            return probe.getsockname()[0]
        except OSError:
            raise SystemExit("This computer is not on a network. Join the same Wi-Fi as the Pi, then try again.")


def players_only(app):
    """The same portal with every page cut off: only what a player needs. The pages have public demo passwords."""
    def door(environ, start_response):
        if environ.get("PATH_INFO", "").startswith("/device/"):
            return app(environ, start_response)
        start_response("404 Not Found", [("Content-Type", "text/plain")])
        return [b"Only screens can use this address.\n"]
    return door


def listen(app, host: str, port: int) -> None:
    try:
        server = create_server(app, host=host, port=port)
    except OSError as error:
        raise SystemExit(f"Can't listen on {host}:{port}: {error.strerror}. Is it already running?")
    threading.Thread(target=server.run, daemon=True).start()


def open_door(app, address: str) -> None:
    try:
        if not ipaddress.ip_address(address).is_private:
            raise SystemExit("Use this computer's address on your own Wi-Fi or LAN.")
    except ValueError:
        raise SystemExit(f"{address} is not an IP address.")
    listen(players_only(app), address, DOOR_PORT)
    app.config["PLAYER_DOOR"] = f"http://{address}:{DOOR_PORT}"
    print(f"Raspberry Pi screens connect to {app.config['PLAYER_DOOR']} (nothing else is open there).")
    if shutil.which("ufw"):
        network = ipaddress.ip_network(f"{address}/24", strict=False)
        print("If a Pi can't connect, let it through the firewall once:\n"
              f"  sudo ufw allow from {network} to any port {DOOR_PORT} proto tcp")


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "demo"
    if command not in ("portal", "demo", "pi", "reset"):
        raise SystemExit(__doc__)
    if command == "reset":
        shutil.rmtree(DATA, ignore_errors=True)
        print("Local data deleted.")
        return

    app = create_app(DATA)
    with app.app_context():
        seed()
        code = None
        if command == "demo" and not (DATA / "player" / "state.json").exists():
            code = services.make_code(person("user1"), one("SELECT * FROM boards ORDER BY id LIMIT 1"))

    # Passwords here are public, so the pages are for this computer only.
    listen(app, "127.0.0.1", 5050)
    print("Portal: http://127.0.0.1:5050", flush=True)
    if command == "pi":
        open_door(app, sys.argv[2] if len(sys.argv) > 2 else lan_address())
    sys.stdout.flush()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # so a plain kill also stops the screen
    screen = None
    if command == "demo":
        screen = subprocess.Popen([sys.executable, "-m", "player", "--folder", str(DATA / "player"),
                                   *(["--code", code] if code else [])], cwd=ROOT)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        if screen:
            screen.terminate()


if __name__ == "__main__":
    main()
