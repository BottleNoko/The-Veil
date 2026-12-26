"""Boundaries between player declarations, the KP's narration and public facts."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import re

from trpg_server.room_ops.ai_players import human_controlled
from trpg_server.room_ops.joint_turns import claim_group

_ACTION = re.compile(
    r"^[\s，,:：、]*(?:你|请|直接|主动|快点?|现在|帮我|给我|试着|先|再|也|去|上前|走过去|伸手|决定|选择|突然|便|立刻|朝前|继续|于是|用力)*"
    r"(?:触摸|触碰|碰一?碰?|摸|拿走|拿起|打开|喝下|服下|吞下|吃下|戴上|摘下|脱下|交出|递给|交给|签字|"
    r"抓捕|逮捕|拘捕|拘留|抓住|抓人|抓起来|按住|扣押|设伏|埋伏|绑住|捆住|制服|释放|放开|放走|"
    r"开枪|射击|扣动|攻击|刺向|冲进|跳下|献祭|牺牲|自杀|点燃|接受|同意|答应|拒绝|决定|亲吻|放弃|推开|进入|走进|离开|前往|去往|去(?!向|哪|过|了哪))"
)
_ROLLBACK = re.compile(r"^(?:请|让|把|将|直接|我们|KP|@KP|\s)*(?:时间(?:倒流|倒退|返回到|回到)|回档到|读档到|重置时间|倒回到)")
_PROMPT = ("以下是真人调查员，只执行本人声明的自主行动。其他玩家的提议需本人确认。"
           "不得替真人编写台词、把真人标记成 NPC 或擅自安排冒险。")
_STALLED = ("【进度核对】最近五轮未记录地点、目标或线索变化。对照最近实际事件和当前地点，"
            "先回应未解决的行动，指出一处确实可观察的新变化或明确的阻碍，避免反复渲染同一景象。"
            "不得强行转场、代选、凭空补线索或泄露剧本答案。")


def _names(info):
    for member in info.get("members") or []:
        if member.get("is_active") is False or member.get("status") == "removed":
            continue
        card = member.get("character_card") or member.get("character") or {}
        name = str(card.get("name") or "").strip()
        if name and human_controlled(member) and not member.get("is_ai_player"):
            yield str(member.get("user_id")), name


def _aliases(people):
    # A short English first name is meaningful only when unique in this room.
    counts = Counter(n.split()[0].casefold() for n in people.values())
    aliases = []
    for uid, name in people.items():
        aliases.append((uid, name))
        first = name.split()[0]
        if first != name and re.fullmatch("[A-Za-z]+", first) and counts[first.casefold()] == 1:
            aliases.append((uid, first))
    return sorted(aliases, key=lambda pair: -len(pair[1]))


def verified_turn(context, text, ids):
    """Ignore client-composed joint text. Only signed-in senders' stored actions count."""
    people = dict(_names(context.room_info()))
    if ids:
        actions = claim_group(context.room_id, context.user_id, ids)
        if not actions or any(people.get(str(a["uid"])) != a["character"] for a in actions):
            return text, "同行声明已过期或角色已变更，请各自重新确认行动。"
        context.tool_state["verified_actions"] = actions
    else:
        actions = [{"uid": str(context.user_id), "content": text}]
    aliases = _aliases(people)
    for action in actions:
        for line in action["content"].splitlines():
            line = line.strip()
            if line.startswith("【联合行动】"):
                return text, "请由每位调查员分别提交行动，系统会合并同行的声明。"
            if _ROLLBACK.match(line) and not line.endswith(("吗", "吗？", "?", "？")):
                return text, "时间线保持不变。要回顾之前的经历可以直接询问，要回档请房主使用存档功能。"
            if re.search(r"[?？]|吗$|呢$", line):
                continue
            for uid, name in aliases:
                match = re.match(r"^(?:@KP|@|请|让|叫|我让|我叫|我建议|建议|麻烦|\s)*" + re.escape(name), line, re.I)
                if not match:
                    continue
                if uid != str(action["uid"]) and _ACTION.match(line[match.end():]):
                    return text, f"这一步需要{name}本人确认。请由该调查员声明行动。"
                break
    if not ids:
        return text, None
    if len({a["uid"] for a in actions}) == 1:
        return "\n".join(a["content"] for a in actions), None
    return "\n".join(["【联合行动】同一地点只介绍一次，逐人处理各自声明的行动、检定和道具。",
        *(json.dumps({"玩家": a["sender"], "调查员": a["character"], "行动": a["content"]},
                     ensure_ascii=False) for a in actions)]), None


