"""Explicit public rulings made from the private keeper view."""
import copy
import time
from uuid import uuid4

from flask import current_app, session

from trpg_server import keeper_extensions as ext, room_clock, room_kp, room_rules
from trpg_server.agents import player_roll
from trpg_server.agents.dice_settings import resolve_dice_settings
from trpg_server.agents.room_state import load_room_state
from trpg_server.agents.tools import dice, inventory, private_intel
from trpg_server.house_rules_store import flat_rules
from trpg_server.room_ops.ai_players import ai_controlled
from trpg_server.room_ops.storage import _read_messages, _read_room, _timestamp, append_message

BAG_WINDOW = 200


def _publish(directory, room_id, message):
    message.update(id=uuid4().hex, sender_id=None, created_at=_timestamp(), time=time.strftime("%H:%M"))
    append_message(directory, message)
    socket = current_app.extensions.get("socketio")
    if socket:
        socket.emit("new_message", {**message, "room_id": str(room_id)}, room=str(room_id))


def _bag_parse(message):
    if (not room_kp.public_dialogue(message) or message.get("type") != "player"
            or not message.get("id") or (message.get("metadata") or {}).get("ooc")):
        return None
    match = inventory.REQUEST.fullmatch(str(message.get("content") or "").strip())
    return match.groupdict() if match else None


def _bindings(info, uid, req):
    people = ext.eligible_players(info)
    return [str(((people.get(key) or {}).get("character_card") or {}).get("id") or "")
            for key in (uid, req["target"])]


def bind_bag(directory, info, message):
    """Remember the actual actor and recipient cards without exposing their IDs in public chat."""
    req = _bag_parse(message)
    if not req:
        return
    binding = _bindings(info, str(message["sender_id"]), req)
    def register(private):
        rows = private.setdefault("bag_bindings", {})
        rows[message["id"]] = binding
        if len(rows) > BAG_WINDOW:
            del rows[next(iter(rows))]
    ext.update(directory, register)


def _key(uid, mid, req):
    return uid + ":" + (req["nonce"] or "keeper:" + mid)


def bag_requests(directory, info, private):
    people = ext.eligible_players(info)
    handled = set(private.get("handled_bag_requests", []))
    receipts = info.get("inventory_receipts", {})
    pending = []
    for msg in reversed(_read_messages(directory)[-BAG_WINDOW:]):
        req = _bag_parse(msg)
        if not req:
            continue
        uid, mid = str(msg.get("sender_id")), str(msg["id"])
        if mid in handled or _key(uid, mid, req) in receipts or uid not in people:
            continue
        pending.append(dict(message_id=mid, user_id=uid, sender=room_rules.member_display_name(people[uid]),
                            content=msg["content"], created=msg.get("created_at"), **req))
    return pending


def settle_bag(directory, info, data):
    mid = ext.text(data.get("message_id"), 100)
    private = load_room_state(directory).get("keeper_extensions", {})
    req = next((row for row in bag_requests(directory, info, private) if row["message_id"] == mid), None)
    if not req:
        raise ext.Refusal("该背包申请已处理或不再有效", 409, "bag_not_pending")
    uid = req["user_id"]
    approved = data["action"] == "bag_approve"
    recipients = [uid]
    after_save = []
    count = int(req["count"])
    label = f'{req["sender"]} · {req["action"]}「{req["name"]}」×{count}'
    if not approved:
        label += " · KP 驳回，背包未变动"
    else:
        binding = private.get("bag_bindings", {}).get(mid)
        cards = _bindings(info, uid, req)
        if (binding and cards != binding) or not cards[0] or (req["target"] and not cards[1]):
            raise ext.Refusal("角色卡或参团状态已变化，请重新申请", 409, "bag_binding_changed")
        try:
            actor, dest, row, key, _ = inventory.inspect_request(info, uid, req, human_keeper=True)
        except ValueError as exc:
            raise ext.Refusal(str(exc), 409, "bag_conflict") from exc
        if req["action"] == "使用":
            label += " · KP 批准，数量不变"
        else:
            original = copy.deepcopy(row)
            name = str(original["name"]).strip()
            if " ".join(name.split())[:60] != name:
                raise ext.Refusal("请先规范物品名称再申请转交或消耗")
            options = dict(name=name, quantity=count, kind="weapon" if key == "weapons" else "item",
                           actor=session.get("username"), actor_id=session["user_id"],
                           reason=label, source="kp_inventory", after_save=after_save)
            removed = room_rules.remove_item(directory, info, actor, **options)
            if removed["quantity"] != count:
                raise ext.Refusal("剩余数量不足", 409, "bag_conflict")
            if dest:
                room_rules.add_item(directory, info, dest, transfer_fields=original, **options)
                recipients.append(str(dest["user_id"]))
                label += " → " + room_rules.member_display_name(dest)
            label += " · KP 批准，已结算"
    if data.get("reason"):
        label += " · " + ext.text(data["reason"], 200)
    # One atomic info.json replace covers both cards and the durable idempotency receipt.
    # A crash before updating the state index cannot charge the inventory twice.
    info.setdefault("inventory_receipts", {})[_key(uid, mid, req)] = label
    room_rules.save_room_info(directory, info)

    def mark(private):
        private.setdefault("handled_bag_requests", []).append(mid)
        private.get("bag_bindings", {}).pop(mid, None)
    ext.update(directory, mark)
    for log in after_save:
        log()
    _publish(directory, info["id"], dict(type="kp", sender_name="KP", avatar="", content=label,
                                         metadata=dict(kp_speak_mode="narrator", bag_request=mid)))
    return recipients


