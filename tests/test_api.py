import json
import re
import threading
from datetime import timedelta

import pytest

from adsrent import keys, seed, services
from adsrent.db import db, one

PICTURE = seed.poster("Test", "", "#204030", "#a06020", (320, 200))


def book(world, key, name="first-booking", **extra):
    return world.api(key, "POST", "/bookings", json=world.booking(key, **extra), headers={"Idempotency-Key": name})


def code(answer):
    return answer.json["error"]["code"]


# --- keys ---

def test_key_is_shown_once_and_only_its_hash_is_kept(world):
    browser = world.browser("susan")
    page = browser.post("/developer", data={"csrf": "known", "name": "Shop", "scopes": ["boards:read"], "days": "30"}).text
    key = re.search(r"arc_[\w-]{43}", page)[0]
    assert key not in browser.get("/developer").text
    with world.app.app_context():
        everything = "\n".join(db().iterdump())
    assert key not in everything and key[4:] not in everything
    assert world.api(key, "GET", "/boards").status_code == 200
    assert world.value("SELECT last_used FROM api_keys")


@pytest.mark.parametrize("form", [{"name": ""}, {"scopes": []}, {"scopes": ["boards:read", "root"]}, {"days": "9999"}, {"days": ""}])
def test_bad_keys_are_not_made(world, form):
    world.browser("susan").post("/developer", data={"csrf": "known", "name": "Shop", "scopes": ["boards:read"], "days": "30", **form})
    assert world.value("SELECT COUNT(*) FROM api_keys") == 0


def test_limits_on_keys(world):
    for _ in range(keys.MAX_KEYS):
        world.key("susan")
    with pytest.raises(services.Refused):
        world.key("susan")
    with pytest.raises(services.Refused):
        world.key("dhamala")


def test_only_the_owner_revokes_a_key(world):
    key = world.key("susan")
    uid = world.value("SELECT uid FROM api_keys")
    world.browser("user2").post(f"/developer/{uid}/revoke", data={"csrf": "known"})
    assert world.api(key, "GET", "/boards").status_code == 200
    world.browser("susan").post(f"/developer/{uid}/revoke", data={"csrf": "known"})
    assert world.api(key, "GET", "/boards").status_code == 401


@pytest.mark.parametrize("change", ["UPDATE api_keys SET expires_at = 1", "UPDATE users SET active = 0 WHERE username = 'susan'",
                                    "UPDATE users SET role = 'superadmin' WHERE username = 'susan'"])
def test_expired_keys_and_closed_accounts_are_refused(world, change):
    key = world.key("susan")
    with world.app.app_context():
        db().execute(change)
    assert world.api(key, "GET", "/boards").status_code == 401


@pytest.mark.parametrize("header", ["", "Bearer", "Bearer ", "Bearer arc_wrong", "Basic abc", "Bearer \xe9"])
def test_requests_without_a_working_key(world, header):
    answer = world.app.test_client().get("/api/v1/boards", headers={"Authorization": header})
    assert answer.status_code == 401 and code(answer) == "bad_key" and answer.headers["WWW-Authenticate"] == "Bearer"


def test_a_browser_sign_in_does_not_open_the_api(world):
    browser = world.browser("susan")
    assert browser.get("/api/v1/bookings").status_code == 401
    assert browser.post(f"/api/v1/bookings/{world.ad}/cancel").status_code == 401


def test_rate_limit_is_per_key_and_resets(world):
    busy, other = world.key("susan"), world.key("susan")
    with world.app.app_context():
        world.api(busy, "GET", "/boards")
        db().execute("UPDATE api_usage SET used = 60, minute = minute + 1")  # one minute ahead, so the test can't cross it
        import adsrent.keys as module
        real = module.time.time
        module.time = type("Clock", (), {"time": staticmethod(lambda: real() + 60)})
        try:
            answer = world.api(busy, "GET", "/boards")
            assert answer.status_code == 429 and code(answer) == "too_many_requests"
            assert 1 <= int(answer.headers["Retry-After"]) <= 60
            assert world.api(other, "GET", "/boards").status_code == 200
            module.time.time = staticmethod(lambda: real() + 120)
            answer = world.api(busy, "GET", "/boards")
            assert answer.status_code == 200 and answer.headers["RateLimit-Remaining"] == "59"
        finally:
            import time
            module.time = time


# --- every scope on every address ---

