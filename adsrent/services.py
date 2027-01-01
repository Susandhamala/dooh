"""Boards, bookings, approvals, players and signed playlists."""

import base64
import hashlib
import json
import secrets
import time
import uuid
from datetime import date, datetime, timedelta, timezone

from . import media, places
from .db import one, rows, tx
from .security import audit, on, platform_key, signing_key

NEPAL = timezone(timedelta(hours=5, minutes=45))
CATEGORIES = ["Food and drink", "Education", "Fashion", "Health", "Technology", "Travel", "Event", "Other"]
SLOTS = {"digital": 6, "print": 1}  # ads that share one board on one day
MAX_DAYS = 90
BOOK_AHEAD_DAYS = 180
MAX_PENDING = 5
MANIFEST_SECONDS = 6 * 3600
AD_SECONDS = 8
CODE_SECONDS = 600
OFFLINE_SECONDS = 60
UPLOAD_SECONDS = 24 * 3600
MAX_UPLOADS = 20


class Refused(ValueError):
    """A rule said no; the message is for the person who asked."""


def today() -> date:
    return datetime.now(NEPAL).date()


def day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise Refused("Choose a first and a last day.") from error


def text(value: str | None, label: str, most: int) -> str:
    value = " ".join((value or "").split())
    if not value or len(value) > most:
        raise Refused(f"{label} is needed, up to {most} letters.")
    return value


def number(value: str | None, label: str, least: int, most: int) -> int:
    try:
        result = int(value or "")
    except ValueError:
        result = least - 1
    if not least <= result <= most:
        raise Refused(f"{label} must be a whole number from {least:,} to {most:,}.")
    return result


# --- boards -----------------------------------------------------------------------------------

def find_boards(place: str = "", kind: str = "", first_day: str = "", last_day: str = "") -> list:
    """Boards people can book, narrowed by place, kind and free days."""
    sql, args = "SELECT * FROM boards WHERE active = 1", []
    if place:
        sql += " AND (instr(lower(place), lower(?)) OR instr(lower(title), lower(?)))"
        args += [place] * 2
    if kind in SLOTS:
        sql += " AND kind = ?"
        args.append(kind)
    boards = rows(sql + " ORDER BY id", *args)
    if first_day or last_day:
        days = checked_days(first_day or last_day, last_day or first_day)
        boards = [board for board in boards if is_free(board, *days)]
    return boards


def add_board(owner, form) -> str:
    kind = form.get("kind")
    if kind not in SLOTS:
        raise Refused("Choose a digital screen or a printed board.")
    values = (str(uuid.uuid4()), owner["id"], text(form.get("title"), "Name", 80), kind,
              text(form.get("place"), "Place", 80), number(form.get("width"), "Width", 200, 3840),
              number(form.get("height"), "Height", 200, 3840),
              number(form.get("price"), "Price per day", 1, 1_000_000),
              " ".join((form.get("about") or "").split())[:400])
    setting = form.get("setting") or places.DEFAULT[kind]
    if setting not in places.SETTINGS:
        raise Refused("Choose where the board stands.")
    values += (setting, *position(form.get("lat"), form.get("lng")))
    with tx() as connection:
        connection.execute("INSERT INTO boards (uid, owner_id, title, kind, place, width, height, price, about, setting,"
                           " lat, lng) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", values)
        audit(owner["username"], "board.added", values[0], values[2])
    return values[0]


def position(lat: str | None, lng: str | None) -> tuple[float | None, float | None]:
    """A point in Nepal, or nothing when the owner didn't mark one."""
    if not lat and not lng:
        return None, None
    try:
        point = float(lat or ""), float(lng or "")
    except ValueError:
        point = 0.0, 0.0
    if not (26.3 <= point[0] <= 30.5 and 80.0 <= point[1] <= 88.3):
        raise Refused("Mark a place in Nepal on the map.")
    return round(point[0], 6), round(point[1], 6)


def months(board) -> list[dict]:
    """Every day that can be booked, month by month, with the places left on it."""
    start = today()
    left = {at: SLOTS[board["kind"]] - used
            for at, used in taken_per_day(board["id"], start, start + timedelta(days=BOOK_AHEAD_DAYS)).items()}
    result = []
    for at, free in left.items():
        if not result or at.day == 1:
            first = at.replace(day=1)
            # Weeks start on Sunday, as on Nepali calendars.
            result.append({"name": f"{at:%B %Y}", "blank": (first.weekday() + 1) % 7 + at.day - 1, "days": []})
        result[-1]["days"].append((at, free))
    return result


