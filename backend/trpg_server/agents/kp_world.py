"""NPC schedules are game-time events. No background jobs or wall clock.

Only a named, available NPC can act. A plan never changes a player's location,
releases clues or takes possessions. Its evidence is checked, not copied to the
public transcript. Execution rechecks the actor, trigger and path under room lock.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import replace

from trpg_server import room_clock
from trpg_server.agents import kp_continuity, scene_travel
from trpg_server.agents.case_record import _NUM, _number
from trpg_server.agents.narrative import ledger, state_store
from trpg_server.agents.narrative.runtime import NarrativeRuntime, NarrativeRuntimeError
from trpg_server.agents.narrative.store import NarrativeStoreError
from trpg_server.agents.room_state import mutate_room_state
from trpg_server.agents.tools.base import AgentTool
from trpg_server.room_rules import load_room_info

log = logging.getLogger(__name__)
_GUIDE = ("【幕后日程】仅在已明确的约定或剧本安排下，用 narrative_plan_npc 安排稍后移动、"
          "当面示警或看守物品。不得公开幕后计划、替玩家跳时、凭空增删证据或替玩家判定行动。")
_VERBS = {"move": r"去|到|离开|走|往|赴|赶|逃|回|前来|动身|出发|转移",
          "warn": r"提醒|告知|通知|通风报信|示警|警告|传信|报警",
          "guard": r"看守|看管|守住|保护|保管|盯住|守着"}
_STOP = {"dead", "captured", "restrained", "detained", "unconscious", "incapacitated",
         "死亡", "被捕", "被控制", "失踪", "离场", "昏迷", "被绑", "被拘留"}
_DELAY = re.compile(rf"({_NUM}|半)(分钟|小时)(?:之?后|过去)")
_TOMORROW = re.compile(r"次日|明天|翌日|第二天")
_UNCONFIRMED = re.compile(r"不去|不会|不能|别去|不要|并未|没有|并不|已经|取消|假如|如果|可能|也许|据说|[?？]")


def _id(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()[:24]


def _branch(rt):
    return _id(rt.room_info.get("scenario_id"), rt.bundle.scenario_version, rt.bundle.build_hash,
               rt.room_info.get("dialogue_epoch"))


def _plans(state):
    data = state.get("world_plans")
    return data if isinstance(data, dict) else {}


def _blocked(entry):
    return (kp_continuity.npc_unavailable(entry) or entry.get("restrained_by") or entry.get("following")
            or str(entry.get("status") or "").lower() in _STOP)


def _in_inventory(state, target):
    return any(target in (entry.get("inventory") or ()) for entry in state["pc_state"].values())


def interrupt(state):
    """A cancelled departure must not revive on release or on returning to the origin."""
    for key, plan in _plans(state).items():
        guard = plan.get("action") == "guard"
        if plan.get("status") != "pending" and not (guard and plan.get("status") == "done"):
            continue
        participants = [key, plan["target"]] if plan["action"] == "warn" else [key]
        entries = (state["npc_state"].get(npc) or {} for npc in participants)
        if (any(_blocked(person) or person.get("location") not in (None, plan["origin"]) for person in entries)
                or (plan.get("flag") and state["flags"].get(plan["flag"]) is not True)
                or (guard and _in_inventory(state, plan["target"]))):
            state["world_plans"] = {**_plans(state), key: dict(plan, status="cancelled")}


def project_plan(state, event):
    """Replay only the committed decision. No historical clock or graph lookups."""
    plans = _plans(state)
    npc = event["npc_id"]
    if event.get("step") == "schedule":
        state["world_plans"] = {**plans, npc: dict(event["plan"], status="pending")}
        return
    plan = plans.get(npc)
    if not plan or plan.get("status") != "pending" or plan.get("id") != event.get("plan_id"):
        return
    done = event["step"] == "execute"
    if done and plan["action"] == "move":
        # Use the NPC projection. Party movement, its visit log and its scene clock are unrelated.
        state_store._apply_attitude(state, {"npc_id": npc, "location": plan["target"], "following": None})
    state["world_plans"] = {**plans, npc: dict(plan, status="done" if done else "cancelled",
                                             closed_turn=event["turn"])}


def _record(rt, step, npc, plan):
    """Persist only the changed NPC slots, preserving the party's global room cursor."""
    event = {"id": "world_" + plan["id"] + ("_start" if step == "schedule" else "_end"),
             "kind": "world_plan", "source": "system", "step": step, "npc_id": npc,
             "turn": rt.narrative["clock"]["turn"], "plan_id": plan["id"]}
    if step == "schedule":
        event["plan"] = plan
    committed = ledger.append_ledger_event(rt.room_dir, event, bundle=rt.bundle)["payload"]

    def apply(state):
        initial = state_store.narrative_from_room_state(state)
        updated = state_store.apply_to_narrative(initial, committed)
        target = state.setdefault("narrative", initial)
        for key in ("npc_state", "world_plans", "applied_event_ids"):
            target[key] = updated[key]
        return state

    saved = mutate_room_state(rt.room_dir, apply)["narrative"]
    for key in ("npc_state", "world_plans", "applied_event_ids"):
        rt.narrative[key] = saved[key]


