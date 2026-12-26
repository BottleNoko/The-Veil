"""Resolve explicitly declared local actions with trusted room checks, not prose.

Only the first, attributable action is eligible. No new scene, clue, story flag
or inventory entry is created. The dice tool already waits for the actual
player, including rerolls and cancellations, before it calls observe().
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from trpg_server.agents import kp_contacts, kp_continuity as kp, kp_identity, scene_travel
from trpg_server.agents.narrative.model import VISIBILITY_PUBLIC
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.room_clock import room_lock


# A mentioned plan, quotation, conditional or request to another PC grants no authority.
_NON_ACTION = re.compile(
    r"[？?「」“”『』\"：:]|如果|要是|假设|假如|能否|要不要|能不能|想知道|是否|计划|明天|昨天|"
    r"不(?:再|要|会|想|打算|准备|能|敢|愿意|应该)?(?:去)?(?:抓|逮捕|扣押|制服|绑|放|松开|埋伏|设伏|控制)|"
    r"先不|暂不|别|不要|没有|已经|之前|曾经|当时|以后|等到|一旦|建议|商量|转述|问|喊|说|命令|让|叫")
_ACTION = re.compile(
    r"(?P<stand_down>取消(?:埋伏|伏击|设伏)|撤(?:掉|去|销)埋伏|放弃(?:埋伏|伏击|设伏)|解除埋伏)|"
    r"(?P<ambush>埋伏|设伏|布下埋伏)|(?P<release>释放|放走|松绑|解开束缚|放开|放了|放掉)|"
    r"(?P<capture>逮捕|抓捕|拘捕|拘留|抓住|抓起来|抓拿|制服|绑住|捆住|扣押|制伏|摁住|按住|按倒|铐住|"
    r"控制住|抓(?!紧|起))")
_STOP = re.compile(r"[，。！；、,\n]|然后|接着|之后|再去|并且|顺便")
_OBJECT = re.compile(r"把|将|对(?!方)|向")
_ITEM = re.compile(r"(?:这|那|一|这只|那只)?(?:机会|线索|衣|把手|绳|门把|扶手|令|计划|情绪|局面|按钮|开关|伤口|栏杆|手电|背包|行李|武器|纸条|信号|压力|法术|魔法|钥匙|证据|书|手枪)")
_SKILLS = {"capture": {"斗殴", "格斗", "格斗斗殴", "力量", "str", "擒拿"},
           "ambush": {"潜行", "隐匿", "躲藏", "stealth"}}
_TITLE = {"capture": "控制对方", "release": "解除控制", "ambush": "设伏", "stand_down": "撤销埋伏"}
_NO_LOCATION = "还不能确认你和目标在同一处，无法直接接触对方。"
_NO_ACTOR = "这一步需要先确认当前行动者、所在位置和行动能力。"
_RESTRAINED = "对方仍受控制，不能重新登场、自由离开或被重复抓捕。"
_PENDING = "这一步还没有结算，先核对现场条件和必要的检定。"
_FAILED = {"capture": "这一次没能控制对方。", "ambush": "这次没能完成隐蔽部署。"}
_SUCCESS = {"capture": "对方已被控制，双方仍在原处。", "ambush": "你已在此设伏，尚未发动行动。",
            "stand_down": "你撤销了先前的埋伏。", "release": "你已解除对对方的控制。"}


def clear_departed(state):
    """A prepared position is lost if its owner leaves, even on a later return."""
    data = state.get("free_actions")
    if not isinstance(data, dict):
        return
    waiting = {k: v for k, v in (data.get("ambushes") or {}).items()
               if isinstance(v, dict) and v.get("location")
               and scene_travel.actor_place(state, k) == v["location"]}
    state["free_actions"] = {**data, "ambushes": waiting}


def apply_consequence(state, event):
    """Pure replay projection, including failures. Never record raw declarations."""
    item = event.get("consequence")
    if not isinstance(item, dict) or item.get("kind") not in _TITLE:
        return
    kind, actor = item["kind"], item.get("actor")
    target, place = item.get("target"), item.get("location")
    if not actor or not place or type(item.get("success")) is not bool:
        return
    data = state.get("free_actions") or {}
    waiting = dict(data.get("ambushes") or {})
    if kind in ("capture", "stand_down"):
        waiting.pop(actor, None)
    if kind == "ambush" and item["success"]:
        waiting[actor] = dict(item)
    if item["success"] and target and kind in ("capture", "release"):
        people = dict(state.get("npc_state") or {})
        entry = dict(people.get(target) or {})
        if kind == "capture":
            entry.update(restrained_by=actor, restraint_card=item.get("card"),
                         restraint_detail=item.get("detail") or "", location=place, following=None)
        else:
            for key in ("restrained_by", "restraint_card", "restraint_detail"):
                entry.pop(key, None)
        people[target] = entry
        state["npc_state"] = people
    state["free_actions"] = {**data, "ambushes": waiting, "last": {
        **(data.get("last") or {}), actor: dict(item)}}


def _declaration(content):
    line = re.sub(r"^\s*(?:@KP\s*)?(?:\[speaker=[^\]]*\]\s*)?", "", content, flags=re.I)
    line = _STOP.split(line.strip(), 1)[0].strip()
    if not line or _NON_ACTION.search(line) or kp._RECAP.search(line) or kp._REMOTE.search(line):
        return None
    if re.search(r"[?？]|(?:吗|么|呢|嘛)[。！]?$", content):
        return None
    action = _ACTION.search(line)
    if not action or re.match(r"^(?:他|她|你|请|有人|建议|我们)", line):
        return None
    prefix = line[:action.start()]
    if re.search(r"不|未|拒绝|考虑|也许|可能|他们|她们|我们|帮我|假装|万一|或者|的话|企图阻止|阻止", prefix):
        return None
    if prefix and not re.match(r"^(?:我|把|将|直接|当场|现在|立刻|马上|上前|试图|尝试|对|向|从|用|在|就地|原地|趁|先|继续)", prefix):
        return None
    if (re.search(r"先去|前往|赶往|走进|进入|抵达|说服|搜查|寻找|打听|调查|追踪|打算去|准备去", prefix)
            or re.match(r"^(?:想|要)?去", prefix.removeprefix("我"))):
        return None
    tail = line[action.end():]
    if action.lastgroup in ("stand_down", "release") and re.search(
            r"不|拒绝|考虑|准备|打算|希望|想|也许|假装|可能|等|商议|试探|尝试|试图|万一|或|的话|看看|让|才", line):
        return None
    obj = _OBJECT.split(prefix)[-1] if _OBJECT.search(prefix) else tail
    if action.lastgroup in ("capture", "release") and (
            _ITEM.match(obj) or obj.startswith(("是", "的", "了一把", "一把")) or obj in ("手", "门")):
        return None
    return action.lastgroup, line, prefix, tail, obj


def _subject(runtime, dialogue, obj, known):
    # Bind the object of the verb, not a bystander or a person mentioned in a later plan.
    if not obj:
        return ""
    people = scene_travel.card_members(runtime.room_info)
    if any(obj.casefold().startswith(str(m["character_card"]["name"]).casefold()) for m in people.values()):
        return ""
    ref = re.fullmatch(r"(他|她|对方|那个人|那人|此人)(?:起来|当场)?", obj)
    if dialogue and ref:
        matches = dialogue._pronoun(ref[1])
        if len(matches) == 1 and matches[0].get("id"):
            return str(matches[0]["id"])
        return ""
    names = []
    for node in runtime.bundle.nodes_of("npc"):
        if node.visibility != VISIBILITY_PUBLIC:
            continue
        for alias in kp._npc_names(node):
            if len(alias) >= 2 and obj.casefold().startswith(alias.casefold()):
                names.append((len(alias), node.id))
    for person in dialogue.people if dialogue else ():
        name = person.get("name") or ""
        if name in known and person.get("id") and obj.casefold().startswith(name.casefold()):
            names.append((len(name), person["id"]))
    longest = max((size for size, _ in names), default=0)
    matches = {key for size, key in names if size == longest}
    if len(matches) != 1 or not re.fullmatch(r"(?:当场|起来|放了|本人|带走|先生|女士|小姐|吧|了)?", obj[longest:]):
        return ""
    return matches.pop()


def _status(runtime, target):
    return (runtime.narrative.get("npc_state") or {}).get(target) or {}


def _card(member):
    card = member.get("character_card") or {}
    return str(card.get("id") or card.get("name") or "")


@dataclass
class Attempt:
    context: object
    kind: str
    actor: str
    card: str
    target: str
    location: str
    detail: str
    scenario: tuple
    blocked: str = ""
    done: bool | None = None

    def obstacle(self, runtime):
        info, state = runtime.room_info, runtime.narrative
        uid = str(self.context.user_id)
        member = scene_travel.card_members(info).get(uid)
        if (not member or not self.card or self.card != _card(member)
                or scene_travel.party_keys(info, state).get(uid) != self.actor
                or _scenario(runtime) != self.scenario or not self.location
                or scene_travel.actor_place(state, self.actor) != self.location
                or (self.context.tool_state.get("scene_detail") or "") != self.detail):
            return _NO_ACTOR
        room = self.context.room_state() if hasattr(self.context, "room_state") else {}
        if (room.get("combat") or {}).get("active"):
            return "战斗正在进行，请按当前战斗回合与对抗规则结算。"
        flags = kp_identity._conditions(member, {})
        if any(flag in flags for flag in ("昏迷", "死亡", "濒死")):
            return "当前行动者的身体状态不允许完成这项行动。"
        waiting = (state.get("free_actions") or {}).get("ambushes", {}).get(self.actor) or {}
        if self.kind in ("ambush", "stand_down"):
            if self.kind == "stand_down" and (not waiting or self.card != waiting.get("card")):
                return "目前没有你已经完成的埋伏。"
            if self.kind == "ambush" and waiting.get("card") == self.card:
                return "你已在这里设伏，尚未发动行动。"
            return ""
        node = runtime.node(self.target) if self.target else None
        if (not node or node.kind != "npc" or node.visibility != VISIBILITY_PUBLIC
                or self.target in self.context.tool_state.get("distant_contacts", ())
                or kp.npc_presence(runtime, node, self.location) != "present"):
            return _NO_LOCATION
        entry = _status(runtime, self.target)
        if self.kind == "capture" and self.detail and self.target not in self.context.tool_state.get("local_contacts", ()):
            return _NO_LOCATION
        if self.kind == "capture" and (entry.get("restrained_by") or entry.get("status") in (
                "captured", "restrained", "detained", "被捕", "被控制", "被绑", "被拘留")):
            return _RESTRAINED
        if self.kind == "release" and (entry.get("restrained_by") != self.actor
                or entry.get("restraint_card") != self.card or entry.get("restraint_detail") != self.detail):
            return "你没有在这里控制着对方。"
        return ""

    def commit(self, passed):
        with room_lock(self.context.room_dir):
            current = NarrativeRuntime.load(self.context)
            self.blocked = self.obstacle(current)
            if self.blocked:
                return
            item = dict(kind=self.kind, actor=self.actor, card=self.card, target=self.target,
                        location=self.location, detail=self.detail, success=passed)
            current.record({"source": "system", "kind": "action", "consequence": item},
                           summary="现场行动已结算")
            self.done = passed

    def observe(self, roller, result):
        if (self.blocked or self.done is not None or self.kind not in _SKILLS
                or str(roller) != str(self.context.user_id)
                or any(result.get(k) for k in ("error", "cancelled", "pending", "timeout"))
                or type(result.get("success")) is not bool or not isinstance(result.get("roll"), int)):
            return
        name = re.sub(r"[\s()（）:：·]", "", str(result.get("name", ""))).lower()
        if name not in _SKILLS[self.kind]:
            return
        self.commit(result["success"])
        result["action_outcome"] = self.blocked or (_SUCCESS if self.done else _FAILED)[self.kind]


def _scenario(runtime):
    return (runtime.room_info.get("scenario_id"), runtime.bundle.scenario_version,
            runtime.room_info.get("dialogue_epoch"))


def prepare(context, runtime, dialogue, content):
    """Bind only local, explicit acts. No speculative outcome is persisted."""
    tools, state = context.tool_state, runtime.narrative
    if not state.get("free_actions") and not _ACTION.search(content):
        return ""
    uid = str(context.user_id)
    actor = scene_travel.party_keys(runtime.room_info, state).get(uid)
    place, detail = scene_travel.actor_place(state, actor), tools.get("scene_detail") or ""
    card = _card(scene_travel.card_members(runtime.room_info).get(uid) or {})
    known, absent = [], []
    hints = []
    if dialogue:
        known, absent = kp_contacts.contacts(runtime, dialogue, place, detail)
    if state.get("free_actions"):
        waiting = state["free_actions"].get("ambushes", {}).get(actor, {})
        if waiting.get("location") == place and waiting.get("detail") == detail and waiting.get("card") == card:
            hints.append("你已就地设伏。新目标进入时只交代可察觉的变化，暴露或动手须另行结算。")
        tools["restrained_aliases"] = {}
        for key, status in (state.get("npc_state") or {}).items():
            if not status.get("restrained_by"):
                continue
            node = runtime.node(key)
            if node and node.visibility == VISIBILITY_PUBLIC:
                tools["restrained_aliases"].update((a, key) for a in kp._npc_names(node) if len(a) >= 2)
        local = []
        for person in dialogue.people if dialogue else ():
            if person.get("name") in known and _status(runtime, person.get("id")).get("restrained_by"):
                local.append(person.get("id"))
                tools["restrained_aliases"][person["name"]] = person.get("id")
                hints.append(f"现场的{person['name']}已受控制，仍可说话，不能重演初遇或擅自离开。")
        if any(key not in local and status.get("restrained_by") == actor and status.get("restraint_card") == card
               and status.get("location") == place and status.get("restraint_detail") == detail
               for key, status in (state.get("npc_state") or {}).items()):
            hints.append("你先前在这里控制的人仍未被释放，不能让其重演登场或擅自离开。")
    decl = _declaration(content)
    if (not decl or tools.get("kp_moved") or tools.get("travel_block") or tools.get("verified_actions")
            or tools.get("kp_route") not in ("stay", None)):
        return " ".join(hints)
    kind, line, prefix, tail, obj = decl
    target = _subject(runtime, dialogue, obj, known) if kind in ("capture", "release") else ""
    if kind == "ambush":
        # Waiting for a named contact is not proof that the person is here.
        if dialogue:
            visible = set(known + absent)
            known_ids = {p["id"] for p in dialogue.people if p.get("id") and p.get("name") in visible
                         and p["name"] in line}
            target = known_ids.pop() if len(known_ids) == 1 else ""
        else:
            target = ""
    if kind in ("capture", "release") and not obj and not re.search(r"抓人|抓捕|放开|逮捕|拘捕|释放", line):
        return " ".join(hints)
    attempt = Attempt(context, kind, actor, card, target, place, detail, _scenario(runtime))
    tools["local_action"] = attempt
    spot = re.search(r"(?<!现)在([^把将对向]+?)(?:把|将|对|向|先|准备|$)", prefix)
    if not spot and kind == "ambush":
        spot = re.match(r"在(.+?)(?:等|拦|抓|$)", tail)
    if spot:
        phrase, claimed = scene_travel.destination("去" + spot[1], runtime.bundle)
        if (phrase and claimed != place) or (scene_travel._ROOM_DETAIL.fullmatch(spot[1]) and spot[1] != detail):
            attempt.blocked = "先核对你所在的位置，不能在别处直接完成行动。"
    attempt.blocked = attempt.blocked or attempt.obstacle(runtime)
    if not attempt.blocked and kind == "capture":
        tools.setdefault("restrained_aliases", {}).update(
            (alias, target) for alias in kp._npc_names(runtime.node(target)) if len(alias) >= 2)
    if not attempt.blocked and kind in ("stand_down", "release"):
        attempt.commit(True)
    if attempt.blocked:
        hints.append(attempt.blocked + " 不做检定，不移动目标，不补全其身份或行踪。")
    elif attempt.done:
        hints.append(_SUCCESS[kind] + "无须检定。")
    else:
        skill = "潜行" if kind == "ambush" else "斗殴或力量"
        hints.append(f"本次尝试{_TITLE[kind]}。先核对方式和阻碍，条件不足只交代障碍。可行且有风险时用 "
                     f"check.roll_room_check 为发言者做{skill}检定，以 action_outcome 为准。"
                     "不得替别人检定、跳过抵抗、把设伏写成抓获或让下一步自动发生。")
    return " ".join(hints)


_CLAIMS = re.compile(r"(?:成功|已经|终于|轻易|顺利|牢牢|一把|被|你(?:把.{1,10})?)[^。！？没未不试想备需]{0,6}"
                     r"(?:制服|制伏|按住|摁住|扣押|绑住|捆住|抓住|抓捕|抓获|逮捕|放开|释放)|"
                     r"(?:已经|成功|顺利)(?:在.{1,8})?(?:埋伏|设伏)|(?:埋伏|设伏)好了|"
                     r"失去(?:了)?自由|(?:伏击|埋伏|控制|抓捕|逮捕|设伏)(?:已|已经)?(?:成功|完成|就绪)|束手就擒|"
                     r"控制住了|(?:双手|手腕).{0,6}(?:被缚|反剪|被绑|铐住)|动弹不得")


_ESCAPE = re.compile(r"^(?:忽然|随后|竟然|突然|已经|直接|又|再次|正|悄悄|若无其事地|趁机|自行|轻易地?)*"
                     r"(?:挣脱|脱逃|逃脱|逃走|逃跑|跑开|溜走|重获自由|推门而入|走进|走出|离开|转身离去|大步离开)")


def conflict(context, text, state):
    """Catch explicit attempts to narrate an unearned result or replay a captured NPC."""
    attempt = context.tool_state.get("local_action")
    if attempt and not attempt.done and _CLAIMS.search(text):
        return attempt.blocked or (_FAILED[attempt.kind] if attempt.done is False else _PENDING)
    if attempt and attempt.done and attempt.kind == "ambush" and _CLAIMS.search(text) and re.search(
            r"制服|抓住|抓获|绑住|按住|逮捕|束手就擒|控制住", text):
        return _SUCCESS["ambush"]
    for alias, key in context.tool_state.get("restrained_aliases", {}).items():
        entry = ((state or {}).get("npc_state", {}).get(key) or {})
        if entry.get("restrained_by"):
            if any(_ESCAPE.match(text[m.end():]) for m in re.finditer(re.escape(alias), text, re.I)):
                actor = context.tool_state.get("scene_actor")
                if (entry.get("restrained_by") == actor and entry.get("location") == scene_travel.actor_place(state, actor)
                        and entry.get("restraint_detail") == (context.tool_state.get("scene_detail") or "")):
                    return "对方仍受控制，现场尚未发生脱身或转移。"
                return "现场还无法确认这一动向。"
    if "action_outcome" in text:
        return "这次现场行动仍需核实。"
    return None