CALLS = [("GET", "/boards", "boards:read"), ("GET", "/boards/x", "boards:read"), ("GET", "/boards/x/availability", "boards:read"),
         ("POST", "/uploads", "bookings:write"), ("POST", "/bookings", "bookings:write"), ("GET", "/bookings", "bookings:write"),
         ("GET", "/bookings?as=owner", "approvals:write"), ("GET", "/bookings/x", "bookings:write"),
         ("POST", "/bookings/x/cancel", "bookings:write"), ("POST", "/bookings/x/approve", "approvals:write"),
         ("POST", "/bookings/x/reject", "approvals:write"), ("GET", "/bookings/x/report", "reports:read"),
         ("GET", "/screens", "reports:read")]


@pytest.mark.parametrize("method,path,scope", CALLS)
def test_every_call_needs_its_scope(world, method, path, scope):
    others = [name for name in keys.SCOPES if name != scope and not (path == "/bookings/x" and name == "approvals:write")]
    assert code(world.api(world.key("susan", *others), method, path)) == "missing_scope"
    answer = world.api(world.key("susan", scope), method, path)
    assert answer.status_code != 403


def test_reading_a_request_for_your_board_needs_the_owner_scope(world):
    assert world.api(world.key("user1", "bookings:write"), "GET", f"/bookings/{world.ad}").status_code == 403
    assert world.api(world.key("user1", "approvals:write"), "GET", f"/bookings/{world.ad}").json["advertiser"] == "Susan"


# --- booking ---

def test_book_approve_and_report(world):
    advertiser, owner = world.key("susan"), world.key("user1")
    made = book(world, advertiser)
    assert made.status_code == 201 and made.json["status"] == "pending" and made.json["total"] == 100
    assert "advertiser" not in made.json
    uid = made.json["id"]
    assert [ad["id"] for ad in world.api(owner, "GET", "/bookings?as=owner&status=pending").json["data"]] == [uid]
    assert world.api(advertiser, "POST", f"/bookings/{uid}/approve").json["error"]["code"] == "refused"
    assert world.api(owner, "POST", f"/bookings/{uid}/approve").json["status"] == "approved"
    agent = world.player()
    for item in agent.playable():
        agent.played(item)
    agent.report()
    report = world.api(advertiser, "GET", f"/bookings/{uid}/report").json
    assert report["plays"] == 1 and report["days"] == [{"date": services.today().isoformat(), "plays": 1}]
    with world.app.app_context():
        assert "API key arc_" in one("SELECT detail FROM audit WHERE action = 'ad.approved' AND target = ?", uid)["detail"]
        from adsrent.security import broken_audit_entry
        assert broken_audit_entry() is None


def test_reject_and_cancel(world):
    advertiser, owner = world.key("susan"), world.key("user1")
    first, second = book(world, advertiser, "booking-1").json["id"], book(world, advertiser, "booking-2").json["id"]
    assert code(world.api(owner, "POST", f"/bookings/{first}/reject", json={})) == "missing_field"
    assert world.api(owner, "POST", f"/bookings/{first}/reject", json={"reason": "Too dark"}).json["reason"] == "Too dark"
    assert world.api(advertiser, "POST", f"/bookings/{second}/cancel").json["status"] == "cancelled"
    assert code(world.api(advertiser, "POST", f"/bookings/{second}/cancel")) == "refused"


def test_strangers_learn_nothing(world):
    stranger = world.key("user2")
    for method, path, body in [("GET", "", None), ("POST", "/cancel", None), ("POST", "/approve", None),
                               ("POST", "/reject", {"reason": "x"}), ("GET", "/report", None)]:
        real = world.api(stranger, method, f"/bookings/{world.ad}{path}", json=body)
        missing = world.api(stranger, method, f"/bookings/none{path}", json=body)
        assert real.status_code == missing.status_code == 404 and real.data == missing.data
    assert world.api(stranger, "GET", "/bookings").json["data"] == []
    assert world.value("SELECT status FROM ads WHERE uid = ?", world.ad) == "approved"


def test_idempotency(world):
    key = world.key("susan")
    request = world.booking(key)
    send = lambda name, body: world.api(key, "POST", "/bookings", json=body, headers={"Idempotency-Key": name})  # noqa: E731
    first, again = send("same-name", request), send("same-name", request)
    assert first.json == again.json and again.headers["Idempotency-Replayed"] == "true"
    assert code(send("same-name", {**request, "brand": "Other"})) == "idempotency_key_reused"
    assert send("other-name", request).json["id"] != first.json["id"]
    assert code(world.api(key, "POST", "/bookings", json=request)) == "idempotency_key_needed"
    # names belong to one person, and a refused request can be corrected and sent again
    assert send("fix-me-please", {**request, "brand": " "}).status_code == 422
    assert send("fix-me-please", request).status_code == 201
    other = world.key("user2")
    assert book(world, other, "same-name").json["id"] != first.json["id"]


