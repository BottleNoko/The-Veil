"""Keep travel prose scoped to confirmed investigators. Never change their positions."""
from __future__ import annotations

import re
from dataclasses import dataclass

from trpg_server.agents.scene_travel import _public_title, actor_place, detail_at, party_keys

_COUNTS = {"两": 2, "俩": 2, "仨": 3, **{n: i for i, n in enumerate("零一二三四五六七八九十")}}
_GROUP = re.compile(
    r"(?P<party>你们|我们|一行人|全队|众人|全体调查员|所有调查员|调查员们|大家|几名调查员|同行的调查员们)?"
    r"(?:一行人?)?(?:(?P<count>[二两三四五六七八九十]|\d{1,2})(?:个?人|位调查员|名调查员)|(?P<short>俩|仨))?"
)
_TRAVEL = re.compile(
    r"^(?:终于|已经|已|也|都|便|就|正|又|随即|陆续|随后|一起|结伴|一同|一齐|同行|跟着|并肩|先后|径直|缓缓|小心地|快步|大步|冒雪|悄悄|一路)*"
    r"(?:抵达|到达|来到|赶到|进入|回到|到了|出发|跟上|跟来|跟了上来|随行|动身|同行|走到|走进|走出|走上|走向|走在|走过|赶往|前往|踏进|踏上|迈进|跨进|推门而入|推开门|"
    r"(?:踩着|踩在|沿着|顺着|冒着|穿过|朝着?|往|向)[^。！？\n]{0,38}?(?:走|行进|前行|赶|移动|跑|抵达|到达))"
)
_PRESENT = re.compile(r"^(?:已经|都|正|仍|一起|一同|一齐|并肩|此时|此刻)*(?:身处|站在|就在|聚在|留在|围在|等在|也在|在场|出现在|看见|看到|面前|眼前)")
_TALK = re.compile(r"【\s*NPC[^】]*】[^\n【]*|“[^”\n]*”|「[^」\n]*」|\"[^\"\n]*\"")
_SENTENCE = re.compile(r"[^。！？!?\n；;]+[。！？!?；;]?")
_LEAD = re.compile(r"^(?:【旁白】|【叙述】|[*_\s])+")


@dataclass
class _Party:
    travelers: list[str]
    present: set[str]
    names: dict[str, str]


def _party(runtime, tools):
    if runtime is None or not (tools.get("kp_moved") or tools.get("kp_already_here")
                               or tools.get("kp_route") and runtime.narrative.get("party_split")):
        return None
    if tools.get("travel_block") or tools.get("unassigned_actor"):
        return None
    state, info = runtime.narrative, runtime.room_info
    keys = party_keys(info, state)
    actor = str(tools.get("scene_actor") or "")
    place = actor_place(state, actor)
    if not place or actor not in keys.values():
        return None
    # A member missing a split-party position is not automatically at the focus.
    details = tools.get("party_details")
    present = {key for key in keys.values() if actor_place(state, key) == place
               and detail_at(details, key, place) == detail_at(details, actor, place)}
    if actor not in present:
        return None
    actors = [*(str(key) for key in tools.get("scene_party") or []), actor]
    travelers = [key for key in dict.fromkeys(actors) if key in present]
    names = {}
    for member in info.get("members") or []:
        key = keys.get(str(member.get("user_id")))
        name = str((member.get("character_card") or {}).get("name") or "").strip()
        if key and name:
            names[key] = name
    if any(key not in names for key in travelers):
        return None
    return _Party(travelers, present, names)


def travel_guidance(runtime, tools) -> str:
    detail = tools.get("scene_detail")
    local = (f"本轮局部位置为当前地点内的{detail}。不进入邻近建筑，"
             "不要把局部称呼用作移动或更新人物所在地点的参数。") if detail else ""
    if tools.get("detail_request"):
        spot = tools["detail_request"]
        local += (f"本轮只尝试在建筑内前往{spot}，先核对有无此处、能否进入，不能凭空新增房间。"
                  f"确认进入才写「你走进{spot}。」不带上其他人。")
    if tools.get("leave_detail"):
        local += f"确认回到建筑公共区域才写「你走出{detail}。」不要离开建筑。"
    party = _party(runtime, tools)
    if not party:
        return local
    if not (tools.get("kp_moved") or tools.get("kp_already_here")):
        if tools.get("attendance_supplied"):
            return local
        nearby = "、".join(party.names[k] for k in party.names if k in party.present)
        return (local + f"当前仅以下调查员同处一地：{nearby}。其他人没有跟来，不可代其行动、目击、拿取或检查远处的物件。"
                "追赶时先确认路线，位置未经移动工具确认不能写作抵达。")
    actors = "、".join(party.names[key] for key in party.travelers)
    count = len(party.travelers)
    action = "已在当地，不重演路程" if tools.get("kp_already_here") else "已抵达"
    return (local + f"本轮确认行动的调查员共{count}人（{actors}），{action}。"
            + ("用单数称呼，不能写成多人同行。" if count == 1 else "只写以上调查员同行。")
            + "已在当地的人不能算作同行。未确认的队友不得代为移动或透露所在位置。")


