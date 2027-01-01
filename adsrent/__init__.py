"""AdsRentCyber: a small billboard marketplace whose screens only play what the platform signed."""

from datetime import date, datetime
from pathlib import Path

from flask import Flask, g, render_template, request

import controls as control_list

from . import api, db, device_api, places, security, services, web


def create_app(data: Path | str, controls: frozenset = control_list.ALL) -> Flask:
    data = Path(data)
    (data / "media").mkdir(parents=True, exist_ok=True, mode=0o700)
    app = Flask(__name__)
    app.config.update(
        DATA=data, CONTROLS=controls,
        SECRET_KEY=security.secret_file(data / "session.key"),
        SIGNING_SEED=security.secret_file(data / "signing.key"),
        AUDIT_KEY=security.secret_file(data / "audit.key"),
        PLAYER_DOOR=None,  # the address screens on the network use, when run.py opens one
        MAX_CONTENT_LENGTH=9 * 1024 * 1024,
        SESSION_COOKIE_NAME="adsrentcyber", SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
    )
    app.before_request(security.load_user)
    app.before_request(security.check_csrf)
    app.teardown_appcontext(db.close)
    app.register_blueprint(web.bp)
    app.register_blueprint(device_api.bp)
    app.register_blueprint(api.bp)
    app.jinja_env.globals.update(csrf_token=security.csrf_token, slots=services.SLOTS, can_decide=services.can_decide,
                                 ad_story=services.ad_story, shape=services.shape,
                                 setting_of=places.setting, settings=places.SETTINGS, booking_number=services.booking_number)
    app.jinja_env.filters.update(
        npr=lambda amount: f"NPR {amount:,}",
        day=lambda value: f"{date.fromisoformat(value):%d %b %Y}",
        when=lambda at: f"{datetime.fromtimestamp(at, services.NEPAL):%d %b %Y, %H:%M}" if at else "never")

    @app.after_request
    def headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob: data: https://tile.openstreetmap.org; object-src 'none'; base-uri 'none'; form-action 'self';"
            " frame-ancestors 'none'")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if g.get("user") is not None:
            response.headers["Cache-Control"] = "no-store"
        return response

    def error_page(error):
        if request.path.startswith("/api/"):
            return api.problem(error.code, {404: "not_found", 405: "wrong_method", 413: "too_large"}.get(error.code, "failed"),
                               {404: "Nothing here. Check the address.", 413: "Send a picture of up to 8 MB.",
                                500: "Something broke on our side. Try again."}.get(error.code, error.description))
        return render_template("error.html", error=error), error.code

    for code in (400, 404, 405, 413, 429, 500):
        app.register_error_handler(code, error_page)

    with app.app_context():
        db.prepare()
    return app
