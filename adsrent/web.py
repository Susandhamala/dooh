"""The pages people use."""

import csv
import io
import json
import time
from datetime import timedelta

from flask import (Blueprint, Response, abort, current_app, flash, g, jsonify, redirect, render_template, request, send_file, session,
                   url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import api, keys, media, services
from controls import CONTROLS
from .db import one, rows, tx
from .security import audit, broken_audit_entry, locked, login_required, record_failure, superadmin_required

bp = Blueprint("web", __name__)
NO_USER = generate_password_hash("nobody")  # so an unknown name takes as long as a wrong password


def attempt(action, done: str) -> bool:
    """Run an action and tell the person how it went."""
    try:
        action()
    except (services.Refused, media.BadPicture) as error:
        flash(str(error), "bad")
        return False
    if done:
        flash(done, "good")
    return True


def board_or_404(uid: str, mine: bool = False):
    board = one("SELECT boards.*, users.name AS owner FROM boards JOIN users ON users.id = owner_id WHERE uid = ?", uid)
    allowed = board and g.user and (board["owner_id"] == g.user["id"] or g.user["role"] == "superadmin")
    if not board or not (allowed or (board["active"] and not mine)):
        abort(404)
    return board


def pins(boards) -> list[dict]:
    return [{"id": board["uid"], "title": board["title"], "place": board["place"], "price": f"NPR {board['price']:,}",
             "url": url_for("web.board", uid=board["uid"]), "lat": board["lat"], "lng": board["lng"]}
            for board in boards if board["lat"] is not None]


# --- public -----------------------------------------------------------------------------------

@bp.get("/")
def home():
    asked = {key: request.args.get(key, "").strip() for key in ("place", "kind", "first_day", "last_day")}
    try:
        boards = services.find_boards(**asked)
    except services.Refused as error:
        flash(str(error), "bad")
        boards = services.find_boards(asked["place"], asked["kind"])
    on_air = {row["board_id"]: row for row in rows(
        "SELECT board_id, uid, brand FROM ads WHERE status = 'approved' AND first_day <= ? AND last_day >= ?"
        " ORDER BY id DESC", services.today().isoformat(), services.today().isoformat())}
    showing = [(board, on_air[board["id"]]) for board in boards if board["id"] in on_air]
    return render_template("home.html", boards=boards, asked=asked, on_air=on_air, showing=showing, pins=pins(boards))


@bp.route("/boards/<uid>", methods=["GET", "POST"])
def board(uid: str):
    found = board_or_404(uid)
    if request.method == "POST":
        if g.user is None:
            return redirect(url_for("web.login", next=request.path))
        upload = request.files.get("picture")
        made = []
        if attempt(lambda: made.append(services.book(g.user, found, request.form, upload.read() if upload else b"")),
                   "Request sent. The board owner will answer it."):
            return redirect(url_for("web.ad", uid=made[0]))
    start = services.today()
    playing = rows(services.AD_SQL + "WHERE ads.board_id = ? AND ads.status = 'approved' AND ads.first_day <= ?"
                   " AND ads.last_day >= ? ORDER BY ads.id", found["id"], start.isoformat(), start.isoformat())
    return render_template("board.html", board=found, months=services.months(found), categories=services.CATEGORIES,
                           today=start, last_bookable=start + timedelta(days=services.BOOK_AHEAD_DAYS), playing=playing,
                           pins=pins([found]), form=request.form, max_days=services.MAX_DAYS)


@bp.get("/credits")
def credits():
    return render_template("credits.html")


@bp.route("/login", methods=["GET", "POST"])
def login():
    target = request.values.get("next", "")
    if not target.startswith("/") or target.startswith("//") or "\\" in target or not target.isprintable():
        target = "/"
    if request.method == "POST":
        name = request.form.get("username", "").strip().lower()[:40]
        bucket = f"login:{request.remote_addr}:{name}"
        if locked(bucket):
            abort(429, "Too many wrong passwords. Wait 5 minutes and try again.")
        user = one("SELECT * FROM users WHERE username = ?", name)
        right = check_password_hash(user["password"] if user else NO_USER, request.form.get("password", ""))
        if user and right and user["active"]:
            session.clear()
            session["user_id"] = user["id"]
            audit(user["username"], "login.ok")
            return redirect(target)
        record_failure(bucket)
        audit("visitor", "login.failed", name)
        flash("Wrong username or password.", "bad")
    return render_template("login.html", next=target)


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("web.home"))


