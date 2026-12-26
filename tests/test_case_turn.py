"""通过 Flask 聊天入口检查回合、剧情时间和有出处的案情说法。"""
from test_dialogue_turn import dialogue
from test_hint_guard import _reset_response_caches
from test_kp_reply_quotes import ask, room, say
from trpg_server.agents.narrative import ledger, state_store


def _clock(dialogue):
    return state_store.load_narrative_state(dialogue.directory)["clock"]


def _records(dialogue):
    return [r for r in ledger.load_facts(dialogue.directory) if r["id"].startswith("observed_")]


def _guidance(dialogue):
    return "\n".join(m["content"] for m in dialogue.calls[-1] if m["role"] == "system")


def test_clarification_and_recap_do_not_spend_a_turn(dialogue):
    dialogue.turn("低声跟她说，等一下。")
    assert _clock(dialogue)["turn"] == 3
    dialogue.turn("我看看柜台。", "此时已是午后。柜台上放着一本账簿。")
    assert "第4轮" in _guidance(dialogue)
    before = _clock(dialogue)
    assert before["turn"] == 4
    dialogue.turn("请回顾一下之前的调查。", "次日清晨，已有七人失踪。")
    assert _clock(dialogue) == before
    assert _records(dialogue) == []
    dialogue.turn("我翻开账簿。", "第一页写满了人名。")
    assert "第5轮" in _guidance(dialogue)
    assert _clock(dialogue)["turn"] == 5


def test_story_clock_ignores_testimony_and_earlier_times_until_next_day(dialogue):
    dialogue.turn("我抬头看时间。", "柜台内侧的挂钟指向午后，钟摆的声音很轻。")
    assert _clock(dialogue)["in_game_time"] == "午后"
    dialogue.turn("我听店员讲述。", "店员说：“昨天我在这里值班。次日清晨，半小时后我就离开了。”")
    assert "当前剧情第1天 午后" in _guidance(dialogue)
    assert _clock(dialogue).get("story_minutes", 0) == 0
    assert _clock(dialogue).get("story_day", 1) == 1
    dialogue.turn("我稍等片刻。", "现在是上午。街道上空无一人。")
    assert _clock(dialogue)["in_game_time"] == "午后"
    dialogue.turn("我睡到第二天。", "夜里一直下雨。次日清晨，窗外终于放晴。")
    assert _clock(dialogue)["story_day"] == 2
    assert _clock(dialogue)["in_game_time"] == "清晨"


def test_identified_witness_age_is_not_the_estimate_from_a_photo(dialogue):
    dialogue.turn("我走近看一眼。", "那女人正举着锤子敲钉子。")
    dialogue.turn("问一下女人的名字", "她抿了一下嘴唇，才开口：“佩斯利。佩斯利·刘易斯。”"
                  "照片上的男人三十来岁。她说：“我父亲叫刘易斯。”")
    answer = dialogue.turn("我等她继续说。", "她摇头，低声说：“我父亲六十三岁，一辈子没出过这个县。”")
    assert "还需核实" not in answer
    claims = {(r["subject"], r["predicate"], r["object"]) for r in _records(dialogue)}
    assert claims == {("照片上的男人", "外貌估计", "三十来岁"), ("佩斯利", "父亲", "刘易斯"),
                      ("佩斯利的父亲", "年龄", "63")}
    dialogue.turn("我点点头。", "街角传来脚步声。")
    assert "佩斯利的父亲·年龄 63" in _guidance(dialogue)


def test_elapsed_minutes_survive_keyframe_replay(dialogue):
    state_store.write_keyframe(dialogue.directory)
    dialogue.turn("我在门口等。", "半小时后，脚步声响起。")
    dialogue.turn("我继续等候。", "十五分钟后，天色暗了下来。")
    assert "累计30分钟" in _guidance(dialogue)
    clock = _clock(dialogue)
    assert clock["turn"] == 5
    assert clock["story_minutes"] == 45
    assert clock["in_game_time"] == "傍晚"
    assert state_store.replay_narrative(dialogue.directory)["clock"] == clock