def _refresh(rt):
    info = load_room_info(rt.room_dir)
    if any(info.get(key) != rt.room_info.get(key) for key in ("scenario_id", "scenario_version", "dialogue_epoch")):
        return None
    return replace(rt, narrative=state_store.load_narrative_state(rt.room_dir), room_info=info)


def _clock(rt):
    """Return the clock source, elapsed seconds and either midnight or story day."""
    if room_clock.is_enabled(rt.room_info):
        clock = room_clock.read_clock(rt.room_info) or {}
        moment = room_clock.parse_moment(clock.get("current"))
        if not moment:
            return "game", 0, None
        # The owner's corrections shift the displayed calendar but never spend a delay.
        elapsed = int((moment - room_clock.parse_moment(clock["started_at"])).total_seconds())
        elapsed -= sum(int(row["delta_seconds"]) for row in clock["corrections"]
                       if isinstance(row.get("delta_seconds"), int))
        midnight = room_clock.SECONDS_PER_DAY - (moment.hour * 3600 + moment.minute * 60 + moment.second)
        return "game", elapsed, elapsed + midnight
    clock = rt.narrative["clock"]
    return "story", int(clock.get("story_minutes") or 0) * 60, int(clock.get("story_day") or 1)


def _available(rt, npc, origin):
    entry = rt.narrative["npc_state"].get(npc) or {}
    actor = rt.node(npc)
    return (actor and actor.kind == "npc" and not _blocked(entry)
            and kp_continuity.npc_presence(rt, actor, origin) == "present")


def _possible(rt, npc, plan):
    origin, target = plan["origin"], plan["target"]
    if not rt.node_visible(origin) or not _available(rt, npc, origin):
        return False
    flag = plan.get("flag")
    if flag and rt.narrative["flags"].get(flag) is not True:
        return False
    view = replace(rt, narrative=dict(rt.narrative, location=origin))
    if plan["action"] == "move":
        node = rt.node(target)
        return (node and node.kind == "location" and node.id != origin and rt.node_visible(target)
                and any(edge["target_id"] == target for edge in view.exits(include_blocked=False)))
    if plan["action"] == "warn":
        return npc != target and _available(rt, target, origin)
    if plan["action"] == "guard":
        return not _in_inventory(rt.narrative, target) and any(
            obj["id"] == target for obj in view.location_card().get("objects", ()))
    return False


