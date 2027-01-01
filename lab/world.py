"""A throwaway copy of the whole system, with a chosen set of controls, for one attack."""

import tempfile
import time
from datetime import timedelta
from functools import cache
from pathlib import Path

from werkzeug.security import generate_password_hash

from adsrent import create_app, keys, seed, services
from adsrent.db import one
from player.agent import Agent

hashed = cache(generate_password_hash)


class World:
    def __init__(self, controls: frozenset):
        self.controls = controls
        self._folder = tempfile.TemporaryDirectory(prefix="adsrent-lab-")
        self.folder = Path(self._folder.name)
        self.app = create_app(self.folder / "portal", controls)
        self.skew = 0  # seconds the player's clock is moved forward
        self.tamper = None  # the attacker on the network: (method, path, body, status, answer) -> (status, answer)
        with self.app.app_context():
            seed.add_people(hashed)
            self.board = self._board("user1", "Board A")
            self.other_board = self._board("user1", "Board B")
            self.ad = self.book("susan", self.board, "Good ad")
            services.decide(seed.person("user1"), self.ad, "approved")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._folder.cleanup()

    def _board(self, owner: str, title: str) -> str:
        return services.add_board(seed.person(owner), {"title": title, "kind": "digital", "place": "Lab", "width": "320",
                                                       "height": "200", "price": "100"})

    def book(self, username: str, board: str, brand: str, picture: bytes | None = None) -> str:
        day = services.today()
        return services.book(seed.person(username), one("SELECT * FROM boards WHERE uid = ?", board),
                             {"brand": brand, "category": "Other", "first_day": day.isoformat(),
                              "last_day": (day + timedelta(days=2)).isoformat()},
                             picture or seed.poster(brand, "", "#204030", "#a06020", (320, 200)))

    def browser(self, username: str | None = None):
        """A browser, already signed in when a name is given."""
        client = self.app.test_client()
        with client.session_transaction() as session:
            session["csrf"] = "known"
            if username:
                with self.app.app_context():
                    session["user_id"] = seed.person(username)["id"]
        return client

    def key(self, username: str, *scopes: str) -> str:
        with self.app.app_context():
            return keys.create(seed.person(username), "Lab", list(scopes or keys.SCOPES), "7")

    def api(self, key: str, method: str, path: str, **options):
        """One API request, as a program would send it."""
        headers = {"Authorization": f"Bearer {key}", **options.pop("headers", {})}
        return self.app.test_client().open("/api/v1" + path, method=method, headers=headers, **options)

    def booking(self, key: str, **extra) -> dict:
        """A complete booking request; its picture is already uploaded."""
        day = services.today().isoformat()
        upload = self.api(key, "POST", "/uploads", data=seed.poster("Api", "", "#204030", "#a06020", (320, 200))).json["id"]
        return {"board": self.board, "upload": upload, "brand": "Api ad", "category": "Other", "first_day": day,
                "last_day": day, **extra}

    def send(self, method, path, headers, body):
        answer = self.app.test_client().open(path, method=method, headers=headers, data=body)
        status, data = answer.status_code, answer.data
        return self.tamper(method, path, body, status, data) if self.tamper else (status, data)

    def player(self, board: str | None = None) -> Agent:
        """A paired player that has fetched its playlist."""
        board = board or self.board
        with self.app.app_context():
            code = services.make_code(seed.person("user1"), one("SELECT * FROM boards WHERE uid = ?", board))
        agent = Agent(self.folder / f"player-{board}", self.send, self.controls, lambda: time.time() + self.skew)
        agent.enrol(code)
        agent.sync()
        return agent

    def value(self, sql: str, *args):
        with self.app.app_context():
            return one(sql, *args)[0]
