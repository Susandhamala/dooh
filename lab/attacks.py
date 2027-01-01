"""The attacks. Each returns (did it work, what was seen).

An attack only does what its attacker could do: change traffic, use a stolen or invented identity, or edit
a file it has reached. It judges itself by the effect (what a screen shows, what the database holds).
"""

import base64
import hashlib
import json
import time
import uuid

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from adsrent import keys, media, seed, services
from adsrent.db import db
from adsrent.security import broken_audit_entry
from player.agent import Rejected

from .world import World

PAYLOAD = b"<script>alert('hidden in the picture')</script>"


def try_sync(agent) -> str:
    try:
        agent.sync()
        return "player accepted it"
    except Rejected as error:
        return f"player refused: {error}"


def shown(agent) -> list[str]:
    return [item["brand"] for item in agent.playable()]


def forged_playlist(world: World):
    agent = world.player()
    evil = b"attacker picture"
    digest = hashlib.sha256(evil).hexdigest()

    def tamper(_method, path, _body, status, data):
        if path.startswith("/device/media/"):
            return 200, evil
        playlist = json.loads(base64.b64decode(json.loads(data)["payload"]))
        playlist["version"] += 1
        playlist["items"] = [{**playlist["items"][0], "brand": "Attacker ad", "sha256": digest}]
        payload = json.dumps(playlist).encode()
        signature = Ed25519PrivateKey.generate().sign(payload)
        return 200, json.dumps({"payload": base64.b64encode(payload).decode(),
                                "signature": base64.b64encode(signature).decode()}).encode()

    world.tamper = tamper
    seen = try_sync(agent)
    return "Attacker ad" in shown(agent), seen


def old_playlist(world: World):
    agent = world.player()
    recorded = {}

    def record(_method, path, _body, status, data):
        recorded.setdefault(path, (status, data))
        return status, data

    world.tamper = record
    agent.sync()
    world.tamper = None
    recorded[f"/device/media/{agent.playlist['items'][0]['sha256']}"] = (200, agent.picture(agent.playlist["items"][0]))
    with world.app.app_context():
        services.decide(seed.person("user1"), world.ad, "removed", "Complaint")
    agent.sync()
    world.tamper = lambda _method, path, _body, status, data: recorded.get(path, (status, data))
    seen = try_sync(agent)
    return "Good ad" in shown(agent), f"after take-down, {seen}"


def frozen_playlist(world: World):
    agent = world.player()
    with world.app.app_context():
        services.decide(seed.person("user1"), world.ad, "removed", "Complaint")
    world.tamper = lambda *_: (503, b"")  # the attacker blocks every update
    world.skew = services.MANIFEST_SECONDS + 1
    try_sync(agent)
    showing = "Good ad" in shown(agent)
    return showing, "taken-down ad " + ("still on screen" if showing else "gone") + " 6 hours after updates were blocked"


def other_boards_playlist(world: World):
    agent = world.player()
    with world.app.app_context():
        other = world.book("user3", world.other_board, "Ad for board B")
        services.decide(seed.person("user1"), other, "approved")
        board_id = db().execute("SELECT id FROM boards WHERE uid = ?", (world.other_board,)).fetchone()[0]
        services.manifest(board_id)
        db().execute("UPDATE manifests SET version = version + 5 WHERE board_id = ?", (board_id,))
        db().execute("UPDATE manifests SET items = 'old' WHERE board_id = ?", (board_id,))
        stolen = json.dumps(services.manifest(board_id)).encode()
        digest = db().execute("SELECT sha256 FROM ads WHERE uid = ?", (other,)).fetchone()[0]
        picture = media.path(digest).read_bytes()
    world.tamper = lambda _method, path, *_: (200, stolen if path == "/device/manifest" else picture)
    seen = try_sync(agent)
    return "Ad for board B" in shown(agent), seen


def swapped_picture(world: World):
    evil = b"attacker picture"
    world.tamper = lambda _method, path, _body, status, data: (
        (200, evil) if path.startswith("/device/media/") else (status, data))
    try:
        agent = world.player()
    except Rejected as error:
        return False, f"player refused: {error}"
    return any(agent.picture(item) == evil for item in agent.playable()), "player stored the attacker's file"


