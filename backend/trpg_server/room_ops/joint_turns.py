"""Collect public KP actions within one online room, using the socket server's lifetime."""
import re
from threading import Lock
from time import monotonic
from uuid import uuid4

from flask import current_app

from trpg_server import room_interlude
from trpg_server.room_ops import reading, teams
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
    players = {str(m["user_id"]) for m in info.get("members", [])
               if m.get("user_id") is not None and teams.eligible(m)
               and is_socket_user_online(m["user_id"]) and is_user_in_room(m["user_id"], room_id)}
    return teams.exclude_spectators(players)


def _windows(now):
    rooms = current_app.extensions.setdefault("joint_turns", {})
    for key in list(rooms):
        if rooms[key]["end"] + 90 < now:
            del rooms[key]
    return rooms


def notify_readers(room_id):
    # Only send an invalidation. Readiness and even the names in another scene
    # are not public room events.
    socket = current_app.extensions.get("socketio")
    if socket:
        try:
            socket.emit("reading_changed", {"room_id": room_id}, room=room_id)
        except Exception:
            current_app.logger.exception("Could not signal reading change")


def close_windows(room_id):
    """Cancel even pending actions on a change of host."""
    with _lock:
        windows = _windows(monotonic())
        for key in list(windows):
            if str(key[0]) == str(room_id):
                del windows[key]


def _branch(info):
    return info.get("scenario_id"), info.get("dialogue_epoch"), info.get("kp_control")


def _cards(info):
    return {str(m.get("user_id")): (str(card.get("id") or ""), str(card["name"]).strip())
            for m in info.get("members", []) if (card := m.get("character_card")) and card.get("name")}


def change_team(directory, info, uid):
    """Under the room lock, transfer only this reader, never their pending action."""
    room_id = str(info["id"])
    online = online_players(info, room_id)
    group = next((g for g in reading.scene_groups(directory, info, online) if uid in g), set())
    with _lock:
        now = monotonic()
        batches = [w for (rid, _), w in _windows(now).items()
                   if rid == room_id and now < w["end"] and w["branch"] == _branch(info)]
        if any(a["uid"] == uid for w in batches for a in w["actions"]):
            return False
        for w in batches:
            if uid in w["peers"]:
                w["peers"].discard(uid)
                if "readers" in w:
                    w["readers"].pop(uid, None)
                    w["ready"].discard(uid)
                _waiting(w, info, online, now)
            elif group & w["peers"]:
                w["peers"].add(uid)
                if "readers" in w:
                    w["readers"][uid] = _cards(info)[uid]
        return True


def begin_reading(directory, info, speaker, content, *, opening=False, discovery=False):
    """A committed public reply starts at most one timed round per affected scene."""
    if (info.get("archived") or info.get("ai_kp_enabled") is False
            or room_interlude.is_active(info) or reading.pace(info) == "off"):
        return
    rid = str(info["id"])
    players = online_players(info, rid)
    if len(players) < 2:
        return
    groups = reading.scene_groups(directory, info, players)
    seconds = reading.duration(content, opening=opening, discovery=discovery,
                               relaxed=reading.pace(info) == "relaxed")
    cards = _cards(info)
    changed = False
    with _lock:
        now = monotonic()
        rooms = _windows(now)
        for group in groups:
            if len(group) < 2 or not (opening or str(speaker) in group or
                                     (str(speaker) not in cards and group == players)):
                continue
            roster = {uid: card for uid, card in cards.items() if uid in group}
            # Concurrent replies for this scene share the remaining wait. Never
            # abandon a submitted declaration or reset a requested extension.
            batch = next((w for (r, _), w in rooms.items() if r == rid and now < w["end"]
                          and w.get("readers") == roster and w["branch"] == _branch(info)), None)
            if batch:
                batch["end"] = max(batch["end"], now + seconds)
                batch["ready"] = {a["uid"] for a in batch["actions"]}
            else:
                for (r, _), previous in rooms.items():
                    if r == rid and group.intersection(previous.get("peers", ())):
                        previous["end"] = min(previous["end"], now)
                token = uuid4().hex
                team = next(teams.label(m) for m in info["members"] if str(m.get("user_id")) in group)
                rooms[rid, token] = dict(id=token, branch=_branch(info), end=now + seconds, team=team,
                                         readers=roster, peers=group, ready=set(), extended=False,
                                         actions=[], owners={})
            changed = True
    if changed:
        notify_readers(rid)


def _waiting(batch, info, online, now):
    """Caller holds the batch lock. Closed rounds cannot reopen on reconnect."""
    if info.get("kp_control") == "human_assisted":
        batch["end"] = now
    if now >= batch["end"]:
        return set()
    present = batch["peers"] & online
    if "readers" in batch:
        cards = _cards(info)
        present = {uid for uid in present if cards.get(uid) == batch["readers"][uid]}
        done = (len(present) < 2 or present <= batch["ready"] or reading.pace(info) == "off"
                or room_interlude.is_active(info))
    else:
        done = present <= {a["uid"] for a in batch["actions"]}
    if done or batch["branch"] != _branch(info):
        batch["end"] = now
        return set()
    return present


