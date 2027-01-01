"""A small client for the AdsRentCyber API. Needs only Python 3.10 or newer.

  export ARC_KEY="arc_..."            a key from the Developer page
  python3 examples/client.py boards
  python3 examples/client.py free BOARD_ID 2027-01-15 2027-01-20
  python3 examples/client.py book BOARD_ID ad.jpg "Himal Tea" "Food and drink" 2027-01-15 2027-01-20
  python3 examples/client.py bookings
  python3 examples/client.py report BOOKING_ID
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"{message} ({status} {code})")
        self.status, self.code = status, code


class AdsRentCyber:
    def __init__(self, server: str, key: str, tries: int = 3):
        self.base, self.key, self.tries = server.rstrip("/") + "/api/v1", key, tries

    def boards(self, **filters) -> list[dict]:
        return self.every("/boards", **filters)

    def free(self, board: str, first_day: str, last_day: str) -> dict:
        return self.call("GET", f"/boards/{board}/availability", {"first_day": first_day, "last_day": last_day})

    def book(self, board: str, picture: str, **details) -> dict:
        """Upload the picture and book. Details: brand, category, first_day, last_day and, if you like, fit."""
        with open(picture, "rb") as file:
            upload = self.call("POST", "/uploads", data=file.read(), kind="application/octet-stream")
        return self.call("POST", "/bookings", data=json.dumps({"board": board, "upload": upload["id"], **details}).encode(),
                         idempotency_key=str(uuid.uuid4()))

    def bookings(self, **filters) -> list[dict]:
        return self.every("/bookings", **filters)

    def cancel(self, booking: str) -> dict:
        return self.call("POST", f"/bookings/{booking}/cancel")

    def approve(self, booking: str) -> dict:
        return self.call("POST", f"/bookings/{booking}/approve")

    def reject(self, booking: str, reason: str) -> dict:
        return self.call("POST", f"/bookings/{booking}/reject", data=json.dumps({"reason": reason}).encode())

    def report(self, booking: str) -> dict:
        return self.call("GET", f"/bookings/{booking}/report")

    def screens(self) -> list[dict]:
        return self.every("/screens")

    def every(self, path: str, **filters) -> list[dict]:
        """All pages of a list."""
        found, page = [], 1
        while True:
            answer = self.call("GET", path, {**filters, "page": page, "per_page": 100})
            found += answer["data"]
            if not answer["data"] or len(found) >= answer["page"]["total"]:
                return found
            page += 1

    def call(self, method: str, path: str, query: dict | None = None, data: bytes | None = None,
             kind: str = "application/json", idempotency_key: str = "") -> dict:
        headers = {"Authorization": f"Bearer {self.key}"}
        if data is not None:
            headers["Content-Type"] = kind
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        address = self.base + path + (f"?{urllib.parse.urlencode(query)}" if query else "")
        # Without an answer we can't know whether it worked. Only repeat what is safe to repeat.
        safe = method == "GET" or bool(idempotency_key)
        for left in reversed(range(self.tries)):
            request = urllib.request.Request(address, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(request, timeout=20) as answer:
                    return json.load(answer)
            except urllib.error.HTTPError as error:
                if error.code == 429 and left:
                    time.sleep(int(error.headers.get("Retry-After", "5")))
                    continue
                try:
                    problem = json.load(error)["error"]
                except (ValueError, KeyError, TypeError):
                    problem = {"code": "failed", "message": "The server gave no reason"}
                raise ApiError(error.code, problem["code"], problem["message"]) from None
            except OSError:
                if not safe or not left:
                    raise
                time.sleep(1)
        raise AssertionError("unreachable")


def main() -> None:
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--server", default="http://127.0.0.1:5050")
    commands = options.add_subparsers(dest="command", required=True)
    commands.add_parser("boards")
    commands.add_parser("bookings")
    commands.add_parser("screens")
    for name, words in {"free": ["board", "first_day", "last_day"], "report": ["booking"], "cancel": ["booking"],
                        "approve": ["booking"], "reject": ["booking", "reason"],
                        "book": ["board", "picture", "brand", "category", "first_day", "last_day"]}.items():
        command = commands.add_parser(name)
        for word in words:
            command.add_argument(word)
    asked = vars(options.parse_args())
    server, command, key = asked.pop("server"), asked.pop("command"), os.environ.get("ARC_KEY")
    if not key:
        sys.exit("Put your key in ARC_KEY first: export ARC_KEY=\"arc_...\"")
    try:
        print(json.dumps(getattr(AdsRentCyber(server, key), command)(**asked), indent=2, ensure_ascii=False))
    except ApiError as error:
        sys.exit(str(error))
    except OSError as error:
        sys.exit(f"Can't reach {server}: {error}")


if __name__ == "__main__":
    main()
