"""Keys, sign-in, form tokens, rate limit and the audit chain."""

import hashlib
import hmac
import json
import os
import secrets
import time
from functools import wraps
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from flask import abort, current_app, g, redirect, request, session, url_for

from .db import one, rows, tx

MAX_FAILURES = 5
LOCK_SECONDS = 300


def on(control: str) -> bool:
    return control in current_app.config["CONTROLS"]


# --- keys -------------------------------------------------------------------------------------

def secret_file(path: Path) -> bytes:
    """32 random bytes, made on first use and readable only by the account that runs the portal."""
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return path.read_bytes()
    value = secrets.token_bytes(32)
    with os.fdopen(descriptor, "wb") as file:
        file.write(value)
    return value


def signing_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(current_app.config["SIGNING_SEED"])


def platform_key() -> bytes:
    return signing_key().public_key().public_bytes_raw()


# --- who is asking ----------------------------------------------------------------------------

def load_user() -> None:
    g.user = one("SELECT * FROM users WHERE id = ? AND active = 1", session.get("user_id", 0))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("web.login", next=request.path if request.method == "GET" else "/"))
        return view(*args, **kwargs)
    return wrapped


def superadmin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user["role"] != "superadmin":
            abort(404)
        return view(*args, **kwargs)
    return wrapped


# --- form tokens ------------------------------------------------------------------------------

def csrf_token() -> str:
    return session.setdefault("csrf", secrets.token_urlsafe(32))


def check_csrf() -> None:
    if request.method != "POST" or request.endpoint is None or request.blueprint in ("device", "api") or not on("csrf"):
        return
    expected = session.get("csrf", "")
    if not expected or not hmac.compare_digest(expected.encode(), request.form.get("csrf", "").encode()):
        abort(400, "This form has expired. Go back, reload the page and try again.")


# --- JSON requests ----------------------------------------------------------------------------

def json_object() -> dict | None:
    """The JSON object sent, or None for anything else, including one nested deep enough to upset the parser."""
    try:
        sent = request.get_json(silent=True)
    except RecursionError:
        return None
    return sent if isinstance(sent, dict) else None


# --- rate limit -------------------------------------------------------------------------------

def locked(bucket: str) -> bool:
    since = int(time.time()) - LOCK_SECONDS
    return on("login_limit") and one(
        "SELECT COUNT(*) AS n FROM failures WHERE bucket = ? AND at > ?", bucket, since)["n"] >= MAX_FAILURES


def record_failure(bucket: str) -> None:
    now = int(time.time())
    with tx() as connection:
        connection.execute("DELETE FROM failures WHERE at < ?", (now - LOCK_SECONDS,))
        connection.execute("INSERT INTO failures VALUES (?, ?)", (bucket, now))


# --- audit chain ------------------------------------------------------------------------------

def _entry_hash(prev: str, entry: list) -> str:
    message = json.dumps([prev, *entry], ensure_ascii=False, separators=(",", ":")).encode()
    return hmac.new(current_app.config["AUDIT_KEY"], message, hashlib.sha256).hexdigest()


def audit(actor: str, action: str, target: str = "", detail: str = "") -> None:
    if g.get("api_key"):  # so the log tells a person's own click from a program using their key
        detail = f"{detail} (API key {g.api_key['hint']})".strip()
    with tx() as connection:
        last = connection.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
        prev = last["hash"] if last else "0" * 64
        entry = [int(time.time()), actor, action, target, detail]
        connection.execute(
            "INSERT INTO audit (at, actor, action, target, detail, prev, hash) VALUES (?,?,?,?,?,?,?)",
            (*entry, prev, _entry_hash(prev, entry)))


def broken_audit_entry() -> int | None:
    """The first log entry that was changed, or that follows a deleted one. None when all is well."""
    if not on("audit_chain"):
        return None
    prev = "0" * 64
    for row in rows("SELECT * FROM audit ORDER BY id"):
        entry = [row["at"], row["actor"], row["action"], row["target"], row["detail"]]
        if row["prev"] != prev or not hmac.compare_digest(row["hash"], _entry_hash(prev, entry)):
            return row["id"]
        prev = row["hash"]
    return None
