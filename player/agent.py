"""The program beside a screen. It trusts nothing it is sent until the signature and hashes agree.

It fetches the signed playlist, checks it, keeps it with its pictures on disk, and keeps playing when
the network is down, until the playlist expires.
"""

import base64
import hashlib
import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from controls import ALL

NEPAL = timezone(timedelta(hours=5, minutes=45))


class Rejected(Exception):
    """The player refused something. The screen keeps what it already trusted."""


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def verify(envelope: dict, platform_key: bytes, board: str, seen_version: int, seen_hash: str, now: float,
           controls: frozenset = ALL) -> tuple[dict, str]:
    """Check a playlist and return it with its hash, or raise Rejected."""
    try:
        payload = base64.b64decode(envelope["payload"], validate=True)
        if "signature" in controls:
            signature = base64.b64decode(envelope["signature"], validate=True)
            Ed25519PublicKey.from_public_bytes(platform_key).verify(signature, payload)
        playlist = json.loads(payload)
        digest = hashlib.sha256(payload).hexdigest()
        if "screen_binding" in controls and playlist["board"] != board:
            raise Rejected("playlist is for another board")
        if "version" in controls:
            if playlist["version"] < seen_version:
                raise Rejected("playlist is older than the last one")
            if playlist["version"] == seen_version and digest != seen_hash:
                raise Rejected("two different playlists with one version")
        if "expiry" in controls and playlist["expires_at"] <= now:
            raise Rejected("playlist has expired")
        return playlist, digest
    except InvalidSignature as error:
        raise Rejected("signature is not the platform's") from error
    except (KeyError, TypeError, ValueError) as error:
        raise Rejected("playlist is damaged") from error


def reason(answer: bytes) -> str:
    """The server's own words about what went wrong."""
    try:
        return str(json.loads(answer)["error"])[:120]
    except (KeyError, TypeError, ValueError):
        return "no reason given"


def write(path: Path, data: bytes) -> None:
    """Replace a file in one step, readable only by this account, so a power cut can't leave half of it."""
    temporary = path.with_suffix(".new")
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)


class Agent:
    """`send(method, path, headers, body)` returns (status, bytes) and raises OSError when offline."""

    def __init__(self, folder: Path | str, send, controls: frozenset = ALL, clock=time.time):
        self.folder, self.send, self.controls, self.clock = Path(folder), send, controls, clock
        (self.folder / "cache").mkdir(parents=True, exist_ok=True, mode=0o700)
        self.state = self._load("state.json", {"version": 0, "hash": ""})
        self.queue = self._load("plays.json", [])
        self.playlist = None
        envelope = self._load("playlist.json", None)
        if envelope and self.enrolled:
            try:
                self.playlist, _ = self._verify(envelope)
            except Rejected:
                pass

    @property
    def enrolled(self) -> bool:
        return "device" in self.state

    def _load(self, name: str, default):
        try:
            return json.loads((self.folder / name).read_text())
        except (FileNotFoundError, ValueError):
            return default

    def _save(self, name: str, value) -> None:
        write(self.folder / name, json.dumps(value).encode())

    def _key(self) -> Ed25519PrivateKey:
        path = self.folder / "device.key"
        if not path.exists():
            write(path, Ed25519PrivateKey.generate().private_bytes_raw())
        return Ed25519PrivateKey.from_private_bytes(path.read_bytes())

    def _verify(self, envelope: dict) -> tuple[dict, str]:
        return verify(envelope, base64.b64decode(self.state["platform_key"]), self.state["board"],
                      self.state["version"], self.state["hash"], self.clock(), self.controls)

    def request(self, method: str, path: str, body: bytes = b"") -> bytes:
        at = str(int(self.clock()))
        message = "\n".join([method, path, at, hashlib.sha256(body).hexdigest()]).encode()
        status, answer = self.send(method, path, {"X-Device": self.state["device"], "X-Time": at,
                                                  "X-Signature": b64(self._key().sign(message)),
                                                  "Content-Type": "application/json"}, body)
        if status != 200:
            raise Rejected(f"server answered {status}: {reason(answer)}")
        return answer

    def enrol(self, pairing_code: str) -> None:
        """Make a key that never leaves this machine, and pin the platform key the code names."""
        code, _, fingerprint = pairing_code.strip().partition(".")
        key = self._key()
        body = {"code": code, "public_key": b64(key.public_key().public_bytes_raw()),
                "signature": b64(key.sign(f"enrol:{code}".encode()))}
        status, answer = self.send("POST", "/device/enrol", {"Content-Type": "application/json"},
                                   json.dumps(body).encode())
        if status != 200:
            raise Rejected(f"enrolment failed: {reason(answer)}")
        given = json.loads(answer)
        if hashlib.sha256(base64.b64decode(given["platform_key"])).hexdigest()[:32] != fingerprint:
            raise Rejected("this server's key does not match the pairing code")
        self.state = {**given, "version": 0, "hash": ""}
        self._save("state.json", self.state)

    def sync(self) -> None:
        """Fetch the playlist and its missing pictures, then switch to it only if all of it checks out."""
        try:
            envelope = json.loads(self.request("GET", "/device/manifest"))
        except ValueError as error:
            raise Rejected("playlist is damaged") from error
        playlist, digest = self._verify(envelope)
        for item in playlist["items"]:
            if self.picture(item) is None:
                data = self.request("GET", f"/device/media/{item['sha256']}")
                if "file_hash" in self.controls and hashlib.sha256(data).hexdigest() != item["sha256"]:
                    raise Rejected("an ad file is not the approved one")
                write(self.folder / "cache" / f"{item['sha256']}.jpg", data)
        self.state.update(version=playlist["version"], hash=digest)
        self._save("state.json", self.state)
        self._save("playlist.json", envelope)
        self.playlist = playlist
        wanted = {f"{item['sha256']}.jpg" for item in playlist["items"]}
        for file in (self.folder / "cache").iterdir():
            if file.name not in wanted:
                file.unlink()

    def picture(self, item: dict) -> bytes | None:
        """The stored picture, if it is still exactly the approved one."""
        path = self.folder / "cache" / f"{item['sha256']}.jpg"
        data = path.read_bytes() if path.exists() else None
        if data and "file_hash" in self.controls and hashlib.sha256(data).hexdigest() != item["sha256"]:
            return None
        return data

    def playable(self) -> list[dict]:
        """What may be on the screen right now."""
        if not self.playlist or ("expiry" in self.controls and self.playlist["expires_at"] <= self.clock()):
            return []
        today = datetime.fromtimestamp(self.clock(), NEPAL).date().isoformat()
        return [item for item in self.playlist["items"]
                if item["first_day"] <= today <= item["last_day"] and self.picture(item) is not None]

    def played(self, item: dict) -> None:
        self.queue.append({"id": str(uuid.uuid4()), "ad": item["ad"], "at": int(self.clock())})
        self.queue = self.queue[-5000:]
        self._save("plays.json", self.queue)

    def tell(self, status: dict) -> None:
        """Say how this screen is doing: health, and the last thing it refused."""
        self.request("POST", "/device/status", json.dumps({**status, "version": self.state["version"]}).encode())

    def report(self) -> None:
        """Send finished plays. A batch sent twice still counts once, by its IDs."""
        while batch := self.queue[:500]:
            self.request("POST", "/device/plays", json.dumps({"plays": batch}).encode())
            self.queue = self.queue[len(batch):]
            self._save("plays.json", self.queue)