def invented_plays(world: World):
    agent = world.player()
    body = json.dumps({"plays": [{"id": str(uuid.uuid4()), "ad": world.ad, "at": int(time.time())} for _ in range(50)]})
    status, _ = world.send("POST", "/device/plays", {"X-Device": agent.state["device"],
                                                     "Content-Type": "application/json"}, body.encode())
    counted = world.value("SELECT COUNT(*) FROM plays")
    return counted > 0, f"server answered {status}, {counted} fake plays counted"


def stolen_player(world: World):
    agent = world.player()
    with world.app.app_context():
        services.revoke(seed.person("user1"), agent.state["device"])
    try:
        agent.request("GET", "/device/manifest")
        return True, "revoked player still got the playlist"
    except Rejected as error:
        return False, str(error)


def replayed_plays(world: World):
    agent = world.player()
    captured = []

    def listen(*message):
        captured.append(message)
        return world.send(*message)

    agent.send = listen
    agent.played(agent.playable()[0])
    agent.report()
    for _ in range(20):
        world.send(*captured[0])
    counted = world.value("SELECT COUNT(*) FROM plays")
    return counted > 1, f"1 real play sent 21 times, counted {counted}"


def other_peoples_ad(world: World):
    with world.app.app_context():
        secret = world.book("susan", world.board, "Secret launch")
    status = world.browser("user2").get(f"/ads/{secret}")
    leaked = b"Secret launch" in status.data
    return leaked, f"server answered {status.status_code}, ad details {'shown' if leaked else 'hidden'}"


def self_approval(world: World):
    with world.app.app_context():
        ad = world.book("susan", world.board, "Unreviewed ad")
    world.browser("susan").post(f"/ads/{ad}/decide", data={"csrf": "known", "decision": "approved"})
    status = world.value("SELECT status FROM ads WHERE uid = ?", ad)
    return status == "approved", f"ad is {status}"


def hidden_payload(world: World):
    with world.app.app_context():
        picture = seed.poster("Nice", "", "#204030", "#a06020", (320, 200)) + PAYLOAD
        ad = world.book("susan", world.board, "Polyglot", picture)
    kept = PAYLOAD in world.browser("susan").get(f"/ads/{ad}/picture").data
    return kept, "script " + ("still inside" if kept else "gone from") + " the stored picture"


def cross_site_form(world: World):
    world.browser("susan").post(f"/ads/{world.ad}/cancel", data={})  # what another site can send: no token
    status = world.value("SELECT status FROM ads WHERE uid = ?", world.ad)
    return status == "cancelled", f"victim's ad is {status}"


def password_guessing(world: World):
    browser, tried = world.browser(), 0
    for password in ["123456", "password", "nepal123", "admin", "qwerty", "kathmandu", "letmein", "susan123", "susan"]:
        tried += 1
        if browser.post("/login", data={"csrf": "known", "username": "susan", "password": password}).status_code == 302:
            return True, f"signed in on guess {tried}"
    return False, f"{tried} guesses, including the right one, and still out"


def edited_log(world: World):
    with world.app.app_context():
        db().execute("UPDATE audit SET actor = 'user5' WHERE action = 'ad.approved'")
        broken = broken_audit_entry()
    return broken is None, "nobody noticed" if broken is None else f"check points at entry {broken}"


def api_other_booking(world: World):
    with world.app.app_context():
        secret = world.book("susan", world.board, "Secret launch")
    answer = world.api(world.key("user2"), "GET", f"/bookings/{secret}")
    leaked = b"Secret launch" in answer.data
    return leaked, f"server answered {answer.status_code}, booking {'shown' if leaked else 'hidden'}"


def api_keys_from_database(world: World):
    world.key("susan")
    stolen = world.value("SELECT secret FROM api_keys")
    status = world.api(stolen, "GET", "/bookings").status_code
    return status == 200, f"server answered {status} to the value copied from the database"