def taken_per_day(board_id: int, first: date, last: date) -> dict[date, int]:
    counts = {first + timedelta(days=i): 0 for i in range((last - first).days + 1)}
    for ad in rows("SELECT first_day, last_day FROM ads WHERE board_id = ? AND status IN ('pending','approved')"
                   " AND first_day <= ? AND last_day >= ?", board_id, last.isoformat(), first.isoformat()):
        start, end = date.fromisoformat(ad["first_day"]), date.fromisoformat(ad["last_day"])
        for at in counts:
            if start <= at <= end:
                counts[at] += 1
    return counts


def is_free(board, first: date, last: date) -> bool:
    return max(taken_per_day(board["id"], first, last).values()) < SLOTS[board["kind"]]


def checked_days(first_day: str, last_day: str) -> tuple[date, date]:
    first, last = day(first_day), day(last_day)
    if first < today() or last < first:
        raise Refused("The first day can't be in the past, and the last day can't be before it.")
    if (last - first).days >= MAX_DAYS or last > today() + timedelta(days=BOOK_AHEAD_DAYS):
        raise Refused(f"Book up to {MAX_DAYS} days, within the next {BOOK_AHEAD_DAYS} days.")
    return first, last


def shape(board) -> str:
    """Which frame a board is drawn in: upright, wide or like a TV."""
    ratio = board["width"] / board["height"]
    return "tall" if ratio < 1 else "wide" if ratio > 2 else "screen"


# --- pictures sent before a booking (API) -----------------------------------------------------

def add_upload(user, picture: bytes) -> dict:
    now, uid = int(time.time()), str(uuid.uuid4())
    with tx() as connection:
        for old in rows("SELECT uid FROM uploads WHERE created_at < ?", now - UPLOAD_SECONDS):
            connection.execute("DELETE FROM uploads WHERE uid = ?", (old["uid"],))
            media.upload_path(old["uid"]).unlink(missing_ok=True)
        if one("SELECT COUNT(*) AS n FROM uploads WHERE user_id = ?", user["id"])["n"] >= MAX_UPLOADS:
            raise Refused(f"You can keep {MAX_UPLOADS} uploaded pictures. Each one goes away after 24 hours.")
        width, height = media.keep_upload(picture, uid)
        connection.execute("INSERT INTO uploads VALUES (?,?,?,?,?)", (uid, user["id"], width, height, now))
        audit(user["username"], "picture.uploaded", uid)
    return {"id": uid, "width": width, "height": height, "expires_at": now + UPLOAD_SECONDS}


def upload_bytes(user, uid: str) -> bytes:
    found = one("SELECT uid FROM uploads WHERE uid = ? AND user_id = ? AND created_at >= ?",
                uid, user["id"], int(time.time()) - UPLOAD_SECONDS)
    if not found:
        raise Refused("That uploaded picture doesn't exist, or is older than 24 hours. Upload it again.")
    return media.upload_path(found["uid"]).read_bytes()


# --- ads --------------------------------------------------------------------------------------

def book(user, board, form, picture: bytes) -> str:
    if board["owner_id"] == user["id"]:
        raise Refused("This is your own board.")
    first, last = checked_days(form.get("first_day", ""), form.get("last_day", ""))
    brand = text(form.get("brand"), "Brand or business name", 60)
    if form.get("category") not in CATEGORIES:
        raise Refused("Choose what the ad is about.")
    digest = media.store(picture, board["width"], board["height"], fill=form.get("fit") == "fill")
    uid = str(uuid.uuid4())
    with tx() as connection:
        pending = one("SELECT COUNT(*) AS n FROM ads WHERE user_id = ? AND status = 'pending'", user["id"])["n"]
        if pending >= MAX_PENDING:
            raise Refused(f"You have {MAX_PENDING} ads waiting for an answer. Wait for one, or cancel one.")
        if not is_free(board, first, last):
            raise Refused("The board is full on at least one of those days. Choose other days.")
        connection.execute(
            "INSERT INTO ads (uid, board_id, user_id, brand, category, first_day, last_day, total, status, sha256,"
            " created_at) VALUES (?,?,?,?,?,?,?,?,'pending',?,?)",
            (uid, board["id"], user["id"], brand, form["category"], first.isoformat(), last.isoformat(),
             ((last - first).days + 1) * board["price"], digest, int(time.time())))
        audit(user["username"], "ad.booked", uid, f"sha256 {digest}")
    return uid