def request_check(directory, info, data):
    """Open the existing non-blocking table. One explicit request commits one public card."""
    uid = str(data.get("user_id") or "")
    member = ext.eligible_players(info).get(uid)
    if not member or ai_controlled(member):
        raise ext.Refusal("请点名一位在场且由本人控制的调查员")
    if room_rules.resolve_rule_id(info) != "coc7":
        raise ext.Refusal("点名百分骰仅支持 CoC7")
    skill = ext.text(data.get("skill"), 100)
    difficulty = data.get("difficulty", "regular")
    bonus = data.get("bonus_dice", 0)
    if difficulty not in ("regular", "hard", "extreme") or type(bonus) is not int or not -2 <= bonus <= 2:
        raise ext.Refusal("请核对检定难度与奖惩骰数")
    reason = ext.text(data["reason"], 200) if data.get("reason") else ""
    name = room_rules.member_display_name(member)
    room_id = str(info["id"])
    config = current_app.config.get("CONFIG_DIR")
    context = room_rules.RoomRuleContext(directory, info, room_id=room_id, config_dir=config, user_id=uid)
    settings = resolve_dice_settings(config, flat_rules(info))
    # A manual ruling is single-use. To retry, the keeper issues another explicit request.
    context.tool_state = dict(dice_reroll_mode="off", player_dice_roll_timeout=settings["timeout"])
    args = dict(player_name=name, name=skill, difficulty=difficulty, bonus_dice=max(0, bonus),
                penalty_dice=max(0, -bonus))
    plan = dice._room_check_plan(args, context, member, info)
    if reason:
        plan["check"]["reason"] = reason
    app = current_app._get_current_object()
    issuer = session["user_id"]
    epoch = private_intel.branch(info)
    card = private_intel.bindings(info)[uid]

    def resolve(faces=None):
        # The timeout resolver may run outside a Flask request. Do not capture a session proxy.
        with app.app_context(), room_clock.room_lock(directory):
            live = _read_room(directory)
            target = ext.eligible_players(live).get(uid)
            if (live.get("archived") or not room_kp.is_human_kp_mode(live)
                    or not room_kp.is_room_kp(live, issuer) or private_intel.branch(live) != epoch
                    or not target or ai_controlled(target) or private_intel.bindings(live).get(uid) != card):
                return {"error": "主持、房间分支或调查员已变化，本次点名已失效"}
            # Use the skill and difficulty shown on the table, never a substituted client value.
            result = dice.roll_room_check(args, context, faces=faces, member=member, room_info=info)
            if result.get("error"):
                return result
            dice._with_check_reason(result, plan)
            message = result["visible_message"]
            message["metadata"]["dice_roll"].update(player_roll=True, request_id=request_id)
            room_rules.record_growth_mark_for_check(directory, live, target, result)
            _publish(directory, room_id, message)
            return result

    request_id, error = player_roll.create_roll_request(
        context, plan, resolve, roller_user_id=uid, roller_name=name, tool_name="keeper.check",
        face_resolver=dice._check_face_resolver(plan, resolve) if settings["physics_results"] else None)
    if error:
        raise ext.Refusal("房间内已有待投掷的检定，请先完成", 409, "roll_pending")
    return dict(request_id=request_id)