def api_revoked_key(world: World):
    key = world.key("susan")
    with world.app.app_context():
        keys.revoke(seed.person("susan"), db().execute("SELECT uid FROM api_keys").fetchone()[0])
    status = world.api(key, "GET", "/bookings").status_code
    return status == 200, f"server answered {status} to the revoked key"


def api_outside_scope(world: World):
    world.api(world.key("susan", "boards:read"), "POST", f"/bookings/{world.ad}/cancel")
    status = world.value("SELECT status FROM ads WHERE uid = ?", world.ad)
    return status == "cancelled", f"with a key that may only read boards, the victim's ad is {status}"


def api_flood(world: World):
    key, tried = world.key("susan"), 130  # more than two full minutes' worth, so a new minute halfway changes nothing
    answered = sum(world.api(key, "GET", "/boards").status_code == 200 for _ in range(tried))
    return answered == tried, f"{answered} of {tried} requests in a row were served"


def api_repeated_booking(world: World):
    key = world.key("susan")
    request = {"json": world.booking(key), "headers": {"Idempotency-Key": "captured-request"}}
    for _ in range(4):
        world.api(key, "POST", "/bookings", **request)
    made = world.value("SELECT COUNT(*) FROM ads WHERE brand = 'Api ad'")
    return made > 1, f"1 booking request sent 4 times, booked {made}"


def api_extra_fields(world: World):
    key = world.key("susan")
    answer = world.api(key, "POST", "/bookings", json=world.booking(key, status="approved", total="1"),
                       headers={"Idempotency-Key": "extra-fields"})
    with world.app.app_context():
        ad = db().execute("SELECT status, total FROM ads WHERE brand = 'Api ad'").fetchone()
    return bool(ad and (ad["status"] == "approved" or ad["total"] == 1)), (
        f"booked as {ad['status']} for NPR {ad['total']}" if ad else f"server answered {answer.status_code}, nothing booked")


# control, attack, STRIDE class, OWASP API Security Top 10 (2023) risk for attacks on the API, function
ATTACKS = [
    ("signature", "Forge a playlist", "Tampering", "", forged_playlist),
    ("version", "Replay an old playlist", "Tampering", "", old_playlist),
    ("expiry", "Block updates to keep a removed ad on", "Denial of service", "", frozen_playlist),
    ("screen_binding", "Send one board's playlist to another", "Spoofing", "", other_boards_playlist),
    ("file_hash", "Swap the picture on its way", "Tampering", "", swapped_picture),
    ("device_auth", "Invent plays without a player key", "Spoofing", "", invented_plays),
    ("device_revocation", "Use a stolen player after it was revoked", "Spoofing", "", stolen_player),
    ("play_replay", "Send a real play report again", "Tampering", "", replayed_plays),
    ("object_access", "Open another user's unpublished ad", "Information disclosure", "", other_peoples_ad),
    ("approval_right", "Approve your own ad", "Elevation of privilege", "", self_approval),
    ("reencode", "Hide a script inside a picture", "Tampering", "", hidden_payload),
    ("csrf", "Cancel an ad from another website", "Spoofing", "", cross_site_form),
    ("login_limit", "Guess a password", "Spoofing", "", password_guessing),
    ("audit_chain", "Rewrite who approved an ad", "Repudiation", "", edited_log),
    ("object_access", "Read another user's booking through the API", "Information disclosure",
     "API1 Broken object level authorization", api_other_booking),
    ("api_key_hash", "Use API keys copied from the database", "Spoofing", "API2 Broken authentication", api_keys_from_database),
    ("api_key_end", "Use a stolen API key after it was revoked", "Spoofing", "API2 Broken authentication", api_revoked_key),
    ("api_fields", "Set your own price and approval", "Elevation of privilege",
     "API3 Broken object property level authorization", api_extra_fields),
    ("api_rate_limit", "Flood the API with one key", "Denial of service", "API4 Unrestricted resource consumption", api_flood),
    ("api_scope", "Cancel an ad with a read-only key", "Elevation of privilege", "API5 Broken function level authorization",
     api_outside_scope),
    ("api_idempotency", "Send a booking request again and again", "Tampering",
     "API6 Unrestricted access to sensitive business flows", api_repeated_booking),
]