def advance(runtime):
    """Settle due plans at a turn boundary or a confirmed room time command."""
    if not runtime or not runtime.room_dir or not _plans(runtime.narrative):
        return
    try:
        with room_clock.room_lock(runtime.room_dir):
            rt = _refresh(runtime)
            if not rt:
                return
            source, seconds, day = _clock(rt)
            # A single jump may cross several appointments; re-read projections after each.
            order = sorted(_plans(rt.narrative), key=lambda key: (
                _plans(rt.narrative)[key].get("deadline", float("inf")), key))
            for npc in order:
                plan = _plans(rt.narrative)[npc]
                if plan.get("status") != "pending":
                    continue
                if plan["branch"] != _branch(rt) or source != plan["source"] or not _possible(rt, npc, plan):
                    _record(rt, "cancel", npc, plan)
                    continue
                due = day >= plan["next_day"] if "next_day" in plan else seconds >= plan["deadline"]
                if due:
                    _record(rt, "execute", npc, plan)
            for key in ("world_plans", "npc_state", "applied_event_ids"):
                if key in rt.narrative:
                    runtime.narrative[key] = rt.narrative[key]
    except (OSError, ValueError, NarrativeRuntimeError, NarrativeStoreError):
        log.warning("NPC schedule deferred until next turn", exc_info=True)


def prepare(runtime, context):
    """Settle before resolving presence. Describe only an effect visible here."""
    if not runtime:
        return ""
    tools = context.tool_state
    tools["kp_world_runtime"] = runtime
    advance(runtime)
    state = runtime.narrative
    if not _plans(state):
        return ""
    pending = any(plan.get("status") == "pending" for plan in _plans(state).values())
    fallback = _GUIDE if pending else ""
    place = kp_continuity._speaker_location(runtime, context.user_id)
    if not place or tools.get("scene_detail") or place != runtime.location_id:
        return fallback
    previous = _previous(context)
    checkpoint = previous.get("dialogue_state") or {}
    if checkpoint.get("scenario") != str(runtime.room_info.get("scenario_id") or "") or (
            checkpoint.get("epoch") != runtime.room_info.get("dialogue_epoch")):
        checkpoint = {}
    details = scene_travel.bound_details(runtime, checkpoint)
    if scene_travel.detail_at(details, tools.get("scene_actor"), place):
        return fallback
    snapshot = checkpoint.get("sightings", {}).get(str(context.user_id), {})
    member = scene_travel.card_members(runtime.room_info).get(str(context.user_id), {})
    card = member.get("character_card") or {}
    names = {}
    if card and snapshot.get("card") == str(card.get("id") or card["name"]):
        names = {row["key"]: row["name"] for row in snapshot.get("rows", [])
                 if isinstance(row, dict) and row.get("key") and row.get("name")}
    waiting = (state.get("free_actions") or {}).get("ambushes", {}).get(tools.get("scene_actor"), {})
    lines = [_GUIDE]
    for npc, plan in _plans(state).items():
        if plan.get("status") != "done" or plan["branch"] != _branch(runtime):
            continue
        if plan["action"] == "guard":
            if place == plan["origin"] and _possible(runtime, npc, plan):
                obj = next(o for o in runtime.location_card()["objects"] if o["id"] == plan["target"])
                lines.append(f"{names.get(npc, '现场有人')}正在看守{obj['name']}，取用仍须实际行动。")
            continue
        if plan["closed_turn"] < state["clock"]["turn"] - 1:
            continue
        if plan["action"] == "warn":
            if place == plan["origin"] and _available(runtime, plan["target"], place):
                lines.append(f"{names.get(plan['target'], '现场有人')}已有戒心，只写可观察的反应。")
        elif place == plan["target"] and _available(runtime, npc, place):
            lines.append(f"{names.get(npc, '有人')}现已在场，不交代来路，未认识时不要透露姓名。")
            if (waiting.get("location") == place and not waiting.get("detail")
                    and waiting.get("target") in ("", npc)):
                lines.append("设伏者等候的目标已到，留出反应机会，勿代玩家发动伏击或判定结果。")
    return "\n".join(lines[:8]) if len(lines) > 1 else fallback


