"""Real Flask authorization, temporary rooms and the browser opt-in protocol."""
import copy
import json
from pathlib import Path

import pytest

from test_chat_turn_pipeline import _login
from test_return_window import session  # noqa: F401
from test_atlas_cache import engine  # noqa: F401

PATH = "/api/rooms/r-1?message_limit=50"
HEAD = {"X-Veil-Viewer":"2", "X-Veil-Return":"new"}
PUBLIC = Path(__file__).resolve().parents[1] / "dist/public"


def prepare(client, tmp_path):
    _login(client, 2, "user2", "USER")
    root = tmp_path / "rooms/r-1"
    path = root / "info.json"
    info = json.loads(path.read_bytes())
    info["members"][1]["character_card"] = dict(id="p", name="灯匠", level=2, notes="私人笔记", inventory=["药水"])
    path.write_text(json.dumps(info))
    return root


def test_projection_is_opt_in_and_roundtrips(session, tmp_path):
    assert session.get(PATH, headers=HEAD).status_code == 401
    prepare(session, tmp_path)
    direct = session.get(PATH).json["data"]
    assert "_return" not in direct
    assert session.get(PATH, headers={**HEAD, "X-Veil-Viewer":"1"}).status_code == 409
    first = session.get(PATH, headers=HEAD)
    body = first.json["data"]
    meta = body.pop("_return")
    assert "sealed" not in str(meta) and "私人笔记" not in str(meta)
    assert meta["parts"][1] == [[1, {"name":"灯匠", "level":2}]]
    next_read = session.get(PATH, headers={**HEAD, "X-Veil-Return":meta["tag"]})
    small = next_read.json["data"]
    grant = small.pop("_return")
    assert "parts" not in grant and grant["key"] == meta["key"]
    assert next_read.cache_control.no_store and next_read.cache_control.private
    assert small == body and len(next_read.data) < len(first.data) * .4
    for i, text in meta["parts"][0]:
        small["messages"][i]["content"] = text
    for i, card in meta["parts"][1]:
        small["members"][i]["character_card"].update(card)
    assert small == direct
    assert session.get(PATH).json["data"] == direct
    assert "_return" not in session.get(PATH.split("?")[0], headers=HEAD).json["data"]
    assert "_return" not in session.get(PATH.replace("50", "0"), headers=HEAD).json["data"]


@pytest.mark.parametrize("change", ["edit", "member", "card", "revoke", "switch", "observer", "expire", "room", "token"])
def test_stale_grant_is_never_reused(session, tmp_path, monkeypatch, change):
    from trpg_server.room_ops import return_cache
    root = prepare(session, tmp_path)
    old = session.get(PATH, headers=HEAD).json["data"]["_return"]
    path = root/"info.json"
    info = json.loads(path.read_bytes())
    headers = {**HEAD, "X-Veil-Return":old["tag"]}
    url = PATH
    if change == "edit":
        path = root/"messages.json"
        info = json.loads(path.read_bytes())
        info[-2]["content"] = "同编号的更正"
    elif change == "member":
        info["members"][1]["room_role"] = "admin"
    elif change == "card":
        info["members"][1]["character_card"]["name"] = "改名"
    elif change == "revoke":
        info["members"].pop()
    elif change == "observer":
        info["members"][1]["is_spectator"] = True
    elif change == "switch":
        _login(session)
        headers["X-Veil-Viewer"] = "1"
    elif change == "expire":
        now = int(old["tag"].split(".")[0])
        monkeypatch.setattr(return_cache, "time", type("Clock", (), {"time":lambda: now+604800}))
    elif change == "room":
        import shutil
        shutil.copytree(root, root.parent/"r-2")
        path = root.parent/"r-2/info.json"
        info["id"] = "r-2"
        url = PATH.replace("r-1", "r-2")
    else:
        headers["X-Veil-Return"] = "bad"
    path.write_text(json.dumps(info))
    res = session.get(url, headers=headers)
    if change == "revoke":
        assert res.status_code == 403 and old["key"] not in res.text
        return
    assert res.status_code == 200
    packet = res.json["data"].get("_return")
    if change == "observer":
        assert not packet
    else:
        assert packet["parts"]
        if change != "token":
            assert packet["key"] != old["key"]


@pytest.mark.parametrize("history,extra,change", [(150,1,None),(150,48,None),(30,7,None),(45,8,None),
    (150,50,None),(150,4,"edit"),(150,4,"revoke"),(150,4,"hidden"),(150,4,"wrong_tail"),(150,4,"remove")])
def test_partial_cache_requires_the_whole_old_window(session,tmp_path,history,extra,change):
    folder=prepare(session,tmp_path)
    path=folder/"messages.json"
    rows=json.loads(path.read_bytes())[:history]
    path.write_text(json.dumps(rows))
    old=session.get(PATH,headers=HEAD).json["data"]["_return"]
    headers={**HEAD,"X-Veil-Return":old["tag"],"X-Veil-Tail":old["tail"]}
    if change=="edit":
        rows[-50]["content"]="内容已更新"
    if change=="revoke":
        info=json.loads((folder/"info.json").read_bytes())
        info["members"][1]["is_spectator"]=True
        (folder/"info.json").write_text(json.dumps(info))
    if change=="hidden":
        rows[-50].update(type="prop",metadata={"revealed_to":[1]})
    if change=="remove":
        rows.pop(-50)
    if change=="wrong_tail":
        headers["X-Veil-Tail"]="invalid"
    rows.extend(dict(id=f"new{i}",type="player",content=f"增加{i}") for i in range(extra))
    path.write_text(json.dumps(rows))
    res=session.get(PATH,headers=headers)
    current=res.json["data"]
    grant=current.pop("_return",{})
    if change or extra>=50:
        assert "prior" not in grant and old["key"] not in res.text
        return
    assert grant["prior"]==old["key"] and len(grant["parts"][0])==extra
    assert grant["tag"][:10]==old["tag"][:10] and grant["tail"]!=old["tail"]
    skip=grant["skip"]
    for i,text in [[i-skip,text] for i,text in old["parts"][0] if i>=skip]+grant["parts"][0]:
        current["messages"][i]["content"]=text
    for i,card in grant["parts"][1]:
        current["members"][i]["character_card"].update(card)
    assert current==session.get(PATH).json["data"]


def test_projection_bounds():
    from trpg_server.room_ops.return_cache import _projection
    data = dict(messages=[dict(type="prop", content="private"),dict(type="player", content="data:image/png;base64,ABC"),
                          dict(type="narrator", content="s"*33000),dict(type="user", content="ok")],
                members=[dict(is_active=True, character_card={"name":"灯", "occupation":"侦探",
                                                             "class":{"notes":"never"}, "level":False})])
    before = copy.deepcopy(data)
    assert _projection(data) == [[[3, "ok"]], [[0, {"name":"灯", "occupation":"侦探"}]]]
    assert data == before
    assert _projection(dict(messages=data["messages"]*14)) is None