def test_reconnect_and_duplicate_request_do_not_recount(dialogue):
    text = "我仔细核对名单。"
    source = say(dialogue.a, text)
    request_id = "ai-case-retry-1"
    dialogue.reply = "半小时后，你确认一共有四人失踪。"
    answer = ask(dialogue.a, text, [source["id"]], request_id)
    resumed = dialogue.a.post("/api/chat", json={
        "room_id": "r-1", "ai_request_id": request_id, "resume_only": True,
    })
    assert resumed.status_code == 200
    assert resumed.json["content"] == answer == dialogue.reply
    assert ask(dialogue.a, text, [source["id"]], request_id) == answer
    assert len(dialogue.calls) == 1
    assert _clock(dialogue)["turn"] == 4
    assert _clock(dialogue)["story_minutes"] == 30
    assert len(_records(dialogue)) == 1


def test_case_counts_are_not_victim_or_poster_counts(dialogue):
    dialogue.turn("我翻看登记簿。", "上月发生三起失踪案，共四人失踪。")
    answer = dialogue.turn("我数数墙上的告示。", "墙上贴着五张寻人启事。")
    assert "还需核实" not in answer
    assert {(r["predicate"], r["object"]) for r in _records(dialogue)} == {
        ("失踪案件", "3"), ("失踪人数", "4"), ("寻人启事份数", "5"),
    }
    dialogue.turn("我合上本子。", "纸页轻轻作响。", client=dialogue.b)
    for claim in ("案件·失踪案件 3", "案件·失踪人数 4", "案件·寻人启事份数 5"):
        assert claim in _guidance(dialogue)


def test_conflicting_counts_keep_both_sources_and_warn_the_players(dialogue):
    dialogue.turn("我看看名单。", "名单显示有四人失踪。")
    answer = dialogue.turn("对店员说，您知道多少人失踪了吗？", "店员摇头说：“镇上失踪了五个人。”")
    assert "失踪人数此前记为4，这次提到5" in answer and "还需核实" in answer
    records = _records(dialogue)
    assert [(r["object"], r["turn"]) for r in records] == [("4", 4), ("5", 5)]
    assert all(r["status"] == "provisional" and r["visibility"] == "kp_only" for r in records)
    dialogue.turn("我对照两份说法。", "名单旁有一处涂改。")
    guidance = _guidance(dialogue)
    assert "失踪人数 4（第4轮·现场记录）" in guidance
    assert "失踪人数 5（第5轮·店员）" in guidance


def test_player_guesses_and_unconfirmed_questions_are_not_records(dialogue):
    dialogue.turn("我猜有九人失踪。", "也许有八人失踪。会是七人失踪吗？")
    assert _records(dialogue) == []
    assert "还需核实" not in dialogue.turn("我核对档案。", "档案中有四人失踪。")
    assert [r["object"] for r in _records(dialogue)] == ["4"]


def test_restore_does_not_mix_old_testimony_into_new_branch(dialogue):
    node = dialogue.a.post("/api/rooms/r-1/nodes")
    assert node.status_code == 201
    filename = node.json["data"]["filename"]
    dialogue.turn("我翻看最上面的卷宗。", "四人失踪。")
    assert len(_records(dialogue)) == 1
    response = dialogue.a.post(f"/api/rooms/r-1/nodes/{filename}/restore")
    assert response.status_code == 200
    answer = dialogue.turn("我阅读最下面的案卷。", "五人失踪。")
    assert "案件·失踪人数 4" not in _guidance(dialogue)
    assert "还需核实" not in answer
    dialogue.turn("我记下这个数字。", "纸上落下一滴墨水。")
    assert "案件·失踪人数 5" in _guidance(dialogue)
    assert "案件·失踪人数 4" not in _guidance(dialogue)


def test_shared_clock_does_not_merge_a_split_party(dialogue):
    dialogue.turn("去地下室", "脚下的石阶有些潮湿。", client=dialogue.b)
    dialogue.turn("我在门口等候。", "十分钟后，雨停了。")
    dialogue.turn("我侧耳倾听。", "石壁上有水滴落。", client=dialogue.b)
    assert "累计10分钟" in _guidance(dialogue)
    state = state_store.load_narrative_state(dialogue.directory)
    assert state["party_locations"] == {"1": "room_hall", "2": "room_cellar"}
    assert state["clock"]["turn"] == 6