def with_arrival(text, runtime, tools):
    """A public arrival names only actual travelers, even if the KP just describes the room."""
    arrival = tools.get("kp_arrival")
    if not arrival:
        return text
    party = _party(runtime, tools)
    names = [party.names[key] for key in party.travelers] if party and len(party.names) > 1 else []
    if arrival in (text or "") and all(name in text for name in names):
        return text
    return f"【旁白】{'、'.join(names)}已抵达{arrival}。\n" + (text or "")


def _contradiction(sentence, party, named):
    if sentence.endswith(("?", "？")):
        return False
    for i, clause in enumerate(re.split("[，,]", sentence)):
        clause = _LEAD.sub("", clause)
        # Explicitly named players take precedence over generic counts. A player
        # who was already there may be described in situ, not arriving in tow.
        match = named.match(clause)
        if match and not clause.startswith("你们"):
            tail = clause[match.end():].lstrip()
            suffix = _GROUP.match(tail)
            if suffix["count"] or suffix["short"]:
                tail = tail[suffix.end():].lstrip()
            subjects = set(re.split(r"\s*(?:、|和|与|跟|及)\s*", match[0])) - {"你"}
            if _TRAVEL.match(tail) and subjects - {party.names[k] for k in party.travelers}:
                return True
            if _PRESENT.match(tail) and subjects - {party.names.get(k) for k in party.present}:
                return True
        group = _GROUP.match(clause)
        if not group or not group[0] or not (group["count"] or group["short"] or group["party"]):
            continue
        raw = group["count"] or group["short"]
        count = int(raw) if raw and raw.isdigit() else _COUNTS.get(raw, 2)
        if group["party"] in ("全队", "全体调查员", "所有调查员"):
            count = max(count, len(party.names))
        rest = clause[group.end():].lstrip()
        # Bare numbers in "透过窗户，三个人走过…" can refer to bystanders.
        if i and not group["party"]:
            continue
        if _TRAVEL.match(rest) and count > len(party.travelers):
            return True
        if group["party"] and _PRESENT.match(rest) and count > len(party.present):
            return True
    return False


def travel_conflict(text, runtime, tools) -> str:
    """Return a public replacement only for a contradicted player movement."""
    party = _party(runtime, tools)
    if not text or not party:
        return ""
    names = sorted(set(party.names.values()) | {"你"}, key=len, reverse=True)
    name = "(?:" + "|".join(map(re.escape, names)) + ")"
    named = re.compile(name + r"(?:\s*(?:、|和|与|跟|及)\s*" + name + ")*")
    absent = {party.names[k] for k in party.names if k not in party.present}
    for sentence in _SENTENCE.findall(_TALK.sub("□", text)):
        if absent and not re.search("如果|假如|回忆|照片|画像|提起|想起|以为|视频|电话|远处|[？?]", sentence):
            # A physically grouped list also asserts presence when it is not
            # the subject, e.g. "目光在甲、乙和丙之间转了一圈".
            for group in named.finditer(sentence):
                persons = set(re.split(r"\s*(?:、|和|与|跟|及)\s*", group[0]))
                if persons & absent and (re.search(r"(?:看着|望着|目光在|视线在|身后的|身旁的|面前的)$", sentence[:group.start()])
                                         or re.match(r"(?:身后的|跟在你|围在你|身旁的)", sentence[group.end():])):
                    return "队伍目前分开行动。请先确认谁在现场，再继续交谈。"
        if not (tools.get("kp_moved") or tools.get("kp_already_here")):
            if not sentence.endswith(("?", "？")) and any(
                re.search(r"(?:^|[，,]|身后(?:的)?|旁边(?:的)?)\s*" + re.escape(who) +
                          r"\s*(?:也|正|就|已经|仍|一起|跟着)*(?:站在|坐在|跟了上来|也在|就在|出现在|走到你|走来|围在|跟过来)", sentence)
                for who in absent
            ):
                return "你仍在原处。队伍已经分开，其他调查员需要自己确认是否跟上。"
            continue
        if not _contradiction(sentence, party, named):
            continue
        actors = "、".join(party.names[key] for key in party.travelers)
        place = _public_title(str(tools.get("kp_arrival") or "")) or "这里"
        action = "已在" if tools.get("kp_already_here") else "已抵达"
        return f"{actors}{action}{place}。其他调查员的行动以各自的声明为准。"
    return ""
