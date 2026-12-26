"""Resolve a single handbook request. The model can decide, never choose the payer or rewrite the request."""
import copy
import re
import time
from uuid import uuid4

from trpg_server import room_rules as rules
from trpg_server.agents.tools.base import AgentTool
from trpg_server.room_access import find_active_member
from trpg_server.room_clock import room_lock

REQUEST = re.compile(
    r"【背包】(?P<action>使用|消耗|转交)(?P<kind>物品|武器)「(?P<name>[^「」\r\n]{1,100})」×(?P<count>[1-9]\d{0,2})"
    r"(?: 给「(?P<recipient>[^「」\r\n]{1,100})」#(?P<target>[0-9]{1,20}|ai-player:[a-f0-9]{32}))?"
    r"(?:〔(?P<nonce>[a-f0-9]{12})〕)?(?:[，。 ](?P<purpose>[^\r\n]{1,200}))?"
)


def participant(info, uid):
    member = find_active_member(info, uid)
    if not member or not (member.get("character_card") or {}).get("id"):
        raise ValueError("参与者需要在房间内绑定角色卡")
    return member


def row_for(card, key, name):
    found = [r for r in card.get(key) or [] if isinstance(r, dict)
             and str(r.get("name") or "").strip().casefold() == name.casefold()]
    if len(found) > 1:
        raise ValueError("背包中有多个同名条目，请先区分名称")
    return found[0] if found else None


def inspect_request(info, uid, req, *, human_keeper=False):
    from trpg_server.room_ops.ai_players import control_mode_of
    if info.get("archived") or (not human_keeper and info.get("ai_kp_enabled") is False):
        raise ValueError("房间当前不支持 AI 裁定")
    actor = participant(info, uid)
    if control_mode_of(actor) == "ai":
        raise ValueError("请先收回角色控制权")
    card = actor["character_card"]
    name, action, count = req["name"], req["action"], int(req["count"])
    weapon = req["kind"] == "武器"
    key = "weapons" if weapon else "equipment"
    if (action == "转交") != bool(req["target"]) or (weapon and (count != 1 or action == "消耗")):
        raise ValueError("道具操作或数量不正确")
    row = row_for(card, key, name)
    if row is None:
        raise ValueError("角色未持有该道具")
    qty = 1 if weapon else int(row.get("quantity", 1))
    if qty < count:
        raise ValueError("剩余数量不足")
    dest = None
    if action == "转交":
        dest = participant(info, req["target"])
        other = dest["character_card"]
        if other["id"] == card["id"] or actor is dest:
            raise ValueError("不能转交给自己")
        if rules.member_display_name(dest) != req["recipient"]:
            raise ValueError("接收人已变更，请重新选择")
        existing = row_for(other, key, name)
        if existing is not None:
            if weapon or int(existing.get("quantity", 1)) + count > 999:
                raise ValueError("对方已有同名武器或物品数量会超限")
            if any(str(existing.get(k) or "") != str(row.get(k) or "") for k in ("weight","volume","notes")):
                raise ValueError("同名物品属性不同，无法直接合并")
    return actor, dest, row, key, qty


def prepare(context, turn_id=""):
    match = REQUEST.fullmatch(str(context.request_content or "").strip())
    if not match or context.agent_id != "kp" or not context.room_dir:
        return None
    req = match.groupdict()
    req["nonce"] = req["nonce"] or turn_id
    if not req["nonce"] or len(req["nonce"]) > 128:
        raise ValueError("缺少回合编号，请从手册提交。")
    actor, dest, row, _, _ = inspect_request(context.room_info(), context.user_id, req)
    req.update(owner=actor["character_card"]["id"], receiver=dest["character_card"]["id"] if dest else None,
               original=copy.deepcopy(row))
    context.tool_state["inventory_request"] = req
    return req


def record(member, req, change, fields, quantity, reason):
    state = member.setdefault("character_state", {})
    kind = "weapon" if req["kind"] == "武器" else "item"
    rid = "item-" + uuid4().hex
    rules._append_record(state, "item_changes", dict(
        id=rid, ts=time.strftime("%Y-%m-%d %H:%M:%S"), type="item", kind=kind,
        target=req["name"], change=change, amount=quantity, reason=reason,
        source="kp_inventory", created_by="AI KP", persisted=False))
    rules._add_pending_change(state, dict(
        type=kind if change == "收到" else kind+"_remove", name=req["name"],
        amount=quantity, fields=fields, note=fields.get("notes",""), source="kp_inventory",
        reason=reason, record_id=rid))


def settle(ctx, req, approved):
    with room_lock(ctx.room_dir):
        info = rules.load_room_info(ctx.room_dir)
        receipts = info.setdefault("inventory_receipts", {})
        token = str(ctx.user_id) + ":" + req["nonce"]
        if token in receipts:
            return "已处理，未重复执行 · " + receipts[token]
        actor, dest, row, key, qty = inspect_request(info, ctx.user_id, req)
        if (actor["character_card"]["id"] != req["owner"] or row != req["original"]
                or (dest and dest["character_card"]["id"] != req["receiver"])):
            raise ValueError("角色卡或库存已变化，请重新申请")
        action, count = req["action"], int(req["count"])
        summary = f'{action}「{req["name"]}」×{count}'
        if dest:
            summary += " → " + rules.member_display_name(dest)
        if not approved:
            summary += " · KP 未批准，背包未变动"
        elif action == "使用":
            summary += " · 已使用，数量不变"
        else:
            moved = copy.deepcopy(row)
            if key == "equipment":
                moved["quantity"] = count
            if count == qty:
                actor["character_card"][key].remove(row)
            else:
                row["quantity"] = qty-count
            record(actor, req, action, moved, count, summary)
            if dest:
                card = dest["character_card"]
                stack = row_for(card, key, req["name"])
                if stack is None:
                    card.setdefault(key, []).append(moved)
                else:
                    stack["quantity"] = int(stack.get("quantity", 1)) + count
                record(dest, req, "收到", moved, count, "来自"+rules.member_display_name(actor))
            summary += f" · 剩余 {qty-count}"
        receipts[token] = summary
        rules.save_room_info(ctx.room_dir, info)
        rules._log(ctx.room_dir, info, summary, actor="AI KP", actor_id=ctx.user_id,
                   source="kp_inventory", target=rules.member_display_name(actor))
        return summary


def decide(arguments, context):
    req = context.tool_state.get("inventory_request")
    if context.agent_id != "kp" or not req or type(arguments.get("approve")) is not bool:
        return {"error":"仅 KP 可裁定本轮背包申请"}
    if context.tool_state.get("inventory_result"):
        return {"ok":True, "summary":context.tool_state["inventory_result"]}
    try:
        summary = settle(context, req, arguments["approve"])
    except (ValueError, TypeError, rules.RuleOperationError) as exc:
        context.tool_state["inventory_error"] = str(exc)
        return {"error": str(exc)}
    context.tool_state["inventory_result"] = summary
    return {"ok":True, "summary":summary}


INVENTORY_TOOL = AgentTool(
    name="character.resolve_inventory",
    description="KP 裁定当前背包申请。批准填 true，拒绝填 false。仅执行原申请一次。使用不扣数量，消耗扣减，转交同步双方背包。",
    parameters={"type":"object","properties":{"approve":{"type":"boolean"}},"required":["approve"]},
    handler=decide,
)
