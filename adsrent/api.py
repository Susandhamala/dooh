"""The public API, /api/v1. It uses the same rules (services.py) as the pages, and adds keys, scopes and limits."""

import hashlib
import json
import time
from datetime import date, datetime, timedelta
from functools import cache, wraps
from pathlib import Path

from flask import Blueprint, g, jsonify, request

from . import keys, media, services
from .db import one, rows, tx
from .security import json_object, on

PAGE = 20
MAX_PAGE = 100
REMEMBER_SECONDS = 24 * 3600
BOOKING_FIELDS = {"board": True, "upload": True, "brand": True, "category": True, "first_day": True, "last_day": True,
                  "fit": False}  # name: is it needed

bp = Blueprint("api", __name__, url_prefix="/api/v1")


class Problem(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def problem(status: int, code: str, message: str):
    return jsonify(error={"code": code, "message": message}), status


@bp.errorhandler(Problem)
def known_problem(error):
    return problem(error.status, error.code, error.message)


@bp.errorhandler(services.Refused)
def refused(error):
    return problem(422, "refused", str(error))


@bp.errorhandler(media.BadPicture)
def bad_picture(error):
    return problem(422, "bad_picture", str(error))


@cache
def description() -> dict:
    return json.loads((Path(__file__).parent / "openapi.json").read_text())


# --- who is asking ----------------------------------------------------------------------------

@bp.before_request
def authenticate():
    g.user = None  # a browser's sign-in never counts here, so another website can't use it
    if request.endpoint == "api.openapi":
        return
    kind, _, key = request.headers.get("Authorization", "").partition(" ")
    found = keys.find(key.strip()) if kind.lower() == "bearer" else None
    if not found:
        raise Problem(401, "bad_key", "Send a working key: Authorization: Bearer arc_…")
    g.key = found
    left, g.reset = keys.count(found)
    g.left = max(0, left)
    if left < 0 and on("api_rate_limit"):
        raise Problem(429, "too_many_requests", f"{keys.PER_MINUTE} requests a minute. Wait {g.reset} seconds.")
    g.api_key = found
    g.user = one("SELECT * FROM users WHERE id = ?", found["user_id"])


@bp.after_request
def headers(response):
    response.headers["Cache-Control"] = "no-store"
    if response.status_code == 401:
        response.headers["WWW-Authenticate"] = "Bearer"
    if "left" in g:
        response.headers["RateLimit-Limit"] = str(keys.PER_MINUTE)
        response.headers["RateLimit-Remaining"] = str(g.left)
        response.headers["RateLimit-Reset"] = str(g.reset)
        if response.status_code == 429:
            response.headers["Retry-After"] = str(g.reset)
    return response


def need(scope: str) -> None:
    if on("api_scope") and scope not in g.key["scopes"].split():
        raise Problem(403, "missing_scope", f"This key doesn't have the scope {scope}.")


def scope(name: str):
    def wrap(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            need(name)
            return view(*args, **kwargs)
        wrapped.scope = name
        return wrapped
    return wrap


# --- reading a request ------------------------------------------------------------------------

def body(fields: dict[str, bool]) -> dict[str, str]:
    """The JSON object sent, holding text in the named fields and nothing else."""
    sent = json_object()
    if sent is None:
        raise Problem(400, "bad_json", "Send a JSON object with Content-Type: application/json.")
    unknown = sorted(set(sent) - set(fields))
    if unknown and on("api_fields"):
        raise Problem(422, "unknown_field", f"Not a field here: {', '.join(unknown)[:120]}.")
    for name, needed in fields.items():
        if name not in sent and needed:
            raise Problem(422, "missing_field", f"{name} is needed.")
        if name in sent and not isinstance(sent[name], str):
            raise Problem(422, "bad_field", f"{name} must be text.")
        if name in sent and not sent[name].isprintable():  # also half characters, which the database can't hold
            raise Problem(422, "bad_field", f"{name} has characters that can't be shown.")
    return sent


def query(*names: str) -> dict[str, str]:
    unknown = sorted(set(request.args) - set(names))
    if unknown:
        raise Problem(422, "unknown_field", f"Not a filter here: {', '.join(unknown)[:120]}.")
    return {name: request.args.get(name, "").strip() for name in names}


def page(asked: dict) -> tuple[int, int]:
    return (services.number(asked["page"] or "1", "page", 1, 1_000_000),
            services.number(asked["per_page"] or str(PAGE), "per_page", 1, MAX_PAGE))


def listed(items: list, number: int, size: int, total: int):
    return jsonify(data=items, page={"number": number, "size": size, "total": total})


# --- writing an answer ------------------------------------------------------------------------

def moment(at: int | None) -> str | None:
    return datetime.fromtimestamp(at, services.NEPAL).isoformat() if at else None


def board_json(board) -> dict:
    return {**{name: board[name] for name in ("title", "kind", "place", "width", "height", "about", "lat", "lng")},
            "id": board["uid"], "price_per_day": board["price"], "ads_per_day": services.SLOTS[board["kind"]]}


def booking_json(ad) -> dict:
    answer = {**{name: ad[name] for name in ("brand", "category", "first_day", "last_day", "status", "reason", "plays")},
              "id": ad["uid"], "number": services.booking_number(ad), "board": {"id": ad["board_uid"], "title": ad["board"]},
              "total": ad["total"], "created_at": moment(ad["created_at"])}
    if ad["owner_id"] == g.user["id"]:
        answer["advertiser"] = ad["advertiser"]
    return answer


def open_board(uid: str):
    board = one("SELECT * FROM boards WHERE uid = ? AND active = 1", uid)
    if not board:
        raise Problem(404, "not_found", "No such board.")
    return board


def booking_or_404(uid: str):
    ad = services.find_ad(g.user, uid)
    if not ad:
        raise Problem(404, "not_found", "No such booking.")
    return ad


# --- boards -----------------------------------------------------------------------------------

@bp.get("/openapi.json")
def openapi():
    return jsonify(description())


@bp.get("/boards")
@scope("boards:read")
def boards():
    asked = query("place", "kind", "first_day", "last_day", "page", "per_page")
    number, size = page(asked)
    if asked["kind"] and asked["kind"] not in services.SLOTS:
        raise Problem(422, "bad_field", "kind is digital or print.")
    found = services.find_boards(asked["place"], asked["kind"], asked["first_day"], asked["last_day"])
    return listed([board_json(board) for board in found[(number - 1) * size:number * size]], number, size, len(found))


@bp.get("/boards/<uid>")
@scope("boards:read")
def board(uid: str):
    return jsonify(board_json(open_board(uid)))


@bp.get("/boards/<uid>/availability")
@scope("boards:read")
def availability(uid: str):
    found, asked = open_board(uid), query("first_day", "last_day")
    first, last = services.checked_days(asked["first_day"], asked["last_day"])
    slots = services.SLOTS[found["kind"]]
    days = [{"date": at.isoformat(), "places_left": max(0, slots - used)}
            for at, used in services.taken_per_day(found["id"], first, last).items()]
    return jsonify(board=uid, available=all(day["places_left"] for day in days), total=len(days) * found["price"], days=days)


# --- bookings ---------------------------------------------------------------------------------

@bp.post("/uploads")
@scope("bookings:write")
def upload():
    made = services.add_upload(g.user, request.get_data())
    return jsonify({**made, "expires_at": moment(made["expires_at"])}), 201


@bp.post("/bookings")
@scope("bookings:write")
def book():
    name = request.headers.get("Idempotency-Key", "")
    if not (8 <= len(name) <= 100 and name.isascii() and name.isprintable()):
        raise Problem(400, "idempotency_key_needed", "Send an Idempotency-Key of 8 to 100 letters, new for every booking.")
    sent = body(BOOKING_FIELDS)
    digest = hashlib.sha256(request.get_data()).hexdigest()
    with tx() as connection:  # the check, the booking and the remembered answer succeed or fail together
        connection.execute("DELETE FROM api_answers WHERE at < ?", (int(time.time()) - REMEMBER_SECONDS,))
        before = one("SELECT * FROM api_answers WHERE user_id = ? AND name = ?", g.user["id"], name)
        if before and on("api_idempotency"):
            if before["request"] != digest:
                raise Problem(409, "idempotency_key_reused", "This Idempotency-Key was used for a different booking.")
            return jsonify(json.loads(before["answer"])), 201, {"Idempotency-Replayed": "true"}
        uid = services.book(g.user, open_board(sent["board"]), sent, services.upload_bytes(g.user, sent["upload"]))
        if not on("api_fields"):
            bind_every_field(uid, sent)
        answer = booking_json(services.find_ad(g.user, uid))
        connection.execute("INSERT OR REPLACE INTO api_answers VALUES (?,?,?,?,?)",
                           (g.user["id"], name, digest, json.dumps(answer), int(time.time())))
    return jsonify(answer), 201


def bind_every_field(uid: str, sent: dict) -> None:
    """Only in the lab: what frameworks do that copy a request straight into a database row (mass assignment)."""
    columns = {row["name"] for row in rows("PRAGMA table_info(ads)")} & set(sent)
    with tx() as connection:
        for column in columns:
            connection.execute(f"UPDATE ads SET {column} = ? WHERE uid = ?", (sent[column], uid))


@bp.get("/bookings")
def bookings():
    asked = query("as", "status", "page", "per_page")
    number, size = page(asked)
    if asked["as"] not in ("", "advertiser", "owner"):
        raise Problem(422, "bad_field", "as is advertiser or owner.")
    if asked["status"] not in ("", "pending", "approved", "rejected", "cancelled", "removed"):
        raise Problem(422, "bad_field", "status is pending, approved, rejected, cancelled or removed.")
    owner = asked["as"] == "owner"
    need("approvals:write" if owner else "bookings:write")
    where = f"WHERE {'boards.owner_id' if owner else 'ads.user_id'} = ? AND (? = '' OR ads.status = ?)"
    args = (g.user["id"], asked["status"], asked["status"])
    total = one(f"SELECT COUNT(*) AS n FROM ads JOIN boards ON boards.id = ads.board_id {where}", *args)["n"]
    found = rows(services.AD_SQL + where + " ORDER BY ads.id DESC LIMIT ? OFFSET ?", *args, size, (number - 1) * size)
    return listed([booking_json(ad) for ad in found], number, size, total)


@bp.get("/bookings/<uid>")
def booking(uid: str):
    need_any("bookings:write", "approvals:write")
    ad = booking_or_404(uid)
    need("approvals:write" if ad["owner_id"] == g.user["id"] else "bookings:write")
    return jsonify(booking_json(ad))


def need_any(*names: str) -> None:
    """Checked before looking anything up, so a key without these scopes can't learn which bookings exist."""
    if not set(names) & set(g.key["scopes"].split()):
        need(names[0])


@bp.post("/bookings/<uid>/cancel")
@scope("bookings:write")
def cancel(uid: str):
    booking_or_404(uid)
    services.cancel(g.user, uid)
    return jsonify(booking_json(booking_or_404(uid)))


@bp.post("/bookings/<uid>/approve")
@scope("approvals:write")
def approve(uid: str):
    booking_or_404(uid)
    services.decide(g.user, uid, "approved")
    return jsonify(booking_json(booking_or_404(uid)))


@bp.post("/bookings/<uid>/reject")
@scope("approvals:write")
def reject(uid: str):
    booking_or_404(uid)
    services.decide(g.user, uid, "rejected", body({"reason": True})["reason"])
    return jsonify(booking_json(booking_or_404(uid)))


# --- reports ----------------------------------------------------------------------------------

@bp.get("/bookings/<uid>/report")
@scope("reports:read")
def report(uid: str):
    ad = booking_or_404(uid)
    played = {row["date"]: row["plays"] for row in services.plays_by_day(ad)}
    first, last = date.fromisoformat(ad["first_day"]), min(date.fromisoformat(ad["last_day"]), services.today())
    days = [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]
    return jsonify(booking=uid, brand=ad["brand"], board={"id": ad["board_uid"], "title": ad["board"]}, plays=ad["plays"],
                   days=[{"date": day, "plays": played.get(day, 0)} for day in days])


@bp.get("/screens")
@scope("reports:read")
def screens():
    asked = query("page", "per_page")
    number, size = page(asked)
    found = services.screens(g.user["id"])
    return listed([{
        "board": {"id": screen["uid"], "title": screen["title"]}, "state": screen["state"],
        "showing": {"booking": screen["ad_uid"], "brand": screen["brand"]}
        if screen["ad_uid"] and screen["state"] in ("online", "warning") else None,
        "plays_today": screen["plays_today"], "playlist_version": screen["version"], "temperature": screen["temperature"],
        "last_seen": moment(screen["last_seen"]), "note": screen["note"] or "",
    } for screen in found[(number - 1) * size:number * size]], number, size, len(found))
