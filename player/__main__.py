"""Run a screen: python -m player --code CODE, then open http://127.0.0.1:5100 full screen."""

import argparse
import json
import platform
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .agent import Agent, Rejected
from .display import Mpv

SYNC_SECONDS = 10
OFFLINE_SECONDS = 30  # wait longer between tries, so the ads keep turning
PAGE = (Path(__file__).parent / "screen.html").read_bytes()


def http(server: str):
    def send(method, path, headers, body):
        request = urllib.request.Request(server + path, data=body or None, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=5) as answer:
                return answer.status, answer.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()
    return send


def read(path: str) -> str:
    try:
        return Path(path).read_text().strip("\0\n ")
    except OSError:
        return ""


def health() -> dict:
    """Board model and temperature, where the system offers them (a Raspberry Pi does)."""
    temperature = read("/sys/class/thermal/thermal_zone0/temp")
    return {"model": read("/proc/device-tree/model") or platform.node(),
            "temperature": int(temperature) // 1000 if temperature.lstrip("-").isdigit() else None}


class Screen:
    """What the browser shows, shared between the player loop and the local web page."""

    def __init__(self, title: str):
        self.now = {"title": title, "ad": None, "brand": "", "note": ""}
        self.picture = b""


def serve(screen: Screen, port: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split("?")[0]
            kind, body = {"/": ("text/html; charset=utf-8", PAGE),
                          "/now": ("application/json", json.dumps(screen.now).encode()),
                          "/picture": ("image/jpeg", screen.picture)}.get(path, ("", b""))
            self.send_response(200 if body else 404)
            self.send_header("Content-Type", kind or "text/plain")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever, daemon=True).start()


def main() -> None:
    options = argparse.ArgumentParser(prog="python -m player", description="AdsRentCyber screen player")
    options.add_argument("--server", default="http://127.0.0.1:5050")
    options.add_argument("--code", help="pairing code from My boards (first time only)")
    options.add_argument("--folder", default="instance/player", help="where this screen keeps its key and ads")
    options.add_argument("--pair-only", action="store_true", help="pair, then stop (the installer uses this)")
    options.add_argument("--port", type=int, default=5100)
    options.add_argument("--display", choices=["browser", "mpv"], default="browser",
                         help="mpv draws on the display itself, for a computer without a desktop")
    args = options.parse_args()

    agent = Agent(args.folder, http(args.server.rstrip("/")))
    try:
        if args.code:
            agent.enrol(args.code)
    except (Rejected, OSError) as error:
        raise SystemExit(f"Could not pair: {error}")
    if not agent.enrolled:
        raise SystemExit("This screen is not paired yet. Get a code from My boards and pass --code.")

    if args.pair_only:
        print(f"Paired with {agent.state['title']}.")
        return

    screen = Screen(agent.state["title"])
    serve(screen, args.port)
    display = Mpv() if args.display == "mpv" else None
    print(f"{agent.state['title']} is showing at http://127.0.0.1:{args.port}", flush=True)

    next_sync, turn = 0.0, 0
    while True:
        if time.monotonic() >= next_sync:
            next_sync = time.monotonic() + SYNC_SECONDS
            note = ""
            try:
                try:
                    agent.sync()
                    agent.report()
                except Rejected as error:
                    note = f"Refused: {error}"
                agent.tell({**health(), "note": note, "showing": (screen.now["ad"] or "")[:36]})
            except Rejected as error:
                note = note or f"Refused: {error}"
            except OSError:
                note = "Offline, playing from this computer"
                next_sync = time.monotonic() + OFFLINE_SECONDS
            if note and note != screen.now["note"]:
                print(note, flush=True)
            screen.now = {**screen.now, "note": note}
        items = agent.playable()
        picture = None
        if items:
            item = items[turn % len(items)]
            picture = agent.picture(item)
        if not picture:
            screen.now = {**screen.now, "ad": None, "brand": ""}
            if display:
                display.show(screen.now, b"")
            time.sleep(1)
            continue
        turn += 1
        screen.picture = picture
        screen.now = {**screen.now, "ad": f"{item['ad']}-{turn}", "brand": item["brand"]}
        if display:
            display.show(screen.now, picture)
        time.sleep(item["seconds"])
        agent.played(item)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
