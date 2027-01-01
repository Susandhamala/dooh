import io
from datetime import timedelta

import pytest

from adsrent import media, seed, services
from adsrent.db import db, one

PICTURE = seed.poster("Test", "", "#204030", "#a06020", (320, 200))


def booking(first=0, last=0, **extra):
    day = services.today()
    return {"csrf": "known", "brand": "Brand", "category": "Other", "first_day": (day + timedelta(first)).isoformat(),
            "last_day": (day + timedelta(last)).isoformat(), **extra}


def send(browser, board, form, picture=PICTURE):
    return browser.post(f"/boards/{board}", data={**form, "picture": (io.BytesIO(picture), "ad.png")})


def test_sign_in_with_demo_accounts(world):
    for name in ("susan", "user1", "dhamala"):
        answer = world.browser().post("/login", data={"csrf": "known", "username": name, "password": name})
        assert answer.status_code == 302
    assert world.browser("dhamala").get("/admin").status_code == 200


@pytest.mark.parametrize("target", ["//evil.test", "https://evil.test", "/\\evil.test", "/\t/evil.test"])
def test_sign_in_never_leaves_the_site(world, target):
    answer = world.browser().post("/login", data={"csrf": "known", "username": "susan", "password": "susan",
                                                  "next": target})
    assert answer.location == "/"


def test_book_then_approve(world):
    answer = send(world.browser("susan"), world.board, booking(1, 3))
    assert answer.status_code == 302 and answer.location.startswith("/ads/")
    assert world.value("SELECT total FROM ads ORDER BY id DESC LIMIT 1") == 300
    world.browser("user1").post(answer.location + "/decide", data={"csrf": "known", "decision": "approved"})
    assert world.value("SELECT status FROM ads ORDER BY id DESC LIMIT 1") == "approved"


@pytest.mark.parametrize("form", [booking(-1, 1), booking(2, 1), booking(0, 90), booking(179, 181),
                                  booking(category="Nope"), booking(brand=" "), booking(first_day="soon")])
def test_bad_bookings_are_refused(world, form):
    assert send(world.browser("susan"), world.board, form).status_code == 200
    assert world.value("SELECT COUNT(*) FROM ads") == 1


@pytest.mark.parametrize("picture", [b"", b"<script>alert(1)</script>", b"\x89PNG\r\n\x1a\nbroken"])
def test_files_that_are_not_pictures_are_refused(world, picture):
    assert send(world.browser("susan"), world.board, booking(), picture).status_code == 200
    assert world.value("SELECT COUNT(*) FROM ads") == 1


def test_a_full_board_takes_no_more_ads(world):
    with world.app.app_context():
        for name in ("user2", "user3", "user4", "user5", "susan"):
            world.book(name, world.board, name)
        with pytest.raises(services.Refused, match="full"):
            world.book("user2", world.board, "one too many")
        board = one("SELECT * FROM boards WHERE uid = ?", world.board)
        assert services.is_free(board, services.today() + timedelta(3), services.today() + timedelta(4))


def test_owner_cannot_book_own_board(world):
    with world.app.app_context(), pytest.raises(services.Refused):
        world.book("user1", world.board, "Mine")


def test_strangers_are_kept_out(world):
    ad, stranger = world.ad, world.browser("user2")
    assert stranger.get(f"/ads/{ad}").status_code == 404
    stranger.post(f"/ads/{ad}/cancel", data={"csrf": "known"})
    stranger.post(f"/ads/{ad}/decide", data={"csrf": "known", "decision": "removed", "reason": "x"})
    assert world.value("SELECT status FROM ads WHERE uid = ?", ad) == "approved"
    assert stranger.post(f"/boards/{world.board}/code", data={"csrf": "known"}).status_code == 404
    assert stranger.post(f"/boards/{world.board}/active", data={"csrf": "known"}).status_code == 404
    for page in ("/admin", "/admin/log", "/lab", "/lab.csv"):
        assert stranger.get(page).status_code == 404
        assert world.browser().get(page).status_code == 302


def test_picture_is_public_only_while_on_air(world):
    visitor = world.browser()
    assert visitor.get(f"/ads/{world.ad}/picture").status_code == 200
    with world.app.app_context():
        waiting = world.book("susan", world.board, "Waiting")
    assert visitor.get(f"/ads/{waiting}/picture").status_code == 404
    assert world.browser("susan").get(f"/ads/{waiting}/picture").status_code == 200


def test_disabled_user_is_out_at_once(world):
    browser = world.browser("user2")
    assert browser.get("/ads").status_code == 200
    user_id = world.value("SELECT id FROM users WHERE username = 'user2'")
    world.browser("dhamala").post(f"/admin/users/{user_id}/active", data={"csrf": "known"})
    assert browser.get("/ads").status_code == 302


def test_pictures_are_resized_for_the_board(world):
    from PIL import Image
    with world.app.app_context():
        digest = media.store(seed.poster("Big", "", "red", "blue", (900, 900)), 320, 200)
        assert Image.open(media.path(digest)).size == (320, 200)


def test_every_page_opens(world):
    world.player()
    boss = world.browser("dhamala")
    for page in ("/", "/?place=lab&kind=digital", "/?first_day=" + services.today().isoformat(), "/?first_day=x",
                 f"/boards/{world.board}", "/ads", "/owner", f"/ads/{world.ad}", "/admin", "/admin/log", "/lab", "/login"):
        assert boss.get(page).status_code == 200, page
    assert world.browser("user1").get("/owner").status_code == 200
    assert world.browser("user1").post(f"/boards/{world.board}/code", data={"csrf": "known"}).status_code == 200


def test_deleted_log_entry_is_noticed(world):
    from adsrent.security import broken_audit_entry
    with world.app.app_context():
        assert broken_audit_entry() is None
        db().execute("DELETE FROM audit WHERE id = 2")
        assert broken_audit_entry() == 3
