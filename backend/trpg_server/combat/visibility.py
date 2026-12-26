"""Shared player projections for human-run combat HTTP and Socket.IO payloads."""


def player_view(payload):
    # Raw engine logs and last_event contain opposed skill targets, damage math and exact HP.
    out = {k: payload[k] for k in ("room_id", "active", "round", "turn", "current", "ruleset", "surprised")
           if k in payload}
    out["log"] = []
    out["order"] = []
    for item in payload.get("order") or []:
        if not isinstance(item, dict):
            continue
        if item.get("is_player"):
            out["order"].append({k: v for k, v in item.items() if k not in ("poison", "effects", "kp_notes")})
        else:
            out["order"].append({k: item[k] for k in ("name", "is_player", "status", "side") if k in item})
    return out


def public_roll(result):
    """Keep a player's own attack animation without the NPC defence or damage breakdown."""
    if result.get("error"):
        return result
    visible = result.get("visible_message") or {}
    dice = (visible.get("metadata") or {}).get("dice_roll") or {}
    headline = "战斗行动已结算"
    return dict(summary=headline, visible_message=dict(type="dice", content=headline,
                metadata=dict(dice_roll=dice)), roll=result.get("roll"), success=result.get("success"))