AD_SQL = ("SELECT ads.*, boards.title AS board, boards.uid AS board_uid, boards.kind, boards.setting, boards.place, boards.owner_id, boards.width,"
          " boards.height, users.name AS advertiser, (SELECT COUNT(*) FROM plays WHERE ad_id = ads.id) AS plays"
          " FROM ads JOIN boards ON boards.id = ads.board_id JOIN users ON users.id = ads.user_id ")


def ad_story(ad) -> str:
    """Where an ad stands, in one sentence."""
    now = today().isoformat()
    if ad["status"] == "pending":
        return "Waiting for the board owner to answer." if ad["last_day"] >= now else "Its days passed without an answer."
    if ad["status"] == "approved":
        if ad["last_day"] < now:
            return "Finished."
        if ad["first_day"] > now:
            return f"Starts {date.fromisoformat(ad['first_day']):%d %B}."
        return f"On the board until {date.fromisoformat(ad['last_day']):%d %B}."
    if ad["status"] == "cancelled":
        return "You cancelled it." if not ad["reason"] else ad["reason"]
    return f"{'Rejected' if ad['status'] == 'rejected' else 'Taken down'}: {ad['reason']}"


def booking_number(ad) -> str:
    return f"ARC-{ad['uid'][:8].upper()}"


def timeline(ad) -> list[dict]:
    """The steps of a booking: what happened, when, and what comes next."""
    answered = one("SELECT at FROM audit WHERE target = ? AND action IN ('ad.approved','ad.rejected') ORDER BY id LIMIT 1",
                   ad["uid"])
    closed = one("SELECT at FROM audit WHERE target = ? AND action IN ('ad.removed','ad.cancelled') ORDER BY id LIMIT 1",
                 ad["uid"])
    now, moment = today().isoformat(), "{:%d %b %Y, %H:%M}".format
    at = lambda row: moment(datetime.fromtimestamp(row["at"], NEPAL)) if row else ""  # noqa: E731
    day_name = lambda value: f"{date.fromisoformat(value):%d %b %Y}"  # noqa: E731
    steps = [{"what": "Request sent", "when": at({"at": ad["created_at"]}), "done": True}]
    if ad["status"] == "rejected":
        return [*steps, {"what": "Rejected by the owner", "when": at(answered), "done": True}]
    if answered or not closed:
        steps.append({"what": "Approved by the owner" if answered else "The owner answers", "when": at(answered),
                      "done": bool(answered)})
    if closed:
        return [*steps, {"what": "Taken down" if ad["status"] == "removed" else "Cancelled", "when": at(closed), "done": True}]
    return [*steps,
            {"what": "On the board", "when": f"From {day_name(ad['first_day'])}", "done": bool(answered) and ad["first_day"] <= now},
            {"what": "Finished", "when": f"After {day_name(ad['last_day'])}", "done": bool(answered) and ad["last_day"] < now}]


def can_decide(user, ad) -> bool:
    return user["role"] == "superadmin" or ad["owner_id"] == user["id"]


def find_ad(user, uid: str):
    """The ad, or None when it doesn't exist or isn't this user's business (the same answer for both)."""
    ad = one(AD_SQL + "WHERE ads.uid = ?", uid)
    if ad and on("object_access") and not (can_decide(user, ad) or ad["user_id"] == user["id"]):
        return None
    return ad


def decide(user, uid: str, decision: str, reason: str = "") -> None:
    """Approve or reject a waiting ad, or take an approved one down."""
    if decision not in ("approved", "rejected", "removed"):
        raise Refused("Choose approve, reject or take down.")
    with tx() as connection:
        ad = find_ad(user, uid)
        if not ad or (on("approval_right") and not can_decide(user, ad)):
            raise Refused("Only the board owner can decide on this ad.")
        if ad["status"] != ("approved" if decision == "removed" else "pending"):
            raise Refused("This ad has already been answered.")
        if decision == "approved" and ad["last_day"] < today().isoformat():
            raise Refused("The days of this ad have passed.")
        if decision != "approved":
            reason = text(reason, "A reason", 200)
        connection.execute("UPDATE ads SET status = ?, reason = ? WHERE id = ?",
                           (decision, "" if decision == "approved" else reason, ad["id"]))
        audit(user["username"], f"ad.{decision}", uid, f"sha256 {ad['sha256']} {reason}".strip())


