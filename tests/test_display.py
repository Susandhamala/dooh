import sys

import pytest

from player.display import IDLE, Mpv

FAKE = f"""#!{sys.executable}
import json, os, socket, sys
path = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--input-ipc-server="))
door = socket.socket(socket.AF_UNIX); door.bind(path); door.listen()
while True:
    line, _ = door.accept()
    command = json.loads(line.makefile().readline())
    shown = open(command["command"][1], "rb").read().hex() if command["command"][0] == "loadfile" else ""
    with open(os.environ["FAKE_LOG"], "a") as log: log.write(json.dumps([*command["command"], shown]) + "\\n")
    line.sendall(b'{{"event":"idle"}}\\n' + json.dumps({{"request_id": 1, "error": os.environ.get("FAKE_ERROR", "success")}}).encode() + b"\\n")
    line.close()
"""


@pytest.fixture
def mpv(tmp_path, monkeypatch):
    program = tmp_path / "mpv"
    program.write_text(FAKE)
    program.chmod(0o755)
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    made = Mpv(str(program))
    made.log = tmp_path / "log"
    yield made
    made.close()


def now(ad=None, note=""):
    return {"title": "Gate", "ad": ad, "brand": "", "note": note}


def test_shows_the_checked_bytes_then_the_empty_board(mpv):
    mpv.show(now("a-1"), b"checked")
    mpv.show(now("a-1"), b"checked")  # nothing new, nothing sent
    mpv.show(now(note="Offline $x"), b"")
    sent = mpv.log.read_text()
    assert sent.count("loadfile") == 2
    assert b"checked".hex() in sent and str(IDLE) in sent
    assert "Gate\\nOffline x" in sent


def test_starts_mpv_again_and_shows_the_ad_again(mpv):
    mpv.show(now("a-1"), b"checked")
    mpv.process.kill()
    mpv.process.wait()
    mpv.show(now("a-1"), b"checked")
    assert mpv.log.read_text().count("loadfile") == 2


def test_says_so_when_the_display_refuses(mpv, monkeypatch):
    monkeypatch.setenv("FAKE_ERROR", "error running command")
    with pytest.raises(OSError):
        mpv.show(now("a-1"), b"checked")