def after_clock(room_dir, room_id):
    """A missing graph must not invalidate an already committed manual time change."""
    from flask import has_app_context, current_app
    from trpg_server.agents.context import AgentRequestContext
    from trpg_server.settings import SCENARIOS_DIR

    if not any(p.get("status") == "pending" for p in _plans(state_store.load_narrative_state(room_dir)).values()):
        return
    scenarios = current_app.config.get("SCENARIOS_DIR", SCENARIOS_DIR) if has_app_context() else SCENARIOS_DIR
    context = AgentRequestContext(room_dir=room_dir, room_id=room_id, scenarios_dir=scenarios)
    advance(NarrativeRuntime.load(context))


def _node(rt, name, kind):
    """Do not guess between namesakes."""
    if not isinstance(name, str) or not name.strip():
        return None
    key = name.strip()
    node = rt.node(key)
    if node and node.kind == kind:
        return node
    candidates = [n for n in rt.bundle.nodes_of(kind) if key in (n.title, *n.aliases)]
    return candidates[0] if len(candidates) == 1 else None


def _previous(ctx):
    history = ctx.tool_state.get("world_history") or []
    return next((m for m in reversed(history) if isinstance(m, dict) and (
        m.get("role") == "assistant" or m.get("compact"))), {})


def _matching_line(quote, *sources):
    # A fragment of "如果……张三十分钟后去邮局" must not become a firm appointment.
    for source in sources:
        if isinstance(source, str) and quote in source:
            for line in re.split(r"(?<=[。！？；\n])", source):
                if quote in line and not _UNCONFIRMED.search(line):
                    return line
    return ""


def _proof(rt, ctx, npc, target, action, quote):
    if not (isinstance(quote, str) and 4 <= len(quote) <= 120 and target and target in quote
            and re.search(_VERBS[action], quote)):
        return ""
    if not (_DELAY.search(quote) or _TOMORROW.search(quote)
            or re.search(r"稍后|一会儿?后|等会儿?|过会儿?|晚些时候|待会儿?|一刻钟后", quote)):
        return ""
    line = _matching_line(quote, npc.body, npc.summary, npc.kp_notes)
    if line:
        return _id(npc.id, "script", line)
    if not any(name and name in quote for name in [npc.title, *npc.aliases]):
        return ""
    scene = rt.location_node()
    if scene:
        line = _matching_line(quote, scene.body, scene.summary, scene.kp_notes)
        if line:
            return _id(npc.id, scene.id, line)
    # Never accept player-supplied declarations as evidence of an NPC's intentions.
    latest = _previous(ctx)
    line = _matching_line(quote, latest.get("content"))
    if not latest.get("compact") and line:
        return _id(npc.id, "observed", line)
    return ""


