import json

import pytest

from adsrent import seed, services
from adsrent.db import one
from player.agent import Agent, Rejected


def names(agent):
    return [item["brand"] for item in agent.playable()]


def test_plays_and_reports(world):
    agent = world.player()
    assert names(agent) == ["Good ad"]
    agent.played(agent.playable()[0])
    agent.report()
    assert agent.queue == []
    assert world.value("SELECT COUNT(*) FROM plays") == 1


def test_take_down_reaches_the_screen(world):
    agent = world.player()
    with world.app.app_context():
        services.decide(seed.person("dhamala"), world.ad, "removed", "Complaint")
    agent.sync()
    assert names(agent) == []


def test_keeps_playing_offline_and_after_a_restart(world):
    agent = world.player()

    def offline(*_):
        raise OSError("no network")

    again = Agent(agent.folder, offline, clock=agent.clock)
    with pytest.raises(OSError):
        again.sync()
    assert names(again) == ["Good ad"]
    again.played(again.playable()[0])
    with pytest.raises(OSError):
        again.report()
    assert len(Agent(agent.folder, offline).queue) == 1


def test_playlist_is_signed_again_before_it_expires(world):
    with world.app.app_context():
        first = services.manifest(1)
        assert services.manifest(1) == first
        from adsrent.db import db
        db().execute("UPDATE manifests SET expires_at = expires_at - ?", (services.MANIFEST_SECONDS // 2 + 5,))
        assert services.manifest(1) != first


def test_a_picture_changed_on_disk_is_not_shown(world):
    agent = world.player()
    next((agent.folder / "cache").iterdir()).write_bytes(b"changed")
    assert names(agent) == []
    agent.sync()
    assert names(agent) == ["Good ad"]


def test_pairing_code_works_once_and_replaces_the_old_player(world):
    with world.app.app_context():
        code = services.make_code(seed.person("user1"), one("SELECT * FROM boards WHERE uid = ?", world.board))
    first = Agent(world.folder / "one", world.send)
    first.enrol(code)
    first.sync()
    with pytest.raises(Rejected, match="enrolment failed"):
        Agent(world.folder / "two", world.send).enrol(code)
    world.player()
    with pytest.raises(Rejected, match="401"):
        first.sync()


def test_player_refuses_a_server_with_another_key(world):
    with world.app.app_context():
        code = services.make_code(seed.person("user1"), one("SELECT * FROM boards WHERE uid = ?", world.board))
    agent = Agent(world.folder / "pinned", world.send)
    with pytest.raises(Rejected, match="does not match"):
        agent.enrol(code.split(".")[0] + "." + "0" * 32)
    assert not agent.enrolled


@pytest.mark.parametrize("body", [b"", b"[]", b'{"plays": 5}', b'{"plays": [1]}', b'{"plays": [{"id": "x"}]}'])
def test_damaged_play_reports_are_refused(world, body):
    with pytest.raises(Rejected, match="400"):
        world.player().request("POST", "/device/plays", body)


def test_plays_of_other_boards_ads_do_not_count(world):
    agent = world.player(world.other_board)
    agent.queue = [{"id": "11111111-1111-4111-8111-111111111111", "ad": world.ad, "at": int(agent.clock())}]
    agent.report()
    assert world.value("SELECT COUNT(*) FROM plays") == 0


def test_damaged_answers_never_stop_the_player(world):
    agent = world.player()
    for answer in (b"", b"[]", b"{}", json.dumps({"payload": "!!", "signature": "!!"}).encode()):
        agent.send = lambda *_, answer=answer: (200, answer)
        with pytest.raises(Rejected):
            agent.sync()
    assert names(agent) == ["Good ad"]


def test_status_reaches_the_owner(world):
    agent = world.player()
    agent.tell({"model": "Raspberry Pi 4 <b>", "temperature": 51, "note": "", "showing": world.ad})
    page = world.browser("user1").get("/owner").text
    assert "Online, playlist checked" in page and "Raspberry Pi 4 &lt;b&gt;, 51 °C" in page and "Showing now: Good ad" in page


def test_a_refusal_raises_an_alarm_once(world):
    agent = world.player()
    for _ in range(3):
        agent.tell({"note": "Refused: signature is not the platform's"})
    assert world.value("SELECT COUNT(*) FROM audit WHERE action = 'player.refused'") == 1
    assert "A screen refused something" in world.browser("dhamala").get("/admin").text


def test_a_screen_cannot_show_another_boards_ad_to_its_owner(world):
    world.player(world.other_board).tell({"showing": world.ad})
    assert "Showing now" not in world.browser("user1").get("/owner").text


@pytest.mark.parametrize("status", [b"[]", b'{"temperature": "hot"}', b'{"version": null}', b'{"temperature": 1e999}'])
def test_damaged_status_is_refused(world, status):
    with pytest.raises(Rejected, match="400"):
        world.player().request("POST", "/device/status", status)


def test_the_network_door_is_for_players_only(world):
    import run
    from werkzeug.test import Client
    door = Client(run.players_only(world.app))
    for path in ("/", "/login", "/static/style.css", "/device", "//login", "/device/../login"):
        assert door.get(path).status_code == 404, path
    assert door.get("/device/manifest").status_code == 401


def test_pairing_page_hears_when_a_screen_connects(world):
    owner, url = world.browser("user1"), f"/boards/{world.board}/player.json"
    assert owner.get(url).json["device"] is None
    agent = world.player()
    assert owner.get(url).json["device"] == agent.state["device"]
    assert world.browser("user2").get(url).status_code == 404


def test_the_network_portal_needs_the_secret_link(world):
    import run
    from werkzeug.test import Client
    key = "a" * 16
    stranger = Client(run.link_only(world.app, key))
    for path in ("/", "/login", "/open/", "/open/" + "b" * 16, "/open/é", "/static/app.js"):
        assert stranger.get(path).status_code == 403, path
    assert stranger.get("/", headers={"Cookie": "adsrentcyber_link=wrong"}).status_code == 403
    assert stranger.get("/device/manifest").status_code == 401
    friend = Client(run.link_only(world.app, key))
    assert friend.get("/open/" + key).status_code == 303
    assert friend.get("/login").status_code == 200
