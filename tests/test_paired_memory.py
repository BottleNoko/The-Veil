"""Archive and recall the KP's actual answer together with the corresponding question."""
import json

import pytest

from trpg_server.agents import memory_consolidation as memory


QUESTION = "告诉警察视频的事情，我是因为这个视频过来的"
ANSWER = "比尔翻过纸页。“片子昨天已经报上去了，镜头里有座塔。”"
QUERY = "把之前的故事线告诉警察"


def _turn(question=QUESTION, answer=ANSWER, name="埃莉诺"):
    return [
        {"role": "user", "speaker": {"user_id": 1, "character_name": name}, "content": question},
        {"role": "assistant", "content": answer},
    ]


def _legacy(directory):
    record = {"kind": "dialogue", "source": {"type": "dialogue", "ref": "history:0"}}
    rows = [
        {**record, "text": "玩家·埃莉诺：" + QUESTION},
        # Another reply in the ledger must not be paired by position.
        {**record, "text": "KP 回复 克莱尔：旁边的窗子开着。"},
    ]
    memory.ledger_path(directory).write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )


def _messages(mid="a", name="埃莉诺", answer=ANSWER, question=QUESTION):
    excerpt = " ".join(question.split())
    return [
        {"id": mid, "type": "player", "content": question, "sender_name": name,
         "metadata": {"chat_target": "kp", "speaker_character": name}},
        {"type": "kp", "content": answer,
         "metadata": {"reply_quotes": [{"id": mid, "character": name, "sender": name,
                                        "excerpt": excerpt[:120] + ("…" if len(excerpt) > 120 else "")}]}},
    ]


def test_one_hit_is_one_complete_exchange_in_both_directions(tmp_path):
    turn = _turn()
    assert memory.archive_history_for_memory(tmp_path, turn) == 2
    assert memory.archive_history_for_memory(tmp_path, turn) == 0
    memory.invalidate_memory_cache(tmp_path)
    for query in (QUERY, "镜头里有座塔", QUERY + " 镜头里有座塔"):
        text = memory.build_memory_context(tmp_path, query, max_items=1)
        assert text.index("玩家·埃莉诺：" + QUESTION) < text.index("KP 回复 埃莉诺：" + ANSWER)
        assert text.count(QUESTION) == text.count(ANSWER) == 1
        tool = memory.memory_recall(tmp_path, query, limit=1)
        assert len(tool) == 1 and QUESTION in tool[0]["text"] and ANSWER in tool[0]["text"]
    assert len(memory.load_memory_records(tmp_path)) == 2
    assert ANSWER not in memory.load_memory_records(tmp_path)[0]["text"]
    assert ANSWER in memory.memory_recall(tmp_path, limit=1)[0]["text"]


def test_repeated_question_and_repeated_answer_preserve_each_exchange(tmp_path):
    replacement = "失踪登记簿改放在书架里。"
    other = "问警员刚才看到的包裹"
    history = _turn() + _turn(answer=replacement) + _turn(other, replacement, "克莱尔")
    assert memory.archive_history_for_memory(tmp_path, history) == 6
    pairs = memory.memory_recall(tmp_path, "失踪登记簿", limit=5)
    assert len(pairs) == 2
    assert all(replacement in pair["text"] and ANSWER not in pair["text"] for pair in pairs)
    assert any(other in pair["text"] for pair in pairs)
    assert any(QUESTION in pair["text"] for pair in pairs)


def test_old_public_quote_resolves_around_interleaved_speakers_without_rewriting(tmp_path):
    _legacy(tmp_path)
    before = memory.ledger_path(tmp_path).read_bytes()
    src, reply = _messages()
    messages = [src, *_messages("b", "克莱尔", "克莱尔的另一段答复"), reply]
    (tmp_path / "messages.json").write_text(json.dumps(messages), encoding="utf-8")
    for context in (memory.build_memory_context(tmp_path, QUERY, max_items=1),
                    memory.memory_recall(tmp_path, QUERY, limit=1)[0]["text"]):
        assert QUESTION in context and ANSWER in context
        assert "克莱尔" not in context
    assert memory.ledger_path(tmp_path).read_bytes() == before


