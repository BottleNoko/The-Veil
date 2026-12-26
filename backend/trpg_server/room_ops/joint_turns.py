"""Collect public KP actions within one online room, using the socket server's lifetime."""
import re
from threading import Lock
from time import monotonic

from flask import current_app

from trpg_server.room_ops.ai_players import ai_controlled
from trpg_server.security import is_socket_user_online, is_user_in_room

WINDOW = 8
_lock = Lock()
_separate = re.compile(r"秘密|私密|私聊|悄悄|暗中|偷偷|单独|独自|分头|不跟|不一起|不去|不想去|不打算去|不前往|留在|原地|私下")
_move = re.compile(r"(?:前往|赶往|走向|走进|进入|出发去|去到|去|抵达|来到|赶到|回到|(?<![看听找得拿收想遇])到)\s*([^，。！？、；,.!?;\s]+)")
_suffix = re.compile(r"(?:一起|进行|看看|查找|调查|搜索|搜查|搜寻|搜集|寻找|检查|打听|询问|打探|查看|找线索|转转|探查|侦查|接应|观察|望风|警戒|翻找|里面|那边|吧|了|[里去把]$).*")
_follow = re.compile(r"跟随|跟上|跟着|同行|一起|我也去|我也来|带上我|算我一个|我跟|一同|随行")
_local = re.compile(r"搜查|检查|调查|搜索|查看|侦查|翻找|寻找|观察|警戒|掩护|协助|帮忙|搬运|守门|望风")


def classify(text):
    text = text.strip()
    if text.startswith(("/", "【背包】")) or _separate.search(text):
        return None
    move = _move.search(text)
    if not move and _local.search(text):
        move = re.search(r"(?<!现)在\s*([^，。！？、；,.!?;\s]+)", text)
    if move:
        place = _suffix.sub("", move[1].lstrip("了")).strip().removesuffix("里").casefold()
        if place and place not in {"那", "那里", "这", "这里", "哪", "哪里"}:
            return "place:" + place
    if _follow.search(text) and not re.search(r"[?？]|吗|要不要|能不能|可不可以|如果|等会|再跟|不想跟|拒绝", text):
        return "@follow"
    if _local.search(text):
        return "@here"
    return None


def online_players(info, room_id):
    return {str(m["user_id"]) for m in info.get("members", [])
            if m.get("user_id") is not None and m.get("is_active", True)
            and m.get("status") != "removed" and not m.get("is_ai_player")
            and not ai_controlled(m) and (m.get("character_card") or {}).get("name")
            and is_socket_user_online(m["user_id"]) and is_user_in_room(m["user_id"], room_id)}


def _windows(now):
    rooms = current_app.extensions.setdefault("joint_turns", {})
    for key in list(rooms):
        if rooms[key]["end"] + 90 < now:
            del rooms[key]
    return rooms


def enroll(room_id, info, member, message):
    meta = message.get("metadata")
    if (message["type"] != "player" or not isinstance(meta, dict)
            or meta.get("chat_target") != "kp" or meta.get("target_role")
            or info.get("archived") or info.get("ai_kp_enabled") is False):
        return None
    place = classify(message["content"])
    if not place:
        return None
    uid = str(member["user_id"])
    players = online_players(info, room_id)
    if uid not in players or len(players) < 2:
        return None
    with _lock:
        now = monotonic()
        rooms = _windows(now)
        batch = next((w for (rid, _), w in rooms.items() if rid == room_id and now < w["end"]), None)
        if batch is None:
            batch = dict(end=now + WINDOW, actions=[], owners={}, id=message["id"])
            rooms[room_id, batch["id"]] = batch
        batch["actions"].append(dict(id=message["id"], uid=uid, sender=member["username"],
                                     character=member["character_card"]["name"],
                                     content=message["content"], place=place))
        if players <= {a["uid"] for a in batch["actions"]}:
            batch["end"] = now
        return dict(id=batch["id"], ms=round((batch["end"] - now) * 1000))


def group_actions(actions):
    # Resolve explicit followers after collecting destinations, even if they submitted first.
    groups = {}
    for a in actions:
        if a["place"] != "@follow":
            groups.setdefault(a["place"], []).append(a)
    for a in actions:
        if a["place"] != "@follow":
            continue
        targets = {b["place"] for b in actions if b["place"] != "@follow"
                   and (b["sender"] in a["content"] or b["character"] in a["content"])}
        key = next(iter(targets)) if len(targets) == 1 else (
            next(iter(groups)) if len(groups) == 1 else "@follow")
        groups.setdefault(key, []).append(a)
    return groups


def poll(room_id, info, uid, batch_id, message_id, advance):
    with _lock:
        now = monotonic()
        batch = _windows(now).get((room_id, batch_id))
        if not batch or not any(a["id"] == message_id and a["uid"] == str(uid) for a in batch["actions"]):
            return None
        actions = batch["actions"]
        if advance or online_players(info, room_id) <= {a["uid"] for a in actions}:
            batch["end"] = min(now, batch["end"])
        if now < batch["end"]:
            return dict(ms=max(1, round((batch["end"] - now) * 1000)))
        if "groups" not in batch:
            batch["groups"] = group_actions(actions)
        for key, group in batch["groups"].items():
            if any(a["id"] == message_id for a in group):
                # The first connected participant to check after closure runs this group.
                owner = batch["owners"].setdefault(key, message_id)
                return dict(ms=0, actions=group if owner == message_id else [])


def claim_group(room_id, uid, ids):
    """Only the elected sender can act for these exact public messages, once."""
    if not isinstance(ids, list) or not ids:
        return []
    with _lock:
        for (rid, _), batch in _windows(monotonic()).items():
            if rid != room_id:
                continue
            for key, group in batch.get("groups", {}).items():
                owner = batch["owners"].get(key)
                if ([a["id"] for a in group] == ids and key not in batch.setdefault("claimed", set())
                        and any(a["id"] == owner and a["uid"] == str(uid) for a in group)):
                    batch["claimed"].add(key)
                    return list(group)
    return []