class PlayerAgency:
    def __init__(self, context):
        self.people = dict(_names(context.room_info()))
        self.aliases = _aliases(self.people)
        group = context.tool_state.get("verified_actions") or []
        self.actors = {str(a["uid"]) for a in group} or {str(context.user_id)}

    def prompt(self):
        if not self.people:
            return ""
        prompt = _PROMPT + json.dumps(list(self.people.values()), ensure_ascii=False)
        if len(self.people) > 1:
            prompt += ("多人场景中，NPC 说话写清谁对谁说，如「店主转向某人，说……」，不要只用含混的你、他。"
                       "联合行动先写共同场景，再按调查员姓名分段交代各人的结果，不重复抄写玩家原话。")
        return prompt

    def conflict(self, text):
        for uid, name in self.aliases:
            key = re.escape(name)
            # Check before voice markup is stripped, including mixed lines and live previews.
            if re.search(r"【\s*NPC\s*[：:]\s*" + key + r"\s*】", text, re.I):
                return f"请由{name}本人决定如何回应。"
            for m in re.finditer(r"(?:^|[。！？\n】])\s*" + key + r"\s*([^。！？\n]*)[。！？]?", text, re.I):
                if m.group().endswith(("？", "?")):
                    continue
                if re.match(r"(?:轻声|低声|开口|突然)?(?:说道?|回答|答道|问道|喊道)?\s*[：:]?\s*[“「\"『]", m[1]):
                    return f"请由{name}本人决定如何回应。"
                if uid not in self.actors and _ACTION.match(m[1]):
                    return f"这一步需要{name}本人确认。"
        return None


def progress_key(state):
    """Only durable graph progress counts. Wall time and turn counters always change."""
    if not state or not state.get("location"):
        return None
    fields = ("location", "party_locations", "revealed_clues", "pc_known_clues", "visited_objects",
              "beats_done", "trigger_fires", "flags", "node_status")
    if state.get("free_actions"):
        fields += ("free_actions",)
    snapshot = json.dumps([state.get(k) for k in fields], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(snapshot.encode()).hexdigest()[:24]


def progress_prompt(history, state):
    current = progress_key(state)
    if not current:
        return ""
    recent = [m.get("graph_progress") for m in history if isinstance(m, dict) and m.get("role") == "assistant"][-5:]
    return _STALLED if recent == [current] * 5 else ""


_COMPARISON = re.compile(r"一模一样|同出一源|如出一辙|别无二致|完全相同|见过的|你们?记得|你们?认出|你们?想起|你们?之前在")
_SENTENCE = re.compile(r"[^。！？\n]+[。！？]*")


def guard_recollection(text, bundle, state):
    """A cross-location comparison must not imply a visit the party never made."""
    if not bundle or not _COMPARISON.search(text):
        return text
    visited = set(state.get("visit_log") or []) | {state.get("location")}
    visited.update(k for k,v in (state.get("node_status") or {}).items() if v in {"active","visited","completed"})
    unseen, known = set(), set()
    for node in bundle.location_nodes:
        target = known if node.id in visited else unseen
        venue = re.split(r"[：:（(｜|—]", node.title, 1)[0].strip()
        for name in (node.title, venue, *node.aliases):
            if len(name) >= 3:
                target.add(name)
    unseen -= known

    def replace(m):
        sentence = m[0]
        if not _COMPARISON.search(sentence) or "【NPC" in sentence:
            return sentence
        if any(name in sentence for name in unseen):
            return "这处细节的来历还有待核实。"
        return sentence
    return _SENTENCE.sub(replace, text)


def asks_for_progress(text):
    # An identical "what happens next?" must advance from the latest turn, never replay an old answer.
    return bool(re.search(r"接下来|然后呢|然后发生|继续|推进剧情|过剧情|推进结局|进行结局|快进|等到|现在是几|现在在哪|剧情到|剧情在", text))