def _request(rt, ctx, args):
    actor = ctx.tool_state.get("scene_actor")
    if actor:
        scene_travel.focus(rt.narrative, actor)
    place = kp_continuity._speaker_location(rt, ctx.user_id)
    if not place or place != rt.location_id:
        return {"error": "无法确认调查员所在地点。"}
    npc = _node(rt, args.get("npc"), "npc")
    if not npc or not _available(rt, npc.id, rt.location_id):
        return {"error": "仅能安排已确认在场且行动自由的唯一 NPC。"}
    action = args.get("action")
    existing = _plans(rt.narrative).get(npc.id, {})
    if action == "cancel":
        if existing.get("status") != "pending":
            return {"error": "当前没有待办约定。"}
        _record(rt, "cancel", npc.id, existing)
        return {"cancelled": True}
    if not isinstance(action, str) or action not in _VERBS:
        return {"error": "未知日程动作。"}
    name = args.get("target")
    if action == "guard":
        objects = [o for o in rt.location_card().get("objects", ()) if o["id"] and name in (o["id"], o["name"])]
        target, title = (objects[0]["id"], objects[0]["name"]) if len(objects) == 1 else (None, None)
    else:
        node = _node(rt, name, "npc" if action == "warn" else "location")
        target, title = (node.id, node.title) if node else (None, None)
    plan = dict(branch=_branch(rt), origin=rt.location_id, target=target, action=action)
    if args.get("requires_flag"):
        plan["flag"] = str(args["requires_flag"])
    if not target or not _possible(rt, npc.id, plan):
        return {"error": "地点、通路、对象或前提不满足，不能安排这件事。"}
    proof = _proof(rt, ctx, npc, title, action, args.get("basis"))
    if not proof:
        return {"error": "请逐字引用剧本或上一轮已确认的 NPC 安排，须含延时、动作及目标。"}
    source, seconds, day = _clock(rt)
    delay = args.get("after_minutes")
    stated = _DELAY.search(args["basis"].replace(npc.title, " ").replace(title, " "))
    if stated:
        amount = 0.5 if stated[1] == "半" else _number(stated[1])
        if not amount or delay != amount * (60 if stated[2] == "小时" else 1):
            return {"error": "等待时长与约定不符。"}
    if bool(_TOMORROW.search(args["basis"])) != bool(args.get("next_day")):
        return {"error": "次日安排须与原约定一致。"}
    if "一刻钟后" in args["basis"] and delay != 15:
        return {"error": "等待时长与约定不符。"}
    if args.get("next_day") is True and delay is None and day:
        if source == "story":
            plan["next_day"] = day + 1
        else:
            plan["deadline"] = day
    elif type(delay) is int and 1 <= delay <= 10080 and not args.get("next_day"):
        plan["deadline"] = seconds + 60 * delay
    else:
        return {"error": "须指定 1 至 10080 分钟或次日，不能同时指定；房主时钟未初始化时只能指定分钟。"}
    plan.update(source=source, id=_id(plan["branch"], npc.id, action, target, proof))
    if plan["id"] == existing.get("id") or "world_" + plan["id"] + "_start" in rt.narrative["applied_event_ids"]:
        return {"scheduled": False, "duplicate": True}
    if existing.get("status") == "pending":
        return {"error": "该人物已有安排。若原约定确已作废，请先取消。"}
    _record(rt, "schedule", npc.id, plan)
    return {"scheduled": True, "summary": "已记入幕后日程，尚未发生，不向玩家预告。"}


def plan_npc(arguments, context):
    if not getattr(context, "room_dir", None) or getattr(context, "agent_id", "") != "kp":
        return {"error": "仅可在 KP 房间使用。"}
    try:
        with room_clock.room_lock(context.room_dir):
            runtime = context.tool_state.get("kp_world_runtime") or NarrativeRuntime.load(context)
            rt = _refresh(runtime)
            if not rt:
                return {"error": "房间或剧本已变化，请重新确认。"}
            result = _request(rt, context, arguments)
            if "world_plans" in rt.narrative:
                runtime.narrative["world_plans"] = rt.narrative["world_plans"]
            return result
    except (NarrativeRuntimeError, NarrativeStoreError, OSError, ValueError):
        log.warning("NPC schedule unavailable", exc_info=True)
        return {"error": "暂时无法确认幕后日程。"}


WORLD_TOOL = AgentTool(
    name="narrative.plan_npc",
    rulesets=("coc7",),
    description=("仅凭剧本或上轮 KP 已确认约定安排在场 NPC 的延时行动，不得据玩家猜测排程。"
                 "move 走相邻开放出口；warn 当面通知同场 NPC；guard 看守现场物品；cancel 撤销。"
                 "basis 逐字摘录含延时、动作与目标名称的原句，引用场景/上轮时须含 NPC 姓名。"
                 "after_minutes 或 next_day 二选一，requires_flag 可限定既有前提。"),
    parameters={"type": "object", "properties": {
        "npc": {"type": "string"}, "action": {"type": "string", "enum": [*_VERBS, "cancel"]},
        "target": {"type": "string"}, "basis": {"type": "string", "maxLength": 120},
        "after_minutes": {"type": "integer", "minimum": 1, "maximum": 10080},
        "next_day": {"type": "boolean"}, "requires_flag": {"type": "string"},
    }, "required": ["npc", "action"], "additionalProperties": False},
    handler=plan_npc,
)
