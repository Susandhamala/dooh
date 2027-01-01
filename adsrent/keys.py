"""API keys: who a program acts for, and what it may do."""

import hashlib
import secrets
import time
import uuid

from .db import one, rows, tx
from .security import audit, on
from .services import Refused, text

SCOPES = {
    "boards:read": "See boards, free days and prices",
    "bookings:write": "Upload pictures, and make, see and cancel your own bookings",
    "reports:read": "See play reports and the state of your screens",
    "approvals:write": "See, approve and reject requests for your boards",
}
LIFETIMES = [7, 30, 90, 365]  # days
MAX_KEYS = 5
PER_MINUTE = 60


def stored(key: str) -> str:
    """What the database holds. A key is 256 random bits, so one fast hash is enough; passwords need a slow one."""
    return hashlib.sha256(key.encode()).hexdigest() if on("api_key_hash") else key


def create(user, name: str | None, scopes: list[str], days: str | None) -> str:
    """Returns the key itself, for the only time."""
    if user["role"] == "superadmin":
        raise Refused("The superadmin works in the portal only, so a leaked key can never run the platform.")
    name = text(name, "A name", 40)
    chosen = [scope for scope in SCOPES if scope in scopes]
    if not chosen or len(chosen) != len(set(scopes)):
        raise Refused("Choose what the key may do.")
    if days not in map(str, LIFETIMES):
        raise Refused("Choose how long the key works.")
    key, now, uid = f"arc_{secrets.token_urlsafe(32)}", int(time.time()), str(uuid.uuid4())
    with tx() as connection:
        if one("SELECT COUNT(*) AS n FROM api_keys WHERE user_id = ? AND revoked_at IS NULL AND expires_at > ?",
               user["id"], now)["n"] >= MAX_KEYS:
            raise Refused(f"You have {MAX_KEYS} working keys. Revoke one first.")
        connection.execute("INSERT INTO api_keys (uid, user_id, name, hint, secret, scopes, created_at, expires_at)"
                           " VALUES (?,?,?,?,?,?,?,?)",
                           (uid, user["id"], name, key[:10], stored(key), " ".join(chosen), now, now + int(days) * 86400))
        audit(user["username"], "key.created", uid, f"{name}: {' '.join(chosen)}")
    return key


def revoke(user, uid: str) -> None:
    with tx() as connection:
        key = one("SELECT * FROM api_keys WHERE uid = ? AND user_id = ?", uid, user["id"])
        if not key:
            raise Refused("That key doesn't exist.")
        if key["revoked_at"] is None:
            connection.execute("UPDATE api_keys SET revoked_at = ? WHERE id = ?", (int(time.time()), key["id"]))
            audit(user["username"], "key.revoked", uid, key["name"])


def of(user) -> list[dict]:
    now = time.time()
    return [{**key, "scopes": key["scopes"].split(),
             "state": "revoked" if key["revoked_at"] else "expired" if key["expires_at"] <= now else "working"}
            for key in rows("SELECT * FROM api_keys WHERE user_id = ? ORDER BY revoked_at IS NOT NULL, id DESC LIMIT 30",
                            user["id"])]


def find(key: str):
    """The key's row with its owner, or None. Wrong, revoked and expired keys look the same from outside."""
    found = one("SELECT api_keys.* FROM api_keys JOIN users ON users.id = user_id"
                " WHERE secret = ? AND active = 1 AND role = 'user'", stored(key))
    if found and on("api_key_end") and (found["revoked_at"] is not None or found["expires_at"] <= time.time()):
        return None
    return found


def count(key) -> tuple[int, int]:
    """Count this request. Returns how many the key has left this minute (below 0: too many) and when that resets."""
    now = int(time.time())
    with tx() as connection:
        used = connection.execute(
            "INSERT INTO api_usage VALUES (?, ?, 1) ON CONFLICT (key_id) DO UPDATE SET"
            " used = CASE WHEN minute = excluded.minute THEN used + 1 ELSE 1 END, minute = excluded.minute RETURNING used",
            (key["id"], now // 60)).fetchone()["used"]
        connection.execute("UPDATE api_keys SET last_used = ? WHERE id = ?", (now, key["id"]))
    return PER_MINUTE - used, 60 - now % 60