def reading_status(room_id, info, user_id, *, token=None, action=None):
    uid = str(user_id)
    with _lock:
        if not any(r == room_id and uid in w.get("readers", {}) and w["end"] > monotonic()
                   for (r, _), w in _windows(monotonic()).items()):
            return None if action else {"active": False}
    online = online_players(info, room_id)
    with _lock:
        now = monotonic()
        for (rid, _), batch in _windows(now).items():
            if rid != room_id or uid not in batch.get("readers", {}):
                continue
            present = _waiting(batch, info, online, now)
            if uid not in present:
                continue
            if action:
                if token != batch["id"]:
                    return None
                if action == "ready":
                    batch["ready"].add(uid)
                elif action == "extend" and not batch["extended"] and uid not in batch["ready"]:
                    batch["extended"] = True
                    batch["end"] += 15
                if not _waiting(batch, info, online, now):
                    return {"active": False}
            return dict(active=True, id=batch["id"], team=batch["team"],
                        ms=max(1, round((batch["end"] - now) * 1000)),
                        ready=uid in batch["ready"], extended=batch["extended"],
                        submitted=any(a["uid"] == uid for a in batch["actions"]),
                        members=[dict(name=card[1], ready=key in batch["ready"], self=key == uid)
                                 for key, card in batch["readers"].items() if key in present])
    return None if action else {"active": False}


def enroll(room_id, info, member, message, directory=None):
    meta = message.get("metadata")
    if (info.get("kp_control") == "human_assisted" or message["type"] != "player" or not isinstance(meta, dict)
            or meta.get("chat_target") != "kp" or meta.get("target_role") or meta.get("prop_id")
            or meta.get("private") or meta.get("revealed_to")
            or message["content"].strip().startswith("/")
            or info.get("archived") or room_interlude.is_active(info) or info.get("ai_kp_enabled") is False):
        return None
    place = classify(message["content"])
    uid = str(member["user_id"])
    players = online_players(info, room_id)
    if uid not in players or len(players) < 2 or teams.label(member) == teams.SOLO:
        return None
    # Named teams can coordinate ordinary questions as well as travel, even
    # before the first KP reply. An explicit solo declaration stays separate.
    separate = _separate.search(message["content"]) or message["content"].startswith("【背包】")
    if not place and not separate and member.get("team_name") and reading.pace(info) != "off":
        place = "@here"
    # Outside reading time retain the existing eight-second collection.
    # Split parties must never inherit each other's destination or follower.
    peers = players
    if directory and place:
        peers = next((g for g in reading.scene_groups(directory, info, players) if uid in g), set())
    with _lock:
        now = monotonic()
        rooms = _windows(now)
        batch = next((w for (rid, _), w in rooms.items() if rid == room_id and w.get("team") == teams.label(member)
                      and uid in w.get("readers", {}) and uid in _waiting(w, info, players, now)), None)
        if batch:
            batch["ready"].add(uid)
            if not place:
                place = "solo:" + uid if separate else "@here"
        else:
            if not place or len(peers) < 2:
                return None
            batch = next((w for (rid, _), w in rooms.items() if rid == room_id and now < w["end"]
                          and "readers" not in w and w["peers"] == peers and w["branch"] == _branch(info)), None)
        if batch is None:
            batch = dict(end=now + WINDOW, actions=[], owners={}, id=message["id"],
                         branch=_branch(info), peers=peers)
            rooms[room_id, batch["id"]] = batch
        batch["actions"].append(dict(id=message["id"], uid=uid, sender=member["username"],
                                     character=member["character_card"]["name"],
                                     content=message["content"], place=place))
        _waiting(batch, info, players, now)
        result = dict(id=batch["id"], ms=round((batch["end"] - now) * 1000), reading="readers" in batch)
    # The message is public, but only eligible teammates should see the prompt.
    socket = current_app.extensions.get("socketio")
    if socket and not result["reading"] and result["ms"] > 0:
        try:
            for peer in peers - {uid}:
                socket.emit("joint_collecting", dict(room_id=room_id, ms=result["ms"],
                            sender=member["character_card"]["name"]), room="user:" + peer)
        except Exception:
            current_app.logger.exception("Could not deliver action prompt")
    return result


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
        if not targets:
            targets = {k for k in groups if k != "@follow" and not k.startswith("solo:")}
        key = next(iter(targets)) if len(targets) == 1 else "@follow"
        if key.startswith("solo:"):
            key = "@follow"
        groups.setdefault(key, []).append(a)
    return groups


def _settle_groups(directory, info, actions):
    # Another KP reply can split the party during the wait. Recheck once at
    # settlement, outside the shared lock, before resolving any "follow" action.
    actors = {a["uid"] for a in actions}
    if len(actors) < 2:
        return group_actions(actions)
    positions = {uid: index for index, group in enumerate(reading.scene_groups(directory, info, actors))
                 for uid in group}
    buckets = {}
    for action in actions:
        uid = action["uid"]
        buckets.setdefault(positions.get(uid, uid), []).append(action)
    return {group[0]["id"]: group for bucket in buckets.values() for group in group_actions(bucket).values()}


def poll(room_id, info, uid, batch_id, message_id, advance, directory):
    online = online_players(info, room_id)
    with _lock:
        now = monotonic()
        batch = _windows(now).get((room_id, batch_id))
        if (not batch or batch["branch"] != _branch(info)
                or not any(a["id"] == message_id and a["uid"] == str(uid) for a in batch["actions"])):
            return None
        actions = batch["actions"]
        _waiting(batch, info, online, now)
        if advance and "readers" not in batch:
            batch["end"] = min(now, batch["end"])
        if now < batch["end"]:
            return dict(ms=max(1, round((batch["end"] - now) * 1000)))
        groups = batch.get("groups")
    if groups is None:
        groups = _settle_groups(directory, info, actions)
    with _lock:
        batch.setdefault("groups", groups)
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
