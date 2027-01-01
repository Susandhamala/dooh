"""What a player talks to. Every request after enrolment is signed with the player's own key."""

import base64
import hashlib
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from flask import Blueprint, abort, g, jsonify, request, send_file

from . import media, services
from .db import db, one
from .security import locked, on, record_failure

CLOCK_SECONDS = 120

bp = Blueprint("device", __name__, url_prefix="/device")


@bp.errorhandler(400)
@bp.errorhandler(401)
@bp.errorhandler(404)
@bp.errorhandler(429)
def failed(error):
    return jsonify(error=error.description), error.code


def signed_message(method: str, path: str, at: str, body: bytes) -> bytes:
    return "\n".join([method, path, at, hashlib.sha256(body).hexdigest()]).encode()


def check_signature(public_key: str, signature: str, message: bytes) -> bool:
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key, validate=True))
        key.verify(base64.b64decode(signature, validate=True), message)
        return True
    except (InvalidSignature, ValueError):
        return False


@bp.before_request
def authenticate():
    if request.endpoint == "device.enrol":
        return
    device = one("SELECT * FROM devices WHERE uid = ?", request.headers.get("X-Device", ""))
    if not device or (device["revoked_at"] is not None and on("device_revocation")):
        abort(401, "Unknown or revoked player.")
    if on("device_auth"):
        at = request.headers.get("X-Time", "")
        fresh = at.isascii() and at.isdigit() and len(at) < 12 and abs(int(at) - time.time()) <= CLOCK_SECONDS
        message = signed_message(request.method, request.path, at, request.get_data())
        if not fresh or not check_signature(device["public_key"], request.headers.get("X-Signature", ""), message):
            abort(401, "Bad signature or clock.")
    db().execute("UPDATE devices SET last_seen = ? WHERE id = ?", (int(time.time()), device["id"]))
    g.device = device


@bp.post("/enrol")
def enrol():
    bucket = f"enrol:{request.remote_addr}"
    if locked(bucket):
        abort(429, "Too many wrong codes. Wait 5 minutes.")
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        abort(400, "Send a code, a public key and a signature.")
    code, key = str(body.get("code", "")), str(body.get("public_key", ""))
    if not check_signature(key, str(body.get("signature", "")), f"enrol:{code}".encode()):
        abort(400, "The player must prove it holds its key.")
    try:
        return jsonify(services.enrol(code, key))
    except services.Refused as error:
        record_failure(bucket)
        abort(400, str(error))


@bp.get("/manifest")
def manifest():
    return jsonify(services.manifest(g.device["board_id"]))


@bp.get("/media/<digest>")
def picture(digest: str):
    if not one("SELECT 1 FROM ads WHERE board_id = ? AND sha256 = ? AND status = 'approved'",
               g.device["board_id"], digest):
        abort(404, "Not on this board.")
    return send_file(media.path(digest), mimetype="image/jpeg")


@bp.post("/status")
def status():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        abort(400, "Send the player's status.")
    try:
        services.record_status(g.device, body)
    except (TypeError, ValueError, OverflowError):
        abort(400, "That status is damaged.")
    return jsonify(ok=True)


@bp.post("/plays")
def plays():
    body = request.get_json(silent=True)
    batch = body.get("plays") if isinstance(body, dict) else None
    if not isinstance(batch, list) or len(batch) > 500:
        abort(400, "Send up to 500 plays.")
    try:
        return jsonify(counted=services.record_plays(g.device, batch))
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        abort(400, "A play needs an id, an ad and a time.")
