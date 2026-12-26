from test_hosted_invites import hosted, login, signup
from trpg_server.room_usage import record_room_usage, load_room_usage


def test_six_digit_invitation(tmp_path):
    app = hosted(tmp_path)
    owner, player, other = (app.test_client() for _ in range(3))
    login(owner, "organizer")
    def create(name):
        room = owner.post("/api/rooms", json=dict(name=name, room_mode="manual")).json["data"]
        return f'/api/rooms/{room["id"]}/invite-token', room

    lobby, _ = create("大厅")
    token = owner.post(lobby, json=dict(limit=2)).json["data"]["invite_token"]
    for client, name in [(player, "playera"), (other, "playerb")]:
        assert signup(client, name, token).status_code == 201
        login(client, name)
    url, room = create("雨夜")
    def rotate(**data):
        return owner.post(url, json=dict(enable_number=True, limit=1, **data)).json["data"]
    assert not owner.get(url).json['data']['policy'].get('number')
    assert owner.post(url, json=dict(enable_number=True, room_password="ab")).status_code == 400
    assert player.post(url, json=dict(enable_number=True)).status_code == 403
    inv = rotate(room_password="雨夜测试")
    number = inv["policy"]["number"]
    assert len(number) == 6 and number.isdigit()
    assert "password_hash" not in str(inv) and "雨夜测试" not in str(inv)
    assert "password_hash" not in str(owner.get(url).json)
    lookup, join = "/api/rooms/lookup", "/api/rooms/join"
    assert player.post(join, json=dict(room_code=room["room_code"])).status_code == 403
    assert player.post(lookup, json=dict(room_code=number)).status_code == 403
    assert player.post(join, json=dict(room_code=number, room_password="aaaa")).status_code == 403
    good = dict(room_code=number, room_password="雨夜测试")
    assert player.post(lookup, json=good).json["data"]["name"] == "雨夜"
    response = player.post(join, json=good)
    assert response.status_code == 200 and "password_hash" not in str(response.json)
    assert owner.get(url).json["data"]["policy"]["used"] == 1
    assert other.post(join, json=dict(invite_token=inv["invite_token"])).status_code == 403
    old = rotate()["policy"]["number"]
    new = rotate()["policy"]["number"]
    assert other.post(join, json=dict(room_code=old)).status_code == 403
    assert other.post(join, json=dict(room_code=new)).status_code == 200
    assert other.get(f'/api/rooms/{room["id"]}/usage').status_code == 403


def test_usage_only_averages_known_times(tmp_path):
    for timing in ({}, {"elapsed_ms": 1000}, {"elapsed_ms": 3000}):
        record_room_usage(tmp_path, dict(provider="lmstudio", model="fish", total_tokens=12, **timing))
    item = load_room_usage(tmp_path)["models"]["lmstudio/fish"]
    assert item["total_tokens"] == 36
    assert item["timed_requests"] == 2 and item["elapsed_ms"] == 4000


def test_invite_expiry_and_throttle(tmp_path, monkeypatch):
    from trpg_server import invitations
    app = hosted(tmp_path)
    owner = app.test_client()
    login(owner, "organizer")
    room = owner.post("/api/rooms", json=dict(name="限时", room_mode="manual")).json["data"]
    url = f'/api/rooms/{room["id"]}/invite-token'
    policy = owner.post(url, json=dict(enable_number=True, days=1)).json["data"]["policy"]
    lookup = "/api/rooms/lookup"
    data = dict(room_code=policy["number"])
    with monkeypatch.context() as patch:
        patch.setattr(invitations.time, "time", lambda: policy["expires"] + 1)
        with app.test_request_context():
            from flask import session
            session["user_id"] = 123
            assert invitations.numbered_room(data) == (None, None)
    assert owner.post(lookup, json=data).status_code == 200
    for _ in range(11):
        owner.post(lookup, json=dict(room_code="999999"))
    assert owner.post(lookup, json=data).status_code == 403


def test_player_facing_progress(tmp_path, monkeypatch):
    from trpg_server.routes.chat_helpers import _emit_thinking_stage
    app = hosted(tmp_path)
    seen = []
    monkeypatch.setattr(app.extensions["socketio"], "emit", lambda event, data, **kw: seen.append(data["label"]))
    with app.app_context():
        for name in ["scenario.read_module", "dice.roll", "combat.start"]:
            _emit_thinking_stage("1", "ai-1", "tool_call", "正在执行工具：" + name)
    assert seen == ["正在查阅剧本", "正在进行检定", "正在处理战斗"]