# --- advertiser -------------------------------------------------------------------------------

@bp.get("/ads")
@login_required
def ads():
    mine = rows(services.AD_SQL + "WHERE ads.user_id = ? ORDER BY ads.id DESC", g.user["id"])
    return render_template("ads.html", ads=mine)


@bp.get("/ads/<uid>")
@login_required
def ad(uid: str):
    found = services.find_ad(g.user, uid) or abort(404)
    return render_template("ad.html", ad=found, steps=services.timeline(found))


@bp.get("/ads/<uid>/picture")
def picture(uid: str):
    """Public only while the ad is on air; before and after that, for the people it concerns."""
    found = one("SELECT * FROM ads WHERE uid = ?", uid) or abort(404)
    now = services.today().isoformat()
    public = found["status"] == "approved" and found["first_day"] <= now <= found["last_day"]
    if not public and (g.user is None or not services.find_ad(g.user, uid)):
        abort(404)
    return send_file(media.path(found["sha256"]), mimetype="image/jpeg")


@bp.post("/ads/<uid>/cancel")
@login_required
def cancel(uid: str):
    attempt(lambda: services.cancel(g.user, uid), "Ad cancelled.")
    return redirect(url_for("web.ads"))


@bp.post("/ads/<uid>/decide")
@login_required
def decide(uid: str):
    answer = request.form.get("decision", "")
    attempt(lambda: services.decide(g.user, uid, answer, request.form.get("reason", "")), f"Ad {answer}.")
    return redirect(url_for("web.ad", uid=uid))


# --- board owner ------------------------------------------------------------------------------

@bp.route("/owner", methods=["GET", "POST"])
@login_required
def owner():
    if request.method == "POST" and attempt(lambda: services.add_board(g.user, request.form), "Board added."):
        return redirect(url_for("web.owner"))
    requests = rows(services.AD_SQL + "WHERE boards.owner_id = ? AND ads.status IN ('pending','approved')"
                    " AND ads.last_day >= ? ORDER BY ads.first_day", g.user["id"], services.today().isoformat())
    return render_template("owner.html", screens=services.screens(g.user["id"]), form=request.form,
                           prints=rows("SELECT * FROM boards WHERE owner_id = ? AND kind = 'print'", g.user["id"]),
                           waiting=[ad for ad in requests if ad["status"] == "pending"],
                           running=[ad for ad in requests if ad["status"] == "approved"])


@bp.post("/boards/<uid>/code")
@login_required
def player_code(uid: str):
    found, made = board_or_404(uid, mine=True), []
    if not attempt(lambda: made.append(services.make_code(g.user, found)), ""):
        return redirect(url_for("web.owner"))
    return render_template("code.html", board=found, code=made[0], server=request.host_url.rstrip("/"),
                           door=current_app.config["PLAYER_DOOR"])


@bp.get("/boards/<uid>/player.json")
@login_required
def player_status(uid: str):
    """Lets the pairing page say when the screen is connected."""
    found = board_or_404(uid, mine=True)
    device = one("SELECT uid FROM devices WHERE board_id = ? AND revoked_at IS NULL", found["id"])
    return jsonify(device=device["uid"] if device else None)


@bp.post("/boards/<uid>/active")
@login_required
def board_active(uid: str):
    found = board_or_404(uid, mine=True)
    with tx() as connection:
        connection.execute("UPDATE boards SET active = 1 - active WHERE id = ?", (found["id"],))
        audit(g.user["username"], "board.hidden" if found["active"] else "board.shown", uid)
    return redirect(url_for("web.owner"))


