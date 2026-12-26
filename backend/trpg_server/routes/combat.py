"""战斗轮 REST API。

战斗规则与状态结算都在 ``agents/tools/combat.py``；本模块只负责把它接到
房间前端：读取战斗面板数据、校验「谁在当前回合」，并把玩家选择的动作
转成一次「玩家自己掷骰」的攻击检定（复用 ``player_roll`` 的投掷流程）。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from flask import Blueprint, current_app, request, session

from trpg_server import keeper_extensions as ext, room_kp, weapon_catalog
from trpg_server.combat.visibility import player_view, public_roll
from trpg_server.agents import player_roll
from trpg_server.agents.tools import combat
from trpg_server.agents.tools.dice import _percentile_from_faces, _plan_percentile
from trpg_server.combat.registry import flow_mode, skill_names, unarmed_weapon
from trpg_server.json_store import read_json
from trpg_server.responses import error_response, success_response
from trpg_server.room_clock import room_lock
from trpg_server.agents.tools.private_intel import branch
from trpg_server.settings import CONFIG_DIR, SCENARIOS_DIR
from trpg_server.routes.rooms import (
    _can_access,
    _denied,
    _find_room,
    _is_elevated,
    _require_login,
)

bp = Blueprint("combat", __name__)
logger = logging.getLogger(__name__)


@bp.after_request
def _no_shared_cache(response):
    response.headers["Cache-Control"] = "private, no-store"
    return response

SUPPORTED_ACTIONS = {
    "attack",
    "shoot",
    "maneuver",
    "next",
    "end",
    "delay",
    "disengage",
    "reload",
    "ready",
    "cast",
}
UTILITY_ACTIONS = {"delay", "disengage", "reload", "ready", "cast"}


class CombatRoomContext:
    """给 combat 工具用的轻量上下文；``room_info`` 每次都从磁盘读取最新状态。"""

    def __init__(self, room_dir: Path, room_id: str) -> None:
        self.room_dir = room_dir
        self.room_id = room_id
        self.config_dir = Path(current_app.config.get("CONFIG_DIR", CONFIG_DIR))
        self.scenarios_dir = Path(current_app.config.get("SCENARIOS_DIR", SCENARIOS_DIR))
        self.tool_state: dict[str, Any] = {}
        self.user_id = str(session.get("user_id") or "")
        info = self.room_info()
        self.private_combat = room_kp.is_human_kp_mode(info)
        self.branch = branch(info)

    def room_info(self) -> dict[str, Any]:
        from trpg_server.house_rules_store import attach_view

        info = read_json(Path(self.room_dir) / "info.json", default={})
        return attach_view(info) if isinstance(info, dict) else {}


def _context(room_dir: Path, room_id: str) -> CombatRoomContext:
    return CombatRoomContext(room_dir, room_id)


def _member_for_combatant(info: dict[str, Any], name: Any) -> dict[str, Any] | None:
    """按角色卡名/用户名在房间成员中定位该战斗参与者。"""
    expected = str(name or "").strip().casefold()
    if not expected:
        return None
    for member in (info.get("members") or []):
        if not isinstance(member, dict):
            continue
        card = member.get("character_card") if isinstance(member.get("character_card"), dict) else {}
        names = {
            str(member.get("username") or "").casefold(),
            str(member.get("character_name") or "").casefold(),
            str(card.get("name") or "").casefold(),
        }
        if expected in names:
            return member
    return None


def _owner_user_id(info: dict[str, Any], name: Any, state: dict[str, Any]) -> str:
    # A monster with the same name as an account never grants control to that account.
    row = next((item for item in state.get("order", []) if item.get("name") == name), None)
    if row and not row.get("is_player"):
        return ""
    if row and row.get("user_id") is not None:
        return str(row["user_id"])
    member = _member_for_combatant(info, name)
    return str(member.get("user_id") or "") if member else ""


def _is_manager(info: dict[str, Any]) -> bool:
    return room_kp.is_room_kp(info, session.get("user_id"))


def _actions(info, state):
    current = state.get("current")
    actor = _owner_user_id(info, current, state) if current else ""
    uid = str(session.get("user_id") or "")
    human = room_kp.is_human_kp_mode(info)
    manager = _is_manager(info)
    elevated = not human and _is_elevated()
    own = actor == uid and (not human or uid in ext.eligible_players(info))
    enabled = bool(current) and not info.get("archived")
    can_act = enabled and (own or elevated or (human and manager and not actor))
    can_advance = enabled and (own or elevated or (manager and (human or not actor)))
    return actor, can_act, can_advance


def _state_payload(
    state: dict[str, Any],
    info: dict[str, Any],
    context: CombatRoomContext,
    *,
    combat_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """补充前端渲染动作按钮所需的信息。

    ``combat_data`` 由调用方传入时复用同一次磁盘读取，避免轮询反复解析 state.json。
    """
    current = state.get("current")
    actor_user_id, can_act, can_advance = _actions(info, state)
    manager = _is_manager(info)
    if room_kp.is_human_kp_mode(info) and not manager:
        state = player_view(state)
    user_id = str(session.get("user_id") or "")
    my_name = ""
    for item in state.get("order") or []:
        if item.get("is_player") and str(item.get("user_id") or "") == user_id:
            my_name = str(item.get("name") or "")
            break
    # 玩家操作自己的角色；管理员代打时操作当前行动者（可能是 NPC）。
    focus_name = str(current or "") if can_act else ""
    payload = {
        **state,
        "actor_user_id": actor_user_id,
        "my_combatant": my_name,
        # 当前回合属于自己（或管理员代打）时才能选动作。
        "can_act": can_act,
        "can_advance": can_advance,
        "is_manager": manager and not info.get("archived"),
        "pending_roll": player_roll.active_pending_info(context.room_id),
    }
    if focus_name:
        if combat_data is None:
            combat_data = combat._load_combat(context)
        payload["weapons"] = _weapon_options(combat_data, focus_name, context)
        payload["targets"] = [
            {key: item[key] for key in ("name", "hp", "status", "side") if key in item}
            for item in state.get("order") or []
            if str(item.get("name")) != focus_name
            and str(item.get("status") or "active") not in combat.SKIPPED_STATUS
        ]
    return payload


def _weapon_options(combat_state_data: dict[str, Any] | None, name: str, context: CombatRoomContext) -> list[dict[str, Any]]:
    if not combat_state_data:
        return []
    combatant = combat._resolve_combatant(combat_state_data, name)
    if not combatant:
        return []
    card = combat._player_card(combatant, context)
    rows = combat._weapon_rows(combatant, card)
    options = []
    for row in rows:
        rules = weapon_catalog.weapon_rules(row)
        options.append(
            {
                "name": str(row.get("name") or ""),
                "skill": str(row.get("skill") or ""),
                "damage": str(row.get("damage") or ""),
                "ranged": bool(rules.get("rangeYards") and rules.get("rangeYards") > 0),
            }
        )
    if not any(not row["ranged"] for row in options):
        # 徒手条目按本场战斗的规则集解析（coc7：格斗（斗殴）/1D3）；缺席退中性徒手。
        unarmed = unarmed_weapon(str((combat_state_data or {}).get("ruleset") or ""))
        options.append(
            {
                "name": unarmed["name"],
                "skill": unarmed["skill"],
                "damage": str(unarmed.get("damage") or "1D3"),
                "ranged": False,
            }
        )
    return options


def _prepare_check(
    context: CombatRoomContext,
    action: str,
    payload: dict[str, Any],
    combat_state_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """在掷骰前计算技能值与检定计划；返回 ``{error}`` 或计划信息。"""
    if combat_state_data is None:
        combat_state_data = combat._load_combat(context)
    if not combat_state_data:
        return {"error": "当前没有进行中的战斗"}
    actor = str(payload.get("actor") or "").strip()
    target = str(payload.get("target") or "").strip()
    attacker = combat._resolve_combatant(combat_state_data, actor)
    targetant = combat._resolve_combatant(combat_state_data, target)
    if not attacker:
        return {"error": "当前行动者不在战斗中"}
    if not targetant:
        return {"error": "请选择一个攻击目标"}
    if attacker is targetant:
        return {"error": "攻击者和目标不能是同一个人"}
    if any(attacker.get(k) for k in combat.SKIPPED_STATUS) or attacker.get("status") in combat.SKIPPED_STATUS:
        return {"error": "当前行动者无法行动"}
    if any(targetant.get(k) for k in combat.SKIPPED_STATUS) or targetant.get("status") in combat.SKIPPED_STATUS:
        return {"error": "目标已无法参战，请重新选择"}
    settings = combat._combat_settings(context)
    if settings.major_wound_penalty == "cannot_act" and attacker.get("major_wound"):
        return {"error": "当前行动者身负重伤，按房规无法行动"}
    card = combat._player_card(attacker, context)
    if attacker.get("is_player") and not card:
        return {"error": "行动者没有匹配的角色卡，请先检查参战名单"}
    ruleset_id = str(combat_state_data.get("ruleset") or settings.ruleset_id or "")
    weapon_name = str(payload.get("weapon") or "").strip()
    weapon = combat._find_weapon(attacker, card, weapon_name) if weapon_name else None
    unarmed = unarmed_weapon(ruleset_id)
    if weapon_name and weapon is None and weapon_name != unarmed["name"]:
        return {"error": f"角色卡上没有武器“{weapon_name}”"}
    # An implicit unarmed attack is a ruleset fallback, not a row on the card.
    weapon_ref = weapon.get("name") if weapon else ""
    weapon = weapon or unarmed
    rules = weapon_catalog.weapon_rules(weapon)
    ranged = (rules.get("rangeYards") or 0) > 0
    if action == "shoot":
        if flow_mode("shoot", ruleset_id) != "percentile" or not ranged:
            return {"error": "射击需要当前规则集支持且已装备的远程武器"}
        ammo = attacker.get("ammo") if isinstance(attacker.get("ammo"), dict) else {}
        remaining = ammo.get(weapon_ref, rules.get("ammoCapacity"))
        if isinstance(remaining, int) and remaining <= 0:
            return {"error": "弹药耗尽，请先装填"}
        burst = combat._as_int(payload.get("burst"), 1)
        allowance = int((rules.get("attacks") or {}).get("burst") or 1)
        if burst > 1 and (allowance <= 1 or burst <= 3 and burst > allowance):
            return {"error": f"这把武器每轮最多连发 {allowance} 发"}
    elif flow_mode("attack", ruleset_id) != "d20":
        if ranged:
            return {"error": "远程武器请使用射击"}
        defense = str(payload.get("defense") or "dodge").strip().lower()
        if defense not in {"dodge", "counter", "none"} and not (
                defense == "block" and settings.shield_action == "counter_alias"):
            return {"error": "请选择可用的防御方式"}
        if action == "maneuver" and int(targetant.get("build") or 0) - int(attacker.get("build") or 0) >= 3:
            return {"error": "目标体格比攻击者大至少 3 级，战技无效"}
    # CoC 技能名回退表由规则集提供（D2）：按本场战斗的规则集解析，缺席退空表。
    skill_value, skill_label = combat._resolve_skill_value(
        attacker, card, requested="", skill_key=str(weapon.get("skillKey") or ""),
        specialty_key=str(weapon.get("specialtyKey") or ""),
        names=skill_names("ranged" if ranged else "melee", ruleset_id), default=20 if ranged else 25,
    )
    bonus = combat._dice_count(payload, "bonus_dice", "bonus")
    penalty = combat._dice_count(payload, "penalty_dice", "penalty")
    if bonus and penalty:
        return {"error": "奖励骰与惩罚骰不能同时使用"}
    plan = _plan_percentile(
        check_name=skill_label,
        difficulty="regular",
        target=max(1, min(100, int(skill_value or 1))),
        bonus=bonus,
        penalty=penalty,
    )
    return {
        "plan": plan,
        "skill_value": skill_value,
        "skill_label": skill_label,
        "weapon": weapon,
        "weapon_ref": weapon_ref,
        "attacker": attacker,
        "target": targetant,
        "bonus": bonus,
        "penalty": penalty,
    }


def _action_arguments(payload: dict[str, Any], prepared: dict[str, Any]) -> dict[str, Any]:
    return {
        "attacker": prepared["attacker"].get("name"),
        "target": (prepared.get("target") or {}).get("name"),
        "weapon": prepared["weapon_ref"],
        "defense": str(payload.get("defense") or "dodge"),
        "maneuver": str(payload.get("maneuver") or "").strip(),
        "bonus_dice": prepared["bonus"],
        "penalty_dice": prepared["penalty"],
        "range": payload.get("range"),
        "burst": payload.get("burst") or 1,
        # 客户端可带幂等键；重复提交不会二次扣血或二次消耗行动。
        "request_id": str(payload.get("request_id") or "").strip(),
    }


def _run_utility_action(action: str, payload: dict[str, Any], context: CombatRoomContext) -> dict[str, Any]:
    """不经过玩家掷骰的辅助动作：延迟、脱离、装填、准备武器、施法。"""
    actor = str(payload.get("actor") or "").strip()
    if action == "delay":
        return combat.delay_combatant({}, context)
    if action == "disengage":
        return combat.disengage_combatant({"actor": actor}, context)
    if action == "ready":
        return combat.ready_combatant({"actor": actor}, context)
    if action == "reload":
        return combat.reload_combatant(
            {"actor": actor, "weapon": str(payload.get("weapon") or "").strip()},
            context,
        )
    if not str(payload.get("spell") or "").strip():
        return {"error": "施法需要填写法术名称"}
    return combat.cast_spell(
        {
            "caster": actor,
            "spell": str(payload.get("spell") or "").strip(),
            "cast_time": str(payload.get("cast_time") or "instant"),
            "mp_cost": payload.get("mp_cost") or 0,
            "san_cost": payload.get("san_cost") or 0,
        },
        context,
    )


def _run_action(
    action: str,
    payload: dict[str, Any],
    context: CombatRoomContext,
    combat_state_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if action in UTILITY_ACTIONS:
        return _run_utility_action(action, payload, context)
    if combat_state_data is None:
        combat_state_data = combat._load_combat(context)
    prepared = _prepare_check(context, action, payload, combat_state_data)
    if prepared.get("error"):
        return prepared
    arguments = _action_arguments(payload, prepared)
    if action == "maneuver" and not arguments["maneuver"]:
        return {"error": "战技需要指定效果（例如 disarm / knock_down）"}
    if action != "maneuver":
        arguments["maneuver"] = ""
    tool_name = "combat.shoot" if action == "shoot" else "combat.attack"
    settle = combat.shoot_combatant if action == "shoot" else combat.attack_combatant
    # A keeper rolls NPC actions on the server. Never put hidden skill thresholds on the public table.
    if context.private_combat and not prepared["attacker"].get("is_player"):
        result = settle(arguments, context)
        if result.get("error"):
            return result
        return {"immediate": True, **_state_payload(combat.combat_state({}, context), context.room_info(), context)}

    def settle_current(roll):
        # The socket callback may arrive after a skip, a restart, or a target leaving.
        with room_lock(context.room_dir):
            info = context.room_info()
            if (info.get("archived") or room_kp.is_human_kp_mode(info) != context.private_combat
                    or branch(info) != context.branch
                    or (context.private_combat and context.user_id not in ext.eligible_players(info))):
                return {"error": "房间状态或参战资格已变更"}
            current = combat._load_combat(context)
            if not current or any(current.get(k) != combat_state_data.get(k) for k in ("id", "round", "turn")):
                return {"error": "战斗或回合已变更，请核对当前行动者"}
            if combat._combat_summary_state(current)["current"] != arguments["attacker"]:
                return {"error": "当前行动者已变更"}
            latest = _prepare_check(context, action, payload, current)
            if latest.get("error"):
                return latest
            if latest["plan"] != prepared["plan"] or latest["weapon"] != prepared["weapon"]:
                return {"error": "角色或装备已变更，请重新核对攻击条件"}
            outcome = settle(arguments if roll is None else {**arguments, "attack_roll": roll}, context)
            return public_roll(outcome) if context.private_combat else outcome

    app = current_app._get_current_object()

    def resolver(roll=None):
        try:
            # Timeouts settle on a timer thread without an active HTTP request.
            with app.app_context():
                return settle_current(roll)
        except Exception:
            # Once settlement has begun a retry might apply damage a second time.
            logger.exception("Combat settlement failed for room %s", context.room_id)
            return {"error": "处理战斗行动时发生异常，请先核对战斗记录和当前回合"}

    def face_resolver(faces):
        return resolver(_percentile_from_faces(faces, prepared["bonus"], prepared["penalty"])[0])

    roller_id = session.get("user_id")
    roller_name = str(session.get("username") or "")
    request_id, error = player_roll.create_roll_request(
        context,
        {"check": prepared["plan"].get("check"), **prepared["plan"], "skill": prepared["skill_label"]},
        resolver,
        roller_user_id=roller_id,
        roller_name=roller_name,
        tool_name=tool_name,
        face_resolver=face_resolver,
    )
    if request_id is None:
        if error == "pending":
            return {"error": "房间中已有待投掷的检定，请先完成它"}
        if error:
            return {"error": error}
        state = combat.combat_state({}, context)
        return {"immediate": True, **_state_payload(state, context.room_info(), context)}
    return {
        "request_id": request_id,
        "plan": prepared["plan"],
        "skill_label": prepared["skill_label"],
        "skill_value": prepared["skill_value"],
        "weapon": prepared["weapon"].get("name"),
        "target": (prepared.get("target") or {}).get("name"),
    }


@bp.route("/api/rooms/<room_id>/combat", methods=["GET"])
def get_combat(room_id):
    login_error = _require_login()
    if login_error:
        return login_error
    room_dir, info = _find_room(room_id)
    if not info:
        return error_response("Room not found", 404, "Room not found")
    with room_lock(room_dir):
        from trpg_server.room_ops.storage import _read_room
        info = _read_room(room_dir)
        if room_kp.is_human_kp_mode(info) and _is_manager(info) and not _verified_keeper():
            return _denied(room_id)
        return _get_combat_locked(room_id, room_dir, info)


def _verified_keeper():
    return request.headers.get("X-Book-User") == str(session.get("user_id"))


def _get_combat_locked(room_id, room_dir, info):
    if not _can_access(info):
        return _denied(room_id)
    context = _context(room_dir, room_id)
    combat_data = combat._load_combat(context)
    if not combat_data:
        return success_response({"active": False, "order": [], "log": [], "can_act": False}, "No active combat")
    state = combat._combat_summary_state(combat_data)
    state["log"] = combat_data.get("log") or []
    return success_response(
        _state_payload(state, info, context, combat_data=combat_data), "Combat state loaded"
    )


@bp.route("/api/rooms/<room_id>/combat/action", methods=["POST"])
def post_combat_action(room_id):
    login_error = _require_login()
    if login_error:
        return login_error
    room_dir, info = _find_room(room_id)
    if not info:
        return error_response("Room not found", 404, "Room not found")
    with room_lock(room_dir):
        from trpg_server.room_ops.storage import _read_room
        info = _read_room(room_dir)
        if room_kp.is_human_kp_mode(info) and _is_manager(info) and not _verified_keeper():
            return _denied(room_id)
        if info.get("archived"):
            return error_response("房间已归档", 409, "room_archived")
        return _post_combat_locked(room_id, room_dir, info)


def _post_combat_locked(room_id, room_dir, info):
    if not _can_access(info):
        return _denied(room_id)
    payload = request.get_json(silent=True) or {}
    action = str(payload.get("action") or "").strip().lower()
    if action not in SUPPORTED_ACTIONS:
        return error_response("Unsupported combat action", 400, "Unsupported action")
    context = _context(room_dir, room_id)
    combat_data = combat._load_combat(context)
    if not combat_data:
        return error_response("No active combat", 409, "No active combat")
    state = combat._combat_summary_state(combat_data)
    current = str(state.get("current") or "")
    _, can_act, can_advance = _actions(info, state)
    if action == "end":
        if not _is_manager(info):
            return error_response("Only room managers may end combat", 403, "Forbidden")
        combat.end_combat({"reason": str(payload.get("reason") or "")}, context)
        return success_response({"active": False}, "Combat ended")
    if action == "next":
        if not can_advance:
            return error_response("Not your turn", 403, "Not your turn")
        result = combat.next_turn({}, context)
        updated = combat._load_combat(context)
        return success_response(
            _state_payload(result, info, context, combat_data=updated), "Combat advanced"
        )
    # 攻击类动作：必须是当前行动者本人（管理员可代打）。
    actor = str(payload.get("actor") or current).strip()
    if actor != current:
        return error_response("Not your turn", 409, "Not your turn")
    if not can_act:
        return error_response("Not your turn", 403, "Not your turn")
    result = _run_action(action, {**payload, "actor": actor}, context, combat_data)
    if result.get("error"):
        return error_response(result["error"], 400, "Combat action failed")
    if action in UTILITY_ACTIONS:
        # 辅助动作直接改变回合状态：返回完整面板数据，避免前端先渲染半份状态再轮询。
        updated = combat._load_combat(context)
        if updated:
            return success_response(
                _state_payload(combat._combat_summary_state(updated), info, context, combat_data=updated),
                "Combat action accepted",
            )
    return success_response(result, "Combat action accepted")


def _npc_spec(raw):
    """Explicit, bounded encounter fields. Never treat handbook notes as a public name."""
    if not isinstance(raw, dict):
        raise ext.Refusal("请填写参战 NPC")
    name = ext.text(raw.get("name"), 60)
    hp = raw.get("hp", 10)
    dex = raw.get("dex", 50)
    skills = raw.get("skills") or {}
    if not (type(hp) is int and 1 <= hp <= 999 and type(dex) is int and 0 <= dex <= 999):
        raise ext.Refusal("请核对 NPC 的 HP 和 DEX")
    if not isinstance(skills, dict) or len(skills) > 30 or any(
            not k.strip() or len(k) > 60 or type(v) is not int or not 0 <= v <= 100 for k, v in skills.items()):
        raise ext.Refusal("战斗技能应为 0 到 100 的整数")
    return dict(name=name, is_npc=True, side="enemy", hp=hp, max_hp=hp, dex=dex, skills=skills,
                weapons=weapon_catalog.sanitize_character_weapons(raw.get("weapons"), limit=10))


def keeper_action(directory, info, data):
    """Invoked only by the locked and authenticated keeper book."""
    context = _context(directory, str(info["id"]))
    action = data["action"]
    battle = combat._load_combat(context)
    if action == "combat_start":
        if battle:
            raise ext.Refusal("已有进行中的战斗", 409, "combat_active")
        players = ext.eligible_players(info)
        ids, npcs = data.get("player_ids"), data.get("npcs")
        if (not isinstance(ids, list) or not ids or not isinstance(npcs, list) or not 1 <= len(npcs) <= 30
                or any(str(uid) not in players for uid in ids)):
            raise ext.Refusal("请选择在场调查员与参战 NPC")
        participants = [dict(player_name=players[str(uid)]["username"]) for uid in ids]
        participants.extend(_npc_spec(npc) for npc in npcs)
        result = combat.start_combat(dict(participants=participants), context)
    elif not battle:
        raise ext.Refusal("当前未开战", 409, "combat_inactive")
    elif any(key in data and data[key] != battle.get(key) for key in ("round", "turn", "id")):
        raise ext.Refusal("战斗或回合已变更，请刷新", 409, "combat_changed")
    elif action == "combat_add":
        result = combat.join_combat(dict(participant=_npc_spec(data.get("npc"))), context)
    elif action == "combat_next":
        result = combat.next_turn({}, context)
    elif action == "combat_end":
        result = combat.end_combat({"reason": "守密人结束战斗"}, context)
    elif action == "combat_act":
        actor = combat._combat_summary_state(battle)["current"]
        row = battle["combatants"].get(actor)
        if not row or row.get("is_player") or data.get("actor", actor) != actor:
            raise ext.Refusal("当前不是所选 NPC 的回合", 409, "not_npc_turn")
        move = data.get("move")
        if move in ("attack", "shoot", "maneuver", "delay"):
            result = _run_action(move, {**data, "actor": actor}, context, battle)
        elif move == "skip":
            result = combat.next_turn({}, context)
        elif move == "skip_next":
            row["kp_skip_next"] = True
            combat.save_combat(context, battle)
            result = {}
        else:
            raise ext.Refusal("请选择 NPC 战斗行动")
    else:
        raise ext.Refusal("未知战斗行动")
    if result.get("error"):
        raise ext.Refusal(str(result["error"]))
