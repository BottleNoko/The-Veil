"""The two existing entry points must authorize the same room under its write lock."""
import json
from contextlib import contextmanager

import pytest

from test_chat_turn_pipeline import _app, _login, _write_room
from trpg_server import room_clock


@pytest.mark.parametrize("route", ["r-1", "by-name/Test%20Room"])
@pytest.mark.parametrize("pulp", [False, True])
def test_record_membership_and_changes_while_waiting(tmp_path, monkeypatch, route, pulp):
    _write_room(tmp_path)
    path = tmp_path / "rooms/r-1/info.json"
    info = json.loads(path.read_bytes())
    info["members"].append(dict(user_id=2, username="player2", status="active", role="USER",
                                room_role="player", character_card=dict(name="露水", id="c2")))
    if pulp:
        info["pulp_level"] = "medium"
    before = json.dumps(info).encode()
    path.write_bytes(before)
    client = _app(tmp_path).test_client()

    def record():
        return client.post(f"/api/rooms/{route}/character-records",
                           json=dict(user_id=2, type="skill", target="侦查", amount=2),
                           headers={"X-CSRF-Token": "csrf"}).status_code

    _login(client, 3, "reader", "USER")
    assert record() == 403 and path.read_bytes() == before
    _login(client, 2, "player2", "USER")
    with monkeypatch.context() as m:
        newer = json.dumps({**info, "members": info["members"][:1]}).encode()

        @contextmanager
        def removed(folder):
            path.write_bytes(newer)
            yield
        m.setattr(room_clock, "room_lock", removed)
        assert record() == 403 and path.read_bytes() == newer
    path.write_bytes(before)
    assert record() == 201
    assert b"skill_changes" in path.read_bytes()


@pytest.mark.parametrize("route", ["r-1", "by-name/Test%20Room"])
@pytest.mark.parametrize("mode", ["ai", "manual", "human_assisted"])
def test_record_authority_at_write_time(tmp_path, monkeypatch, route, mode):
    _write_room(tmp_path)
    path = tmp_path / "rooms/r-1/info.json"
    info = json.loads(path.read_bytes())
    info.update(kp_control=mode, ai_kp_enabled=mode != "manual")
    for uid in (2, 3):
        info["members"].append(dict(user_id=uid, username=f"p{uid}", room_role="member",
                                    character_card=dict(name=f"c{uid}", id=f"c{uid}")))
    client = _app(tmp_path).test_client()
    headers = {"X-CSRF-Token": "csrf"}
    url = f"/api/rooms/{route}/character-records"
    target = {"username": "p2"} if route.startswith("by-name") else {"user_id": 2}

    def save():
        path.write_text(json.dumps(info), encoding="utf-8")
        return path.read_bytes()

    def write(expected, kind="damage"):
        before = save()
        response = client.post(url, json=dict(target, type=kind, value=1), headers=headers)
        assert response.status_code == expected
        if expected == 201:
            return response.get_json()["data"]["record"]["id"]
        assert path.read_bytes() == before

    _login(client, 3, "p3", "USER")
    for kind in ("damage", "san", "item", "skill"):
        write(403, kind)
    actor = info["members"][2]
    actor["room_role"] = "admin"
    if mode == "human_assisted":
        write(403)
        actor["kp_seat"] = "assistant"
    write(201)
    actor.pop("kp_seat", None)
    actor["is_spectator"] = True
    write(403)
    actor["is_spectator"] = False
    actor["kp_suspended"] = True
    write(403)

    # A spectator switch can occur after the site's global request guard ran.
    _login(client, 2, "p2", "USER")
    save()
    with monkeypatch.context() as patch:
        @contextmanager
        def switch(folder):
            info["members"][1]["is_spectator"] = True
            switched = save()
            yield
            assert path.read_bytes() == switched
        patch.setattr(room_clock, "room_lock", switch)
        assert client.post(url, json=dict(target, type="san"), headers=headers).status_code == 403

    _login(client)
    if mode == "human_assisted":
        write(403)
        info["members"][0]["kp_seat"] = "primary"
    write(403)  # A spectator has no playable character.
    info["members"][1]["is_spectator"] = False
    rid = write(201)
    archived = json.loads(path.read_bytes())
    archived["archived"] = True
    info.update(archived)
    write(409)
    before = path.read_bytes()
    assert client.delete(f"/api/rooms/r-1/character-records/{rid}", headers=headers).status_code == 409
    assert path.read_bytes() == before
    info["archived"] = False
    save()
    assert client.delete(f"/api/rooms/r-1/character-records/{rid}", headers=headers).status_code == 200
