"""./start.sh             the portal plus one screen on this computer
./start.sh portal      the portal only
./start.sh lan [IP]    all of it, and a secret link that opens the portal on your other computers
./start.sh pi [IP]     the portal, and a door on your Wi-Fi or LAN for Raspberry Pi screens
./start.sh reset       delete this prototype's local data and start clean"""

import hmac
import ipaddress
import shutil
import signal
import socket
import subprocess
import sys
import threading
from pathlib import Path

from http.cookies import CookieError, SimpleCookie

from waitress import create_server

from adsrent import create_app, services
from adsrent.db import one
from adsrent.security import secret_file
from adsrent.seed import person, refresh, seed

ROOT = Path(__file__).parent
DATA = ROOT / "instance"
PORTAL_PORT = 5050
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


def link_only(app, key: str):
    """The whole portal, for browsers that opened the secret link once. The demo passwords alone are not enough."""
    def door(environ, start_response):
        path = environ.get("PATH_INFO", "")
        if path.startswith("/open/") and hmac.compare_digest(path[6:].encode("latin-1"), key.encode()):
            start_response("303 See Other", [("Location", "/"), ("Referrer-Policy", "no-referrer"), (
                "Set-Cookie", f"adsrentcyber_link={key}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax")])
            return [b""]
        try:
            cookie = SimpleCookie(environ.get("HTTP_COOKIE", "")).get("adsrentcyber_link")
        except CookieError:
            cookie = None
        known = cookie is not None and hmac.compare_digest(cookie.value.encode(), key.encode())
        # Screens sign their requests and programs carry an API key, so those two need no link.
        if known or path.startswith(("/device/", "/api/v1/")):
            return app(environ, start_response)
        start_response("403 Forbidden", [("Content-Type", "text/plain; charset=utf-8")])
        return ["Open the secret link that ./start.sh lan printed.\n".encode()]
    return door


def listen(app, host: str, port: int) -> None:
    try:
        server = create_server(app, host=host, port=port)
    except OSError as error:
        raise SystemExit(f"Can't listen on {host}:{port}: {error.strerror}. Is it already running?")
    threading.Thread(target=server.run, daemon=True).start()


def check_private(address: str) -> None:
    try:
        if not ipaddress.ip_address(address).is_private:
            raise SystemExit("Use this computer's address on your own Wi-Fi or LAN.")
    except ValueError:
        raise SystemExit(f"{address} is not an IP address.")


def open_portal(app, address: str) -> None:
    key = secret_file(DATA / "link.key").hex()[:16]
    listen(link_only(app, key), address, PORTAL_PORT)
    print(f"\nOn your other computers open:  http://{address}:{PORTAL_PORT}/open/{key}\n"
          "Keep this link to yourself: whoever has it can use the demo accounts.\n"
          f"Programs with an API key use:  http://{address}:{PORTAL_PORT}/api/v1\n")


def open_door(app, address: str) -> None:
    listen(players_only(app), address, DOOR_PORT)
    app.config["PLAYER_DOOR"] = f"http://{address}:{DOOR_PORT}"
    print(f"Raspberry Pi screens connect to {app.config['PLAYER_DOOR']} (nothing else is open there).")
    if shutil.which("ufw"):
        network = ipaddress.ip_network(f"{address}/24", strict=False)
        print("If another computer or a Pi can't connect, let them through the firewall once:\n"
              f"  sudo ufw allow from {network} to any port {PORTAL_PORT},{DOOR_PORT} proto tcp")


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "demo"
    if command not in ("portal", "demo", "lan", "pi", "reset"):
        raise SystemExit(__doc__)
    if command == "reset":
        shutil.rmtree(DATA, ignore_errors=True)
        print("Local data deleted.")
        return

    app = create_app(DATA)
    with app.app_context():
        seed()
        refresh()
        code = None
        if command in ("demo", "lan") and not (DATA / "player" / "state.json").exists():
            code = services.make_code(person("user1"), one("SELECT * FROM boards ORDER BY id LIMIT 1"))

    # Passwords here are public, so the pages are for this computer only.
    listen(app, "127.0.0.1", PORTAL_PORT)
    print("Portal: http://127.0.0.1:5050", flush=True)
    if command in ("lan", "pi"):
        address = sys.argv[2] if len(sys.argv) > 2 else lan_address()
        check_private(address)
        if command == "lan":
            open_portal(app, address)
        open_door(app, address)
    sys.stdout.flush()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # so a plain kill also stops the screen
    screen = None
    if command in ("demo", "lan"):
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
