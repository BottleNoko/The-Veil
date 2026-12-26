"""Narration checks against a card-backed attendance for ordinary turns."""
import pytest

from trpg_server.agents.kp_presence_check import conflict


def check(text, **changes):
    args = dict(present=["沈知还", "韩川"], away=["福摩斯", "Edward Carter"],
                unavailable=["马丁"], speaker="沈知还", complete=True)
    return conflict(text, **{**args, **changes})


@pytest.mark.parametrize("prose", [
    "【旁白】在场的调查员共三人。", "此处仅有一名调查员。", "在场调查员人数为 3 人。",
    "你们三人一起搜查柜台。", "你们仨都听见了脚步声。", "你们3名调查员围在桌边。",
    "全部三名调查员都聚在柜台旁。", "门外传来动静，你们仨同时看到了烟雾。",
    "灯闪了一下，福摩斯正站在你身边。", "你身旁的福摩斯递来一张纸条。",
    "Edward Carter坐在沈知还对面。", "【旁白】福摩斯也看见了这张照片。",
    "站在你身旁的福摩斯皱起眉头。", "福摩斯就站在你的身边。",
    "你和福摩斯一起检查抽屉。", "福摩斯和你同时听到一声脆响。",
    "马丁低声答道：“没有。”", "【NPC:店员】马丁来了吗？\n【NPC：马丁】我在。",
    "【NPC:店员】请进。 【旁白】马丁递给你一封信。",
])
def test_asserted_presence(prose):
    assert check(prose)


@pytest.mark.parametrize("prose", [
    "现场共有两名调查员。", "你们两人一同检查抽屉。", "沈知还和韩川站在柜台旁。",
    "现场有三名警员。", "这里一共有三个人。", "三个调查员的名字写在纸上。",
    "邮差加入了你们，你们三人一起检查抽屉。", "马丁在这里留下一张纸条。",
    "【NPC:邮差】你们三人都看见了吗？马丁低声答道，他确实见过她。",
    "【旁白】墙上写着「马丁低声答道」。", "“你听见了吗？福摩斯站在你身边。”",
    "你打听福摩斯的去向。", "如果马丁还在这里，福摩斯也会回来。", "福摩斯还在这里吗？",
    "电话响了。\n【NPC:马丁】有事？", "电话里，福摩斯低声说道：“我在外面。”",
    "门外传来马丁的声音。【NPC:马丁】这里有人吗？",
    "另一边，福摩斯也听到了枪声。", "与此同时，福摩斯正站在邮局门前。",
    "马丁从后门回来了。\n【NPC:马丁】我找到他了。", "马丁跑远了。",
    "马丁推门而入。【NPC:马丁】我找到他了。", "你身边的福摩斯已经离开。",
    "你面前的福摩斯的手套落在地上。", "马丁说过这句话。", "你看到福摩斯站在马路对面。",
    "韩川举起相机，福摩斯在照片上向你点头。",
])
def test_context_and_mentions_are_not_presence(prose):
    assert not check(prose)


def test_incomplete_position_only_disables_totals():
    assert not check("你们三个人站在桌旁。", complete=False)
    assert check("马丁站在你身旁。", complete=False)
    assert not check("你们两个人一起搜查。", present=["沈知还", "韩川", "吴山"])


def test_ambiguous_or_special_character_names():
    assert not check("福摩斯站在你身边。", present=["沈知还", "福摩斯"])
    assert check("A.B+站在你身旁。", away=["A.B+"])
    assert not check("A0B站在你身旁。", away=["A.B+"])
