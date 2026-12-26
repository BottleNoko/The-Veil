"""Review an already settled investigation. No actions are run during this review."""
from __future__ import annotations

import re

from trpg_server.agents.hint_guard import strip_reroll_requests
from trpg_server.world_override import override_issue

_INVESTIGATE = {"侦查", "侦察", "聆听", "图书馆使用", "心理学", "灵感", "医学", "追踪"}
SOCIAL_SKILLS = frozenset({"说服", "话术", "恐吓", "取悦", "魅惑"})
_VOICE = re.compile(r"【(?:旁白|NPC[：:][^】\n]{1,60})】")
_EMPTY = re.compile(
    r"(?:你们?|本次|这次|此次|的|已经|已|顺利|了|成功|通过|失败|检定|判定|大成功|困难|极难|普通|"
    r"(?:仔细|认真)?(?:检查|搜查|观察|查看)了?(?:一番|一遍|一下)|"
    r"(?:但(?:是)?|却|仍然|还是)?(?:没(?:有)?(?:发现|找到|看到|看出)?(?:任何)?(?:新的?|有用的)?"
    r"(?:发现|收获|线索|结果|异常|东西)|一无所获|什么[也都]没(?:有)?(?:发现|找到|看到))|"
    r"(?:似乎|好像)?(?:发现|看到)了什么|要做什么|接下来呢|请继续)+"
)
# Only discard complete stock clauses. A single extra detail may be the clue.
_ATMOSPHERE = re.compile(
    r"(?:四周|周围|周遭|这里|一切)(?:依然|依旧|仍然|还是)?(?:一片)?(?:安静|寂静|死寂|沉寂|静悄悄的?|如常)|"
    r"(?:海风|冷风|寒风|风声)(?:依然|仍在)?(?:呼啸(?:而过)?|吹过|拂面)|"
    r"(?:海浪|浪花|浪涛)(?:依旧|不断|一下一下地)?拍打着?(?:礁石|海岸|沙滩)|"
    r"雨(?:一直|还在|仍在)下(?:着)?|空气(?:仿佛|似乎)?(?:凝固了?|有些凝重)"
)
_PUSHBACK = re.compile(r"(?:(?:他|她|对方|店主|店员|警察|警官|证人|老板)(?:反问|追问|问|说)(?:道)?)|"
                       r"(?:你们?(?:到底)?(?:想|要)问(?:的)?(?:到底是|是)?什么|你(?:们)?到底想知道什么|"
                       r"(?:这|那|这些|这点|一句.{1,15})还不够|再说一遍|你得先说清楚)")


def instruction(state):
    rows = state.get("rolled_checks") or []
    if len(rows) != 1 or state.get("private_used"):
        return ""
    row = rows[0]
    skill = str(row.get("label") or "")
    if skill not in _INVESTIGATE | SOCIAL_SKILLS:
        return ""
    success = (row.get("outcome") or {}).get("success")
    if success is True:
        result = ("证人回答能确认的一部分，或给出可验证的让步。区分亲见与转述，不得只反问。"
                  if skill in SOCIAL_SKILLS else
                  "先给出一条与所查对象有关、可以核对的具体观察。确实无物时说明检查范围、排除项或可见边界。")
        return (f"本次{skill}已成功，沿用原骰。{result}只用本回合可公开的依据，不编造线索，"
                "不以气氛代替结果，不替玩家推断或指路，不授予超出检定范围的权限。")
    if success is False:
        return ("检定失败只阻止本次有风险的部分。照常说明不需检定的公开信息，交代实际受阻的范围或代价。"
                "不要重投、锁死已知线索或自行揭示秘密。")
    return ""


def review(state, text, fact=None):
    if state.get("private_used") or not text or text.lstrip().startswith(("{", "[", "```")):
        return ""
    if fact:
        return override_issue(fact, text)
    rows = state.get("rolled_checks") or []
    if len(rows) != 1 or (rows[0].get("outcome") or {}).get("success") is not True:
        return ""
    skill = str(rows[0].get("label") or "")
    if skill not in _INVESTIGATE | SOCIAL_SKILLS or len(text) > 320:
        return ""
    prose = strip_reroll_requests(_VOICE.sub("", text), rows)
    if prose == "本次检定已结算，沿用骰桌结果。":
        return instruction(state)
    prose = re.sub("侦[查察]", "", prose) if skill in {"侦查", "侦察"} else prose.replace(skill, "")
    for clause in re.split(r'[，。！？、；：,.:;!?\s“”「」"*]+', prose):
        if not clause or _EMPTY.fullmatch(clause):
            continue
        if skill in SOCIAL_SKILLS and _PUSHBACK.fullmatch(clause):
            continue
        # For a listening check, hearing only the surf may itself be a finding.
        if skill in {"侦查", "侦察"} | SOCIAL_SKILLS and _ATMOSPHERE.fullmatch(clause):
            continue
        return ""
    return instruction(state)
