"""Player-facing scene handouts in graph rooms. A graph binding always takes priority."""
from __future__ import annotations

import json
import re
from collections import Counter

from trpg_server.agents import scene_travel
from trpg_server.agents.kp_triggers import fired_trigger_ids
from trpg_server.room_ops import teams
from trpg_server.scenario_store import build_trigger_message


def _here(node, module, condition):
    if str(module.get("scene_id") or module.get("id")) == node.id:
        return True
    # A shared notice may have a specific list of other display sites. Only
    # accept an explicit place list, not an incidental mention in the text.
    places = re.match(r"^在(.{2,40}?)(?:实际)?(?:阅读|查看|取阅|查阅)", condition)
    if not places:
        return False
    allowed = set(re.split(r"、|或|和|以及", places[1]))
    return bool(allowed.intersection([node.title, *node.aliases]))


def _reader(runtime, context):
    """Resolve only the requester, never a model-supplied PC or the whole party."""
    tools = getattr(context, "tool_state", {})
    uid = str(getattr(context, "user_id", None) or "")
    if not uid:
        return None
    member = scene_travel.card_members(runtime.room_info).get(uid)
    if (tools.get("unassigned_actor") or tools.get("travel_block") or not teams.eligible(member)
            or member.get("character_card_paused") or str(member.get("role")).lower() in ("spectator", "observer")):
        return None
    state = runtime.narrative
    actor = scene_travel.party_keys(runtime.room_info, state).get(uid)
    if not actor or tools.get("scene_actor", actor) != actor:
        return None
    if scene_travel.actor_place(state, actor) != runtime.location_id:
        return None
    return actor


def _seen(runtime, actor):
    # Older room-wide releases have a count but no recipient list.
    fires = runtime.narrative.get("trigger_fires") or {}
    seen = set()
    for key in fired_trigger_ids(runtime.narrative):
        pcs = fires.get(key, {}).get("pcs")
        if not isinstance(pcs, list) or not pcs or actor in pcs:
            seen.add(key)
    return seen


def _candidates(runtime, actor):
    node = runtime.location_node()
    if not actor or not node or node.kind != "location" or runtime.narrative.get("location") != node.id:
        return {}
    native = {str(t.get("id")) for t in runtime.bundle.triggers}
    rows = [(str(t["id"]), m, t) for m in runtime.scenario.get("modules", [])
            if m.get("module_type") == "scene" for t in m.get("triggers") or [] if t.get("id")]
    counts = Counter(key for key, _, _ in rows)
    items = {}
    for key, module, item in rows:
        condition = str(item.get("condition") or "").strip()
        if (key in native or counts[key] != 1 or not condition or item.get("enabled") is False
                or item.get("visibility") != "player_visible" or not _here(node, module, condition)):
            continue
        # High-spoiler documents need an authored gate or manual release.
        if item.get("spoiler_level", 0) >= 3:
            continue
        items[key] = item
    return items


def available(runtime, context):
    actor = _reader(runtime, context)
    seen = _seen(runtime, actor)
    return [{"trigger_id": key, "label": t.get("display_name") or t.get("keyword"), "binding": "scene"}
            for key, t in _candidates(runtime, actor).items() if key not in seen or t.get("repeatable")]


def directive(runtime, context):
    actor = _reader(runtime, context)
    items = _candidates(runtime, actor)
    if not items:
        return ""
    seen = _seen(runtime, actor)
    rows = [[key, (t.get("display_name") or t.get("keyword") or "")[:45],
             "本人已收" if key in seen and not t.get("repeatable") else t["condition"][:100]]
            for key, t in list(items.items())[:12]]
    return ("现场资料（编号、名称、条件，仅供核对）。玩家实际满足条件才用 trigger.request "
            "传 trigger_id 和 condition_met=true。资料编号不属于 narrative.reveal_clue。"
            "只发给本次行动的调查员。拿到回执才可说发出，不向全房复述内容、编号或条件。\n"
            + json.dumps(rows, ensure_ascii=False))


def _check_met(runtime, context, condition):
    from trpg_server.agents.runtime import _check_label
    from trpg_server.agents.tools.dice import _checks_capability
    from trpg_server.agents.tools.trigger import _condition_requires_check

    # Scene text also uses shorthand such as “侦查成功”, without the word 检定.
    condition = condition.casefold().replace("侦查", "侦察")
    skills = set(runtime._projection().skill_names) | {"侦察", "说服", "取悦"}
    if re.search("成功|失败|通过", condition):
        checks = _checks_capability(runtime.room_info.get("ruleset_id") or runtime.scenario.get("ruleset_id"))
        if callable(getattr(checks, "catalog_names", None)):
            skills.update(checks.catalog_names())
    named = {skill for skill in skills if skill and skill in condition}
    if not _condition_requires_check(condition) and not (named and re.search("成功|失败|通过", condition)):
        return True
    if re.search("失败|大成功|极难|困难", condition):
        return False
    if len(named) > 1 and not re.search("或|任选|任一", condition):
        # Compound checks require an authored graph gate or an explicit KP decision.
        return False
    # The turn registry retains the authenticated roller, including on retries.
    # A bare last_check has no such binding and could belong to another player.
    for row in getattr(context, "tool_state", {}).get("rolled_checks") or []:
        if row.get("roller") != f"uid:{context.user_id}":
            continue
        result = row.get("outcome") or {}
        skill = _check_label(result)
        if (result.get("success") is True and type(result.get("roll")) is int and 1 <= result["roll"] <= 100
                and skill and skill == _check_label({"skill": row.get("label")}) and skill in condition):
            return True
    return False


def request(runtime, context, key, args):
    """Called under the room lock. Never fall back from a denied graph trigger."""
    actor = _reader(runtime, context)
    items = _candidates(runtime, actor)
    item = items.get(key)
    if item is None:
        return None

    def deny(reason):
        return {"triggered": False, "trigger_id": key, "denied": [{"trigger_id": key, "reason": reason}]}

    tools = getattr(context, "tool_state", {})
    if key in _seen(runtime, actor) and not item.get("repeatable"):
        return deny("once")
    if args.get("condition_met") is not True or tools.get("private_used"):
        return deny("condition_not_met")
    action = tools.get("local_action")
    if action and not action.done:
        return deny("action_incomplete")
    if not _check_met(runtime, context, item["condition"]):
        return deny("check_required")
    message = build_trigger_message(runtime.scenario, key)
    if not message or not message.get("content"):
        return deny("attachment_unavailable")
    # The UI receives the actual attachment. The agent sees only a receipt.
    message["metadata"].pop("trigger_condition", None)
    message["metadata"].update(scene_handout=True, revealed_to=[context.user_id])
    runtime.record({"kind": "trigger_fire", "trigger_id": key, "source": "scene_handout",
                    "pc": actor}, summary=f"展示场景资料 {key}")
    return {"triggered": True, "trigger_id": key, "direct_messages": [message]}