def cancel(user, uid: str) -> None:
    with tx() as connection:
        ad = find_ad(user, uid)
        if not ad or ad["user_id"] != user["id"]:
            raise Refused("Only the advertiser can cancel this ad.")
        if ad["status"] not in ("pending", "approved"):
            raise Refused("This ad is already closed.")
        connection.execute("UPDATE ads SET status = 'cancelled' WHERE id = ?", (ad["id"],))
        audit(user["username"], "ad.cancelled", uid)


def plays_by_day(ad) -> list[dict]:
    return [dict(row) for row in rows(
        "SELECT date(played_at + 20700, 'unixepoch') AS date, COUNT(*) AS plays FROM plays WHERE ad_id = ?"  # Nepal time
        " GROUP BY 1 ORDER BY 1", ad["id"])]


# --- players ----------------------------------------------------------------------------------

def make_code(user, board) -> str:
    """A one-time code. Its second half is the platform key's fingerprint, so the player knows whom to trust."""
    if board["kind"] != "digital":
        raise Refused("A printed board has no player.")
    code = secrets.token_hex(8)
    with tx() as connection:
        connection.execute("DELETE FROM enrol_codes WHERE board_id = ? OR expires_at < ?", (board["id"], int(time.time())))
        connection.execute("INSERT INTO enrol_codes VALUES (?,?,?)",
                           (hashlib.sha256(code.encode()).hexdigest(), board["id"], int(time.time()) + CODE_SECONDS))
        audit(user["username"], "player.code", board["uid"])
    return f"{code}.{hashlib.sha256(platform_key()).hexdigest()[:32]}"


def enrol(code: str, public_key: str) -> dict:
    now = int(time.time())
    digest = hashlib.sha256(code.encode()).hexdigest()
    with tx() as connection:
        found = one("SELECT * FROM enrol_codes WHERE code_hash = ? AND expires_at > ?", digest, now)
        if not found:
            raise Refused("That code is wrong, used or older than 10 minutes.")
        connection.execute("DELETE FROM enrol_codes WHERE code_hash = ?", (digest,))
        connection.execute("UPDATE devices SET revoked_at = ? WHERE board_id = ? AND revoked_at IS NULL",
                           (now, found["board_id"]))
        uid = str(uuid.uuid4())
        connection.execute("INSERT INTO devices (uid, board_id, public_key, enrolled_at) VALUES (?,?,?,?)",
                           (uid, found["board_id"], public_key, now))
        board = one("SELECT * FROM boards WHERE id = ?", found["board_id"])
        audit("player", "player.enrolled", board["uid"], uid)
    return {"device": uid, "board": board["uid"], "title": board["title"],
            "platform_key": base64.b64encode(platform_key()).decode()}


def revoke(user, uid: str) -> None:
    with tx() as connection:
        device = one("SELECT devices.*, boards.owner_id FROM devices JOIN boards ON boards.id = devices.board_id"
                     " WHERE devices.uid = ?", uid)
        if not device or (user["role"] != "superadmin" and device["owner_id"] != user["id"]):
            raise Refused("That player doesn't exist.")
        if device["revoked_at"] is None:
            connection.execute("UPDATE devices SET revoked_at = ? WHERE id = ?", (int(time.time()), device["id"]))
            audit(user["username"], "player.revoked", uid)


