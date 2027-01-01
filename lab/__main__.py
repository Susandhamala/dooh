"""python -m lab: run the attacks and time the controls; writes docs/results/."""

import csv
import hashlib
import statistics
import time
from pathlib import Path

from adsrent import device_api, keys, security, services
from controls import ALL
from player.agent import b64, verify

from .runner import run_attacks
from .world import World

OUT = Path(__file__).parent.parent / "docs" / "results"
TIMES = 1000


def timings() -> list[dict]:
    with World(ALL) as world, world.app.app_context():
        api_key = world.key("susan")
        row = keys.find(api_key)
        envelope = services.manifest(1)
        platform = security.platform_key()
        key = security.signing_key()
        message = b"x" * 400
        picture = b"x" * 200_000
        public, signature = b64(platform), b64(key.sign(message))
        work = {
            "Sign a playlist": lambda: key.sign(message),
            "Player checks a playlist": lambda: verify(envelope, platform, world.board, 0, "", time.time()),
            "Player hashes a 200 KB picture": lambda: hashlib.sha256(picture).hexdigest(),
            "Portal checks a player's request signature": lambda: device_api.check_signature(public, signature, message),
            "Look up an API key": lambda: keys.find(api_key),
            "Count a request against its limit (with disk)": lambda: keys.count(row),
            "Write one audit entry (with disk)": lambda: security.audit("lab", "timing"),
        }
        results = []
        for name, run in work.items():
            taken = []
            for _ in range(TIMES):
                start = time.perf_counter()
                run()
                taken.append((time.perf_counter() - start) * 1000)
            results.append({"operation": name, "runs": TIMES, "median_ms": round(statistics.median(taken), 4),
                            "p95_ms": round(statistics.quantiles(taken, n=20)[18], 4)})
        return results


def save(name: str, results: list[dict]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / name, "w", newline="") as file:
        writer = csv.DictWriter(file, results[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)


if __name__ == "__main__":
    attacks = run_attacks()
    for r in attacks:
        print(f"{'STOPPED' if r['stopped'] else 'PROBLEM':8} {r['attack']}\n"
              f"         without: {r['without_evidence']}\n         with:    {r['with_evidence']}")
    print(f"\n{sum(r['stopped'] for r in attacks)} of {len(attacks)} attacks worked without their control and were stopped with it.\n")
    speed = timings()
    for r in speed:
        print(f"{r['median_ms']:9.4f} ms  {r['operation']}")
    save("attacks.csv", attacks)
    save("timings.csv", speed)
