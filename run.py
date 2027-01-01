"""python run.py            start the portal (fills in demo data the first time)
python run.py demo       the portal plus one paired screen
python run.py reset      delete this prototype's local data and start clean"""

import shutil
import signal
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


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "portal"
    if command not in ("portal", "demo", "reset"):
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

    # Passwords here are public, so this listens on this computer only.
    server = create_server(app, host="127.0.0.1", port=5050)
    threading.Thread(target=server.run, daemon=True).start()
    print("Portal: http://127.0.0.1:5050", flush=True)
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