def test_old_batch_quote_requires_same_actor_and_matching_all_sources(tmp_path):
    _legacy(tmp_path)
    first, response = _messages(question="告诉警察视频的事情，")
    second, extra = _messages(mid="b", question="我是因为这个视频过来的")
    first["sender_id"] = second["sender_id"] = 1
    response["metadata"]["reply_quotes"].extend(extra["metadata"]["reply_quotes"])
    messages = [first, second, response]
    # Combined player source is stored with a newline, flattened to a space by the ledger.
    path = memory.ledger_path(tmp_path)
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    records[0]["text"] = "玩家·埃莉诺：" + first["content"] + " " + second["content"]
    path.write_text(json.dumps(records[0], ensure_ascii=False) + "\n", encoding="utf-8")
    assert ANSWER in memory.build_memory_context(tmp_path, QUERY, messages=messages)
    second["sender_id"] = 2
    assert ANSWER not in memory.build_memory_context(tmp_path, QUERY, messages=messages)


@pytest.mark.parametrize("case", ["deleted", "edited", "no_quote", "wrong_id", "wrong_name", "private",
                                  "prop", "other_target", "second_reply", "duplicate_text", "corrupt", "hidden"])
def test_no_guessing_or_leaking_on_unverified_old_links(tmp_path, case):
    _legacy(tmp_path)
    messages = _messages()
    src, reply = messages
    quote = reply["metadata"]["reply_quotes"][0]
    if case == "deleted":
        messages.pop(0)
    if case == "edited":
        quote["excerpt"] = "被修改过的发言"
    if case == "no_quote":
        reply["metadata"].clear()
    if case == "wrong_id":
        quote["id"] = "missing"
    if case == "wrong_name":
        quote["character"] = "克莱尔"
    if case == "private":
        reply["metadata"]["private"] = True
    if case == "prop":
        src["metadata"]["prop_id"] = "secret"
    if case == "other_target":
        src["metadata"]["chat_target"] = "players"
    if case == "second_reply":
        messages.append({**reply, "content": "另一段回复"})
    if case == "duplicate_text":
        messages.extend(_messages("b", answer="另一段回复"))
    if case == "corrupt":
        messages = None
        (tmp_path / "messages.json").write_text("{", encoding="utf-8")
    if case == "hidden":
        reply["metadata"]["revealed_to"] = [31]
    text = memory.build_memory_context(tmp_path, QUERY, messages=messages)
    assert QUESTION in text
    assert ANSWER not in text and "另一段回复" not in text and "克莱尔" not in text


def test_mismatched_recipient_or_private_history_never_attached(tmp_path):
    turn = _turn()
    turn[1]["reply_to"] = "克莱尔"
    private = _turn("秘密调查", "私下回信")
    private[0]["metadata"] = {"private": True}
    memory.archive_history_for_memory(tmp_path, turn + private)
    text = memory.build_memory_context(tmp_path, QUERY, max_items=1)
    assert QUESTION in text and ANSWER not in text
    assert len(memory.load_memory_records(tmp_path)) == 2


def test_multiple_consecutive_user_messages_are_not_implicitly_paired(tmp_path):
    interrupted = [_turn("我往仓库走", name="克莱尔")[0], *_turn()]
    memory.archive_history_for_memory(tmp_path, interrupted)
    assert ANSWER not in memory.build_memory_context(tmp_path, QUERY)


def test_small_budget_keeps_both_speakers_and_focuses_long_answer(tmp_path):
    answer = "白浪从礁石上冲下来。" * 80 + "比尔亲口确认那座白塔。" + "身旁的雨没停。" * 60
    memory.archive_history_for_memory(tmp_path, _turn(answer=answer))
    text = memory.build_memory_context(tmp_path, "亲口确认那座白塔", budget_chars=260)
    assert len(text) <= 260 and QUESTION in text and "亲口确认那座白塔" in text
    assert "KP 回复 埃莉诺" in text and "…" in text
    for budget in (1, 70, 117, 170, 250, 700, 1500):
        text = memory.build_memory_context(tmp_path, QUERY, budget_chars=budget)
        assert len(text) <= budget
        assert ("玩家·埃莉诺" in text) == ("KP 回复 埃莉诺" in text)
