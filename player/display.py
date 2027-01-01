"""Shows the ads straight on a display with mpv, for a Raspberry Pi without a desktop."""

import atexit
import json
import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path

IDLE = Path(__file__).parent / "idle.png"
ARGS = ["--no-config", "--idle=yes", "--force-window=yes", "--fullscreen", "--image-display-duration=inf",
        "--no-audio", "--no-osc", "--no-osd-bar", "--osd-level=1", "--osd-align-x=center", "--osd-align-y=bottom",
        "--osd-margin-y=60", "--osd-font-size=34", "--no-input-default-bindings", "--input-vo-keyboard=no",
        "--really-quiet"]


class Mpv:
    def __init__(self, program: str = "mpv"):
        # mpv gets a private copy of the bytes that were just checked, so a file changed on the card later is never shown.
        self.home = tempfile.TemporaryDirectory(prefix="adsrentcyber-", dir=os.environ.get("XDG_RUNTIME_DIR"))
        self.folder = Path(self.home.name)
        self.link = self.folder / "mpv.sock"
        self.program, self.process, self.ad, self.text, self.turn = program, None, "", None, 0
        atexit.register(self.close)

    def show(self, now: dict, picture: bytes) -> None:
        """Raises OSError when the display doesn't take it, so a play is never counted that nobody could see."""
        if self.process is None or self.process.poll() is not None:
            self._start()
        if now["ad"] != self.ad:
            path = IDLE
            if now["ad"]:
                self.turn += 1
                path = self.folder / f"ad{self.turn % 2}"
                path.write_bytes(picture)
            self._tell("loadfile", str(path), "replace")
            self.ad = now["ad"]
        text = "\n".join(filter(None, ["" if now["ad"] else now["title"], now["note"]])).replace("$", "")  # $ is a code in mpv
        if text != self.text:
            self._tell("set_property", "osd-msg1", text)
            self.text = text

    def close(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=5)

    def _start(self) -> None:
        self.link.unlink(missing_ok=True)
        self.ad, self.text = "", None
        self.process = subprocess.Popen([self.program, *ARGS, f"--input-ipc-server={self.link}"], stdin=subprocess.DEVNULL)
        for _ in range(100):
            if self.link.exists():
                return
            if self.process.poll() is not None:
                break
            time.sleep(0.1)
        raise OSError("mpv did not start")

    def _tell(self, *command: str) -> None:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as line:
            line.settimeout(5)
            line.connect(str(self.link))
            line.sendall(json.dumps({"command": command, "request_id": 1}).encode() + b"\n")
            for answer in line.makefile("rb"):
                answer = json.loads(answer)
                if answer.get("request_id") == 1 and "error" in answer:
                    if answer["error"] != "success":
                        raise OSError(f"mpv refused {command[0]}: {answer['error']}")
                    return
        raise OSError("mpv closed the line")