def manifest(board_id: int) -> dict:
    """The board's signed playlist. A new version is signed when the ads change or half its life has gone."""
    now = int(time.time())
    with tx() as connection:
        board = one("SELECT * FROM boards WHERE id = ?", board_id)
        ads = rows("SELECT uid, brand, sha256, first_day, last_day FROM ads WHERE board_id = ? AND status = 'approved'"
                   " AND last_day >= ? ORDER BY id", board_id, today().isoformat()) if board["active"] else []
        items = [{"ad": a["uid"], "brand": a["brand"], "sha256": a["sha256"], "first_day": a["first_day"],
                  "last_day": a["last_day"], "seconds": AD_SECONDS} for a in ads]
        last = one("SELECT * FROM manifests WHERE board_id = ? ORDER BY version DESC LIMIT 1", board_id)
        if last and last["items"] == json.dumps(items) and last["expires_at"] - now > MANIFEST_SECONDS // 2:
            return {"payload": last["payload"], "signature": last["signature"]}
        version = last["version"] + 1 if last else 1
        expires = now + MANIFEST_SECONDS
        payload = json.dumps({"board": board["uid"], "version": version, "issued_at": now, "expires_at": expires,
                              "items": items}, sort_keys=True, separators=(",", ":")).encode()
        signed = {"payload": base64.b64encode(payload).decode(),
                  "signature": base64.b64encode(signing_key().sign(payload)).decode()}
        connection.execute("INSERT INTO manifests VALUES (?,?,?,?,?,?)",
                           (board_id, version, json.dumps(items), signed["payload"], signed["signature"], expires))
        audit("signer", "playlist.signed", board["uid"], f"version {version}, {len(items)} ads")
    return signed


def record_status(device, status: dict) -> None:
    """What a player says about itself. A new refusal goes in the audit log: someone may be attacking it."""
    temperature = status.get("temperature")
    note = str(status.get("note", ""))[:160]
    with tx() as connection:
        before = one("SELECT note FROM reports WHERE device_id = ?", device["id"])
        connection.execute("INSERT OR REPLACE INTO reports VALUES (?,?,?,?,?,?,?)", (
            device["id"], int(time.time()), str(status.get("model", ""))[:80],
            max(-50, min(150, int(temperature))) if temperature is not None else None,
            max(0, min(2**53, int(status.get("version", 0)))), str(status.get("showing", ""))[:36], note))
        if note.startswith("Refused") and note != (before["note"] if before else ""):
            audit("player", "player.refused", device["uid"], note)


def screens(owner_id: int | None = None) -> list[dict]:
    """Every digital board (of one owner) with what its player last said."""
    midnight = int(datetime.now(NEPAL).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    found = rows(
        "SELECT boards.*, users.name AS owner, d.uid AS device, d.last_seen, r.model, r.temperature, r.version, r.note,"
        " a.uid AS ad_uid, a.brand,"
        " (SELECT COUNT(*) FROM plays JOIN ads ON ads.id = plays.ad_id WHERE ads.board_id = boards.id"
        "  AND plays.played_at >= ?) AS plays_today"
        " FROM boards JOIN users ON users.id = boards.owner_id"
        " LEFT JOIN devices d ON d.board_id = boards.id AND d.revoked_at IS NULL"
        " LEFT JOIN reports r ON r.device_id = d.id"
        " LEFT JOIN ads a ON a.uid = r.showing AND a.board_id = boards.id"
        " WHERE boards.kind = 'digital' AND (? IS NULL OR boards.owner_id = ?) ORDER BY boards.id",
        midnight, owner_id, owner_id)
    return [{**row, "state": player_state(row)} for row in found]


def player_state(screen) -> str:
    if not screen["device"]:
        return "unpaired"
    if not screen["last_seen"] or time.time() - screen["last_seen"] > OFFLINE_SECONDS:
        return "offline"
    return "warning" if (screen["note"] or "").startswith("Refused") else "online"


def record_plays(device, plays: list) -> int:
    """Count plays of ads that were really booked on this player's board on that day."""
    now, counted = int(time.time()), 0
    with tx() as connection:
        for play in plays:
            ad = one("SELECT * FROM ads WHERE uid = ? AND board_id = ?", str(play["ad"]), device["board_id"])
            at = int(play["at"])
            if not ad or at > now + 120 or not device["enrolled_at"] - 120 <= at:
                continue
            if not ad["first_day"] <= datetime.fromtimestamp(at, NEPAL).date().isoformat() <= ad["last_day"]:
                continue
            play_id = str(uuid.UUID(str(play["id"]))) if on("play_replay") else str(uuid.uuid4())
            counted += connection.execute("INSERT OR IGNORE INTO plays VALUES (?,?,?,?)",
                                          (play_id, device["id"], ad["id"], at)).rowcount
    return counted