@bp.post("/players/<uid>/revoke")
@login_required
def revoke(uid: str):
    attempt(lambda: services.revoke(g.user, uid), "Player revoked. It can't fetch or report anything now.")
    return redirect(url_for("web.admin" if g.user["role"] == "superadmin" else "web.owner"))


# --- developer --------------------------------------------------------------------------------

@bp.route("/developer", methods=["GET", "POST"])
@login_required
def developer():
    made = []
    if request.method == "POST":
        attempt(lambda: made.append(keys.create(g.user, request.form.get("name"), request.form.getlist("scopes"),
                                                request.form.get("days"))), "")
    return render_template("developer.html", keys=keys.of(g.user), scopes=keys.SCOPES, lifetimes=keys.LIFETIMES,
                           limit=keys.PER_MINUTE, most=keys.MAX_KEYS, new=made[0] if made else None,
                           form={} if made else request.form, asked=[] if made else request.form.getlist("scopes"))


@bp.post("/developer/<uid>/revoke")
@login_required
def key_revoke(uid: str):
    attempt(lambda: keys.revoke(g.user, uid), "Key revoked. Programs that use it are refused from now on.")
    return redirect(url_for("web.developer"))


@bp.get("/developer/docs")
def api_docs():
    return render_template("api_docs.html", api=api.description(), address=request.host_url.rstrip("/"),
                           limit=keys.PER_MINUTE, today=services.today())


# --- superadmin -------------------------------------------------------------------------------

@bp.get("/admin")
@superadmin_required
def admin():
    return render_template(
        "admin.html", users=rows("SELECT * FROM users ORDER BY id"),
        ads=rows(services.AD_SQL + "WHERE ads.status IN ('pending','approved') ORDER BY ads.status DESC, ads.id DESC"),
        screens=services.screens(),
        alerts=rows("SELECT * FROM audit WHERE action IN ('player.refused','login.failed') ORDER BY id DESC LIMIT 8"))


@bp.post("/admin/users/<int:user_id>/active")
@superadmin_required
def user_active(user_id: int):
    user = one("SELECT * FROM users WHERE id = ? AND role = 'user'", user_id) or abort(404)
    with tx() as connection:
        connection.execute("UPDATE users SET active = 1 - active WHERE id = ?", (user_id,))
        audit(g.user["username"], "user.disabled" if user["active"] else "user.enabled", user["username"])
    return redirect(url_for("web.admin"))


@bp.get("/admin/log")
@superadmin_required
def log():
    return render_template("log.html", entries=rows("SELECT * FROM audit ORDER BY id DESC LIMIT 200"),
                           total=one("SELECT COUNT(*) AS n FROM audit")["n"], broken=broken_audit_entry())


@bp.route("/lab", methods=["GET", "POST"])
@superadmin_required
def lab():
    if request.method == "POST":
        from lab.runner import run_attacks
        results = run_attacks()
        with tx() as connection:
            connection.execute("INSERT INTO lab_runs (at, results) VALUES (?,?)", (int(time.time()), json.dumps(results)))
            audit(g.user["username"], "lab.run", detail=f"{sum(r['stopped'] for r in results)}/{len(results)} stopped")
        return redirect(url_for("web.lab"))
    last = one("SELECT * FROM lab_runs ORDER BY id DESC LIMIT 1")
    return render_template("lab.html", run=last, results=json.loads(last["results"]) if last else [], controls=CONTROLS)


@bp.get("/lab.csv")
@superadmin_required
def lab_csv():
    last = one("SELECT * FROM lab_runs ORDER BY id DESC LIMIT 1") or abort(404)
    results, out = json.loads(last["results"]), io.StringIO()
    writer = csv.DictWriter(out, results[0].keys())
    writer.writeheader()
    writer.writerows(results)
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=attack-results.csv"})