def test_the_same_request_at_the_same_moment_books_once(world):
    key = world.key("susan")
    request, answers = world.booking(key), []
    def send():
        answers.append(world.api(key, "POST", "/bookings", json=request, headers={"Idempotency-Key": "same-moment"}).json.get("id"))
    threads = [threading.Thread(target=send) for _ in range(5)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert len(answers) == 5 and len(set(answers)) == 1 and answers[0]


@pytest.mark.parametrize("change,expected", [
    ({"price": "1"}, "unknown_field"), ({"brand": 5}, "bad_field"), ({"brand": None}, "bad_field"), ({"brand": "\ud800"}, "bad_field"), ({"category": "Nope"}, "refused"),
    ({"first_day": "soon"}, "refused"), ({"upload": "none"}, "refused"), ({"board": "none"}, "not_found")])
def test_bad_bookings(world, change, expected):
    assert code(book(world, world.key("susan"), **change)) == expected
    assert world.value("SELECT COUNT(*) FROM ads") == 1


@pytest.mark.parametrize("data", ["", "[]", "null", "{", '"text"', "[" * 100000])
def test_damaged_json(world, data):
    answer = world.api(world.key("susan"), "POST", "/bookings", data=data, headers={
        "Idempotency-Key": "damaged-json", "Content-Type": "application/json"})
    assert answer.status_code == 400 and code(answer) == "bad_json"


# --- pictures ---

def test_uploads_are_checked_private_and_limited(world):
    key = world.key("susan")
    assert code(world.api(key, "POST", "/uploads", data=b"<script>")) == "bad_picture"
    assert world.api(key, "POST", "/uploads", data=b"x" * (9 * 1024 * 1024 + 1)).status_code == 413
    request = world.booking(key)
    answer = world.api(world.key("user2"), "POST", "/bookings", json=request, headers={"Idempotency-Key": "not-my-picture"})
    assert code(answer) == "refused"
    with world.app.app_context():
        susan = seed.person("susan")
        for _ in range(services.MAX_UPLOADS - 1):
            services.add_upload(susan, PICTURE)
        with pytest.raises(services.Refused):
            services.add_upload(susan, PICTURE)
        db().execute("UPDATE uploads SET created_at = 1")
        services.add_upload(susan, PICTURE)  # old ones are gone, with their files
        assert len(list((world.folder / "portal" / "uploads").iterdir())) == 1


# --- lists and boards ---

def test_pages_and_filters(world):
    key = world.key("susan")
    answer = world.api(key, "GET", "/boards?per_page=1&page=2").json
    assert answer["page"] == {"number": 2, "size": 1, "total": 2} and answer["data"][0]["title"] == "Board B"
    assert world.api(key, "GET", "/boards?page=9").json["data"] == []
    assert world.api(key, "GET", "/boards?kind=print").json["data"] == []
    for bad in ("per_page=101", "page=0", "page=x", "kind=neon", "colour=red", "first_day=soon"):
        assert world.api(key, "GET", f"/boards?{bad}").status_code == 422, bad


def test_availability(world):
    day = services.today()
    path = f"/boards/{world.board}/availability?first_day={day}&last_day={day + timedelta(days=3)}"
    answer = world.api(world.key("susan"), "GET", path).json
    assert answer["total"] == 400 and answer["available"]
    assert [at["places_left"] for at in answer["days"]] == [5, 5, 5, 6]


def test_hidden_boards_stay_hidden(world):
    with world.app.app_context():
        db().execute("UPDATE boards SET active = 0 WHERE uid = ?", (world.board,))
    key = world.key("susan")
    assert world.api(key, "GET", f"/boards/{world.board}").status_code == 404
    assert code(book(world, key)) == "not_found"


def test_screens_are_the_owners_only(world):
    agent = world.player()
    agent.tell({"model": "Pi", "temperature": 40, "note": "", "showing": world.ad})
    mine = world.api(world.key("user1"), "GET", "/screens").json
    assert mine["data"][0]["state"] == "online" and mine["data"][0]["showing"]["brand"] == "Good ad"
    assert world.api(world.key("susan"), "GET", "/screens").json["data"] == []


# --- errors, the OpenAPI file, the door and the client ---

def test_every_error_is_json(world):
    key = world.key("susan")
    for method, path, status in [("GET", "/nothing", 404), ("POST", "/nothing", 404), ("DELETE", "/boards", 405)]:
        answer = world.api(key, method, path)
        assert answer.status_code == status and set(answer.json["error"]) == {"code", "message"}


def test_a_crash_says_nothing_about_the_inside(world, monkeypatch):
    def crash(*_, **__):
        raise RuntimeError("secret detail")
    monkeypatch.setattr(services, "find_boards", crash)
    answer = world.api(world.key("susan"), "GET", "/boards")
    assert answer.status_code == 500 and code(answer) == "failed" and b"secret" not in answer.data


def test_openapi_lists_exactly_what_exists(world):
    described = json.loads(world.app.test_client().get("/api/v1/openapi.json").data)
    told = {(method.upper(), path) for path, methods in described["paths"].items() for method in methods}
    real = {(method, re.sub(r"<\w+>", "{id}", rule.rule).removeprefix("/api/v1"))
            for rule in world.app.url_map.iter_rules() if rule.endpoint.startswith("api.")
            for method in rule.methods - {"HEAD", "OPTIONS"}}
    assert told == real - {("GET", "/openapi.json")}
    scopes = {scope for methods in described["paths"].values() for call in methods.values()
              for need in call["security"] for scope in need["key"]}
    assert scopes == set(keys.SCOPES)
    fields = described["components"]["schemas"]["NewBooking"]
    from adsrent.api import BOOKING_FIELDS
    assert set(fields["properties"]) == set(BOOKING_FIELDS)
    assert set(fields["required"]) == {name for name, needed in BOOKING_FIELDS.items() if needed}
    assert fields["properties"]["category"]["enum"] == services.CATEGORIES


def test_answers_match_the_openapi_file(world):
    schemas = world.app.test_client().get("/api/v1/openapi.json").json["components"]["schemas"]
    owner, agent = world.key("user1"), world.player()
    agent.tell({"model": "Pi", "temperature": 40, "note": "", "showing": world.ad})
    day = services.today()
    seen = {"Board": world.api(owner, "GET", f"/boards/{world.board}").json,
            "Booking": world.api(owner, "GET", f"/bookings/{world.ad}").json,
            "Report": world.api(owner, "GET", f"/bookings/{world.ad}/report").json,
            "Screen": world.api(owner, "GET", "/screens").json["data"][0],
            "Availability": world.api(owner, "GET", f"/boards/{world.board}/availability?first_day={day}&last_day={day}").json,
            "Upload": world.api(owner, "POST", "/uploads", data=PICTURE).json,
            "Error": world.api(owner, "GET", "/boards/none").json}
    for name, answer in seen.items():
        assert set(answer) == set(schemas[name]["properties"]), name


def test_the_network_portal_lets_keys_through_but_not_strangers(world):
    import run
    from werkzeug.test import Client
    outside = Client(run.link_only(world.app, "k" * 16))
    assert outside.get("/api/v1/boards").status_code == 401
    assert outside.get("/api/v1/boards", headers={"Authorization": f"Bearer {world.key('susan')}"}).status_code == 200
    assert outside.get("/developer").status_code == 403
    assert outside.get("/api/v1/../../developer").status_code in (403, 404)
    assert Client(run.players_only(world.app)).get("/api/v1/boards").status_code == 404


def test_the_sample_client(world, tmp_path):
    from waitress import create_server

    from examples.client import AdsRentCyber, ApiError
    server = create_server(world.app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    try:
        api = AdsRentCyber(f"http://127.0.0.1:{server.effective_port}", world.key("susan"))
        (tmp_path / "ad.png").write_bytes(PICTURE)
        day = services.today().isoformat()
        assert api.free(api.boards()[0]["id"], day, day)["available"]
        made = api.book(world.board, tmp_path / "ad.png", brand="Client", category="Other", first_day=day, last_day=day)
        assert [ad["id"] for ad in api.bookings(status="pending")] == [made["id"]]
        assert api.report(made["id"])["plays"] == 0 and api.cancel(made["id"])["status"] == "cancelled"
        with pytest.raises(ApiError) as problem:
            api.reject(made["id"], "x")
        assert problem.value.code == "refused"
    finally:
        server.close()


def test_developer_pages_open(world):
    for name in (None, "susan", "dhamala"):
        assert world.browser(name).get("/developer/docs").status_code == 200
    assert world.browser().get("/developer").status_code == 302
    assert "No keys for the superadmin" in world.browser("dhamala").get("/developer").text
