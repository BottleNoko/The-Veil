"""Use the real voice director, room authentication and cache, with a fake HTTP service."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from test_voice_local import _app, _login, _write_room, _write_site_config
from trpg_server.routes import voice as routes
from trpg_server.voice import bailian, engine, local_service
from trpg_server.voice.config import save_room_voice
from trpg_server.voice.director import prepare_voice
from trpg_server.voice.profiles import NPC_PROFILE_IDS


@pytest.fixture
def flash(tmp_path, monkeypatch):
    app = _app(tmp_path)
    room = _write_room(tmp_path)
    _write_room(tmp_path, "r-2")
    _write_room(tmp_path, "r-3", user_id=2)
    _write_site_config(tmp_path, voice_enabled=True, voice_engine="cloud",
                       voice_engine_allowed="system,cloud", voice_local_enabled=False)
    cfg = dict(model=bailian.FLASH, voice=bailian.FLASH_VOICE, key="dummy", workspace="ws")
    monkeypatch.setattr(bailian, "credentials", lambda: cfg)
    monkeypatch.setattr(routes, "_SYNTH_WINDOW", {})
    monkeypatch.delenv("VEIL_VOICE_MP3", raising=False)
    post = MagicMock()
    post.return_value.status_code = 200
    post.return_value.__enter__.return_value.iter_lines.return_value = [
        b'data:{"output":{"audio":{"data":"AQACAA=="}}}',
        b'data:{"output":{"finish_reason":"stop"}}',
    ]
    monkeypatch.setattr(bailian.requests, "post", post)
    local = MagicMock(return_value={"ok": True, "audio": b"local"})
    monkeypatch.setattr(local_service, "synthesize", local)

    def direct(raw="【NPC:佩斯利】你是谁？", **kwargs):
        with app.app_context():
            return prepare_voice(raw, room_id="r-1", room_dir=room,
                                 config_dir=tmp_path/"config", **kwargs)["voice"]

    def play(segment, addr="192.0.2.1", **overrides):
        client = app.test_client()
        _login(client)
        body = {k: segment.get(k) for k in ("text", "profile_id", "narration_ticket")}
        return client.post("/api/voice/synthesize", json={"room_id": "r-1", **body, **overrides},
                           headers={"X-CSRF-Token": "csrf"}, environ_base={"REMOTE_ADDR": addr})

    return SimpleNamespace(direct=direct, play=play, post=post, cfg=cfg, local=local, room=room)


@pytest.mark.parametrize("profile", NPC_PROFILE_IDS)
def test_all_npc_profiles_use_flash_with_no_local_engine(flash, profile):
    _, sex, age = profile.split("_")
    speaker = {"name": "佩斯利", "gender": sex, "age_group": age}
    segment = flash.direct(scenario={"npcs": [speaker]})["segments"][0]
    assert segment["profile_id"] == profile
    assert engine.synthesize(segment, {"id": profile}, engine="cloud",
                             engine_allowed=["cloud", "local"])["model"] == bailian.FLASH
    result = flash.play(segment, voice="untrusted", instruction="untrusted")
    assert result.status_code == 200 and result.data.startswith(b"RIFF")
    assert result.headers["X-Voice-Id"] == profile
    request = flash.post.call_args.kwargs["json"]
    assert request["model"] == bailian.FLASH
    assert request["input"]["voice"] == bailian.FLASH_ROLES[profile][0] != bailian.FLASH_VOICE
    assert request["input"]["instruction"] != bailian.FLASH_STYLE
    assert "untrusted" not in str(request)
    assert flash.cfg["voice"] == bailian.FLASH_VOICE
    flash.local.assert_not_called()


def test_no_paid_requests_with_changed_ticket_fields(flash):
    segment = flash.direct()["segments"][0]
    other = next(p for p in NPC_PROFILE_IDS if p != segment["profile_id"])
    for changes in (dict(profile_id=other), dict(profile_id="narrator"), dict(profile_id="other"),
                    dict(text="新台词"), dict(room_id="r-2"), dict(room_id="r-3"),
                    dict(narration_ticket=None), dict(profile_id="narrator", addr="127.0.0.1")):
        assert flash.play(segment, **changes).status_code == 403
    assert flash.play(segment, cache_only=True).status_code == 404
    flash.post.assert_not_called()


def test_simultaneous_listeners_share_cost_but_not_voices(flash):
    save_room_voice(flash.room, {"npc_profiles": {"佩斯利": "npc_female_youth", "马丁": "npc_male_youth"}})
    lines = flash.direct("【NPC:佩斯利】晚上好。\n【NPC:马丁】晚上好。\n【旁白】晚上好。")["segments"]
    assert [x["profile_id"] for x in lines] == ["npc_female_youth", "npc_male_youth", "narrator"]
    assert len({x["narration_ticket"] for x in lines}) == 3
    assert flash.play(lines[0], narration_ticket=lines[2]["narration_ticket"]).status_code == 403
    for line in lines:
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda speed: flash.play(line, speed=speed), (.5, 1, 2)))
        assert sorted(res.headers["X-Voice-Cache"] for res in results) == ["hit", "hit", "miss"]
        assert flash.play(line, cache_only=True).headers["X-Voice-Cache"] == "hit"
    assert flash.post.call_count == 3
    assert len({call.kwargs["json"]["input"]["voice"] for call in flash.post.call_args_list}) == 3


def test_aliases_and_muting(flash):
    person = {"name": "佩斯利·刘易斯", "aliases": ["佩斯利"]}
    options = {"scenario": {"npcs": [person]}}
    lines = flash.direct("【NPC:佩斯利】今天。\n【NPC:佩斯利·刘易斯】明天。", **options)["segments"]
    assert len(lines) == 2 and lines[0]["profile_id"] == lines[1]["profile_id"]
    save_room_voice(flash.room, {"muted": ["佩斯利·刘易斯"]})
    assert not flash.direct(**options)["segments"]
    flash.post.assert_not_called()


def test_temporary_roles_use_only_confirmed_dialogue_hints(flash):
    people = [{"name": "马丁", "sex": "男", "place": "private_marker"},
              {"name": "佩斯利", "sex": "女"}, {"name": "路人", "sex": "男", "gone": True}]
    line = "马丁低声说：“找朋友。”随后他收起笔记本。"
    role = next(s for s in flash.direct(line, dialogue_people=people)["segments"] if s["kind"] == "npc")
    assert role["profile_id"] in ("npc_male_youth", "npc_male_middle")
    assert flash.play(role).status_code == 200
    assert "private_marker" not in str(flash.post.call_args)
    assert "private_marker" not in str(role)
    assert flash.direct("路人低声说：“你好。”", dialogue_people=people)["segments"][0]["kind"] == "narrator"
    explicit = flash.direct(dialogue_people=people, scenario={"npcs": [{"name": "佩斯利", "gender": "男", "age": 65}]})
    assert explicit["segments"][0]["profile_id"] == "npc_male_elder"


def test_cloud_failure_can_use_local_and_legacy_npc_is_never_billed(flash, tmp_path):
    _write_site_config(tmp_path, voice_engine_allowed="system,local,cloud", voice_local_enabled=True)
    segment = flash.direct()["segments"][0]
    assert flash.play(segment, narration_ticket=None).data == b"local"
    flash.post.assert_not_called()
    flash.post.side_effect = TimeoutError
    assert flash.play(segment).data == b"local"
    assert flash.play(segment, cache_only=True).status_code == 404
    flash.post.assert_called_once()
    flash.cfg["model"] = bailian.MODEL
    assert "narration_ticket" not in flash.direct()["segments"][0]
    assert flash.play(segment).data == b"local"
    flash.post.assert_called_once()
