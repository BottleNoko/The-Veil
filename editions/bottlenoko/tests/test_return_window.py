"""Room return and pagination. All data belongs to a temporary room."""
import gzip
import json
import random

import pytest

from test_chat_turn_pipeline import _app, _login, _write_room
from trpg_server.props import policy
from trpg_server.room_ops import visibility as vis
from trpg_server.room_ops.storage import _write_messages


def reference(rows, limit, before):
    """Original pagination over the complete, already filtered history."""
    end = len(rows)
    if before:
        end = next((i for i in reversed(range(end)) if str(rows[i].get("id") or "") == before), -1)
        if end < 0:
            return None
    start = max(0, end - max(1, min(limit, 100)))
    while start and not rows[start].get("id"):
        start -= 1
    return dict(messages=rows[start:end], messages_before=str(rows[start]["id"]) if start else None)


def test_old_cursors_and_private_rows(monkeypatch):
    rng = random.Random(841)
    info = dict(creator_id=1, members=[dict(user_id=i, is_active=True, status="active",
                                          is_spectator=i == 3) for i in (1, 2, 3)])
    for n in (0, 1, 60, 170, 1000):
        messages = []
        for i in range(n):
            row = {"id":str(i % 130), "type":"player", "content":str(i)}
            row.update(rng.choice([{}, {"id":""}, {"id":None}, {"private":True},
                                   {"metadata":{"kp_only":True}}, {"type":"kp_whispers"},
                                   {"metadata":{"revealed_to":[2]}}, {"revealed_to":[3]}]))
            messages.append(row)
        monkeypatch.setattr(vis,"_read_messages",lambda folder: messages)
        for uid in (1, 2, 3):
            visible = policy.filter_messages(messages, None if uid == 3 else uid, is_kp=uid==1)
            for limit in (-2, 0, 1, 50, 100, 400):
                for before in (None, "17", "60", "0", "gone"):
                    assert vis.visible_page(".",info,uid,limit,before) == reference(visible,limit,before)


def test_recent_page_does_not_filter_the_whole_log(monkeypatch):
    from trpg_server import room_kp
    visited = []
    def inspect(row):
        visited.append(row["id"])
        return False
    monkeypatch.setattr(room_kp, "sealed_message", inspect)
    monkeypatch.setattr(vis, "_read_messages", lambda _: [dict(id=str(i)) for i in range(10000)])
    page = vis.visible_page(".", {}, 2, 50)
    assert len(visited) == 51 and page["messages_before"] == "9950"


@pytest.fixture
def session(tmp_path):
    _write_room(tmp_path)
    room=tmp_path/"rooms/r-1"
    path=room/"info.json"
    info=json.loads(path.read_text())
    info["visibility"]="private"
    info["members"].append(dict(user_id=2,username="user2",room_role="player",status="active",is_active=True))
    path.write_text(json.dumps(info))
    messages=[dict(id=f"m{i}",type="player",content="房间消息"*50+str(i)) for i in range(150)]
    messages.append(dict(id="sealed",type="prop",content="秘密",metadata={"revealed_to":[1]}))
    _write_messages(room,messages)
    return _app(tmp_path).test_client()


@pytest.mark.parametrize("url",["?message_limit=50","/messages?message_limit=50",
                                 "/messages?message_limit=50&before_message=m100"])
def test_gzip_is_per_reader(session,url):
    route="/api/rooms/r-1"+url
    def get(encoding="gzip",**extra):
        return session.get(route,headers={"Accept-Encoding":encoding,**extra})
    assert get().status_code==401
    _login(session,2,"user2","USER")
    raw=get("identity")
    resp=get()
    assert raw.status_code==resp.status_code==200
    assert "Accept-Encoding" in resp.vary and resp.cache_control.private and resp.cache_control.no_store
    assert resp.headers["Content-Encoding"]=="gzip" and len(resp.data)<len(raw.data)
    assert gzip.decompress(resp.data)==raw.data and b'"sealed"' not in raw.data
    assert len(raw.json["data"]["messages"])==50
    assert "Content-Encoding" not in get("gzip;q=0").headers
    assert "Content-Encoding" not in get(Range="bytes=0-5").headers
    assert "Content-Encoding" not in session.get("/api/rooms/r-1/messages",headers={"Accept-Encoding":"gzip"}).headers
    _login(session)
    if "before" not in url:
        assert b'"sealed"' in gzip.decompress(get().data)
    _login(session,3,"user3","USER")
    assert get().status_code in (403,404)
    _login(session,2,"user2","USER")
    session.application.config["HTTP_GZIP_ENABLED"]=False
    assert get().data==raw.data
