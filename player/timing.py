"""python -m player.timing: how long this machine takes to check what it shows (for comparing a Pi with a laptop)."""

import base64
import hashlib
import json
import platform
import statistics
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .agent import b64, verify

TIMES = 1000


def main() -> None:
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw()
    items = [{"ad": "0" * 36, "brand": "Brand", "sha256": "0" * 64, "first_day": "2027-01-01", "last_day": "2027-01-31",
              "seconds": 8}] * 6
    payload = json.dumps({"board": "b", "version": 1, "issued_at": 0, "expires_at": 2**40, "items": items}).encode()
    envelope = {"payload": base64.b64encode(payload).decode(), "signature": b64(key.sign(payload))}
    picture = b"x" * 200_000
    print(f"# {platform.machine()}, Python {platform.python_version()}\noperation,runs,median_ms,p95_ms")
    for name, run in (("Player checks a playlist of 6 ads", lambda: verify(envelope, public, "b", 0, "", 0)),
                      ("Player hashes a 200 KB picture", lambda: hashlib.sha256(picture).hexdigest()),
                      ("Player signs a request", lambda: key.sign(b"x" * 120))):
        taken = []
        for _ in range(TIMES):
            start = time.perf_counter()
            run()
            taken.append((time.perf_counter() - start) * 1000)
        print(f"{name},{TIMES},{statistics.median(taken):.4f},{statistics.quantiles(taken, n=20)[18]:.4f}")


if __name__ == "__main__":
    main()
