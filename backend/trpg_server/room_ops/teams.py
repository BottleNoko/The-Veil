"""Room-local coordination only. Team membership never grants visibility or movement."""
import re
import unicodedata
from contextlib import closing

from trpg_server.room_ops.ai_players import ai_controlled

DEFAULT = "默认队"
SOLO = "单独行动"


def eligible(member):
    return bool(member and not member.get("kp_seat") and not member.get("kp_suspended")
                and member.get("is_active", True) and member.get("status") in (None, "", "active")
                and not member.get("is_ai_player") and not ai_controlled(member)
                and not member.get("is_spectator") and member.get("room_role") not in ("spectator", "observer")
                and str((member.get("character_card") or {}).get("name") or "").strip())


def label(member):
    return (member or {}).get("team_name") or DEFAULT


def choose(info, data):
    if not isinstance(data, dict) or set(data) - {"action", "name"}:
        raise ValueError("只能调整自己的编队。")
    action = data.get("action")
    if action == "leave":
        return DEFAULT
    if action == "solo":
        return SOLO
    name = data.get("name")
    if action not in ("create", "join") or not isinstance(name, str):
        raise ValueError("请选择编队或新建一队。")
    name = unicodedata.normalize("NFKC", name).strip()
    if name in (SOLO, DEFAULT) or not re.fullmatch(r"[\w][\w ·-]{0,11}", name):
        raise ValueError("请取一个 1 到 12 字的队名，使用汉字、字母或数字。")
    # Teams are the names currently in use. Leaving the last seat needs no cleanup.
    existing = {label(m).casefold(): label(m) for m in info.get("members", []) if eligible(m)}
    if action == "create":
        if name.casefold() in existing:
            raise ValueError("已有这个队名，请直接加入。")
        return name
    if name.casefold() not in existing:
        raise ValueError("该队已解散，请重新选择。")
    return existing[name.casefold()]


def mark_message(meta, info, member):
    meta.pop("team_name", None)
    if eligible(member) and any(m.get("team_name") and eligible(m) for m in info.get("members", [])):
        meta["team_name"] = label(member)


def exclude_spectators(players):
    from flask import current_app, has_app_context
    # A platform spectator can still have a card from before a role change.
    if players and has_app_context() and current_app.config.get("INVITE_ONLY"):
        from trpg_server.security import get_user_manager
        with closing(get_user_manager().db.connect()) as db:
            rows = db.execute("SELECT a.user_id FROM table_access a JOIN users u ON u.id=a.user_id "
                              "WHERE a.access='SPECTATOR' AND u.role='USER' "
                              "AND a.user_id IN (" + ",".join("?" for _ in players) + ")", tuple(players))
            players.difference_update(str(row[0]) for row in rows)
    return players
