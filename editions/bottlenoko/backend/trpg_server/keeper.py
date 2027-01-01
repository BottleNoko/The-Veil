"""Live keeper projections. Never serialize these to an investigator's personal book."""
from datetime import datetime
import re
import secrets
from uuid import uuid4

from flask import current_app, session

from trpg_server import check_service, keeper_table, keeper_extensions, room_clock, room_interlude, room_kp, room_rules
from trpg_server.agents import scene_travel
from trpg_server.agents.narrative import ledger, state_store
from trpg_server.agents.room_state import load_room_state, mutate_room_state
from trpg_server.agents.tools import private_intel
from trpg_server.props import store
from trpg_server.room_ops.access import _is_member_online
from trpg_server.room_ops.ai_players import ai_controlled
from trpg_server.room_ops.storage import _get_scenarios_dir, _timestamp, _write_room, append_message
from trpg_server.room_time_commands import _settle_after_time_change
from trpg_server.scenario_store import iter_scenario_trigger_catalog, load_scenario_by_id


def npc_roll(data):
    """Private scratch roll. No state mutation, public dice card or notification."""
    rate = data.get("rate")
    if type(rate) is not int or not 0 <= rate <= 100:
        raise ValueError("技能值须为 0 到 100 的整数")
    roll = secrets.randbelow(100) + 1
    if roll == 1:
        grade = "大成功"
    elif roll == 100 or (rate < 50 and roll >= 96):
        grade = "大失败"
    elif roll <= rate // 5:
        grade = "极难成功"
    elif roll <= rate // 2:
        grade = "困难成功"
    else:
        grade = "常规成功" if roll <= rate else "失败"
    result = dict(roll=roll, rate=rate, grade=grade)
    return _expression(data.get("damage"), result)


def kp_dice(data):
    expr = data.get("expr")
    bonus = data.get("bonus_dice", 0)
    if type(bonus) is not int or not -2 <= bonus <= 2:
        raise ValueError("奖惩骰须为 -2 到 2")
    if isinstance(expr, str) and expr.strip().upper() == "1D100" and "bonus_dice" in data:
        unit = secrets.randbelow(10)
        tens = [secrets.randbelow(10) * 10 for _ in range(abs(bonus) + 1)]
        candidates = [v + unit or 100 for v in tens]
        return dict(unit=unit, tens=tens, candidates=candidates, total=(min if bonus >= 0 else max)(candidates))
    if bonus:
        raise ValueError("奖惩骰仅适用于百分骰")
    result = _expression(expr, {}).get("damage")
    if not result:
        raise ValueError("请核对骰式，最多十项，每项 1–100 枚 2–1000 面骰或六位以内整数")
    return result


def _expression(raw, result):
    if not isinstance(raw, str) or len(raw) > 128:
        return result
    expr = raw.upper().replace("−", "-").replace(" ", "")
    term = r"(?:[0-9]{1,3}D[0-9]{1,4}|[0-9]{1,6})"
    if not re.fullmatch(rf"[+-]?{term}(?:[+-]{term}){{0,9}}", expr):
        return result
    parts = []
    for sign, token in re.findall(rf"([+-]?)({term})", expr):
        if "D" in token:
            count, sides = map(int, token.split("D"))
            if not (1 <= count <= 100 and 2 <= sides <= 1000):
                return result
            faces = [secrets.randbelow(sides) + 1 for _ in range(count)]
        else:
            faces = [int(token)]
        parts.append(dict(term=sign + token, faces=faces, value=sum(faces) * (-1 if sign == "-" else 1)))
    result["damage"] = dict(expression=expr, parts=parts, total=sum(p["value"] for p in parts))
    return result


def players(info):
    return keeper_extensions.eligible_players(info)


def _scope(info, member):
    return private_intel.book_scope(member, str(info["id"]), info,
                                    str(member["character_card"].get("id") or ""))


def _objects(runtime):
    if runtime:
        for node in runtime.bundle.nodes:
            for obj in node.objects:
                yield dict(obj, scene=node.id, key=f'{node.id}/{obj.get("id")}')


def _contacts(info):
    """Project just the last checkpoint for this scenario and epoch."""
    from trpg_server.routes.chat_helpers import _load_history
    _, history = _load_history(None, room_id=info["id"], agent_id="kp")
    point = next((row["dialogue_state"] for row in reversed(history)
                  if isinstance(row, dict) and isinstance(row.get("dialogue_state"), dict)), {})
    if point.get("epoch") != info.get("dialogue_epoch") or point.get("scenario") != str(info.get("scenario_id") or ""):
        return [], []
    sightings = []
    for uid, member in players(info).items():
        contact = (point.get("sightings") or {}).get(uid) or {}
        card = member["character_card"]
        if str(contact.get("card")) == str(card.get("id") or card["name"]):
            sightings.extend(dict(row, investigator=card["name"]) for row in contact.get("rows", []))
    book = point.get("witnesses") or {}
    rows = book.get("rows", []) if book.get("branch") == private_intel.branch(info) else []
    return sightings, rows


def snapshot(directory, info, runtime, db, personal_status):
    from trpg_server import keeper_ambience, keeper_guide
    from trpg_server.routes.room_narrative import _poi_index_payload
    from trpg_server.agents.kp_interactions import _speaker_key

    state = load_room_state(directory)
    story = runtime.narrative if runtime else state_store.load_narrative_state(directory)
    nodes = [node.to_dict() for node in runtime.bundle.nodes] if runtime else []
    npcs = [n for n in nodes if n["kind"] == "npc"] + list(state.get("keeper_npcs", {}).values())
    sightings, witnesses = _contacts(info)
    for npc in npcs:
        key = npc["id"]
        npc["sightings"] = [s for s in sightings if s.get("key") == key]
        npc["witnesses"] = [r for r in witnesses if r.get("npc") in (key, _speaker_key(npc, None))]
        npc["state"] = story.get("npc_state", {}).get(key, {})
        npc["plan"] = story.get("world_plans", {}).get(key)
        npc["default_location"] = npc.get("parent")
    people = []
    positions = scene_travel.party_keys(info, story)
    known = story.get("pc_known_clues", {})
    recipients = {}
    holder_names = {}
    for actor, ids in known.items():
        for cid in ids:
            recipients.setdefault(cid, []).append(actor)
    for uid, member in players(info).items():
        card = member["character_card"]
        personal = personal_status(directory, str(info["id"]), member, str(card.get("id") or ""))
        keys = {uid, str(card.get("id")), card["name"], positions.get(uid)}
        holder_names.update({str(k): card["name"] for k in keys if k is not None})
        people.append(dict(**keeper_table.projection(member), user_id=uid, username=member.get("username"), card=card,
                           state=member.get("character_state") or {}, personal=personal,
                           team=member.get("team_name"), online=_is_member_online(member, info["id"]),
                           controlled=ai_controlled(member),
                           location=story["party_locations"].get(positions.get(uid), story.get("location")),
                           clues=[cid for cid in story["revealed_clues"]
                                  if cid not in recipients or keys.intersection(recipients[cid])],
                           intel=private_intel.inbox(db, _scope(info, member))))
    scenario = {}
    if info.get("scenario_id"):
        _, scenario = load_scenario_by_id(_get_scenarios_dir(), info["scenario_id"], info.get("scenario_version"))
    world = {k:story.get(k) for k in ("location", "party_locations", "node_status", "clocks", "flags",
                                         "revealed_clues", "pc_known_clues", "keeper_objects")}
    world.update(graph=bool(runtime), memo=state.get("keeper_memo", ""),
                 room_clock=room_clock.read_clock(info), clock_enabled=room_clock.is_enabled(info),
                 nodes=[n for n in nodes if n["kind"] in ("act", "area", "location", "ending")],
                 exits=runtime.exits(include_hidden=True) if runtime else [],
                 pois=_poi_index_payload(runtime, True) if runtime else [],
                 triggers=runtime.list_available_triggers() if runtime else {})
    assets = dict(clues=[dict(n, links=keeper_table.locations(runtime, n), recipients=recipients.get(n["id"], [])) for n in nodes if n["kind"] == "clue"],
                  objects=list(_objects(runtime)), props=store.list_index(directory),
                  materials=iter_scenario_trigger_catalog(scenario or {}))
    extensions = keeper_extensions.snapshot(directory, info, db, state)
    extensions["ambience"] = keeper_ambience.snapshot(directory, info, state, runtime)
    extensions["guide"] = keeper_guide.snapshot(directory, info, state, story, nodes,
                                                scenario or {}, runtime, assets["materials"])
    guide = extensions["guide"]
    if not world["location"]:
        initial = guide["scene"]["id"] or (runtime.location_id if runtime else None)
        if initial:
            world.update(location=initial, location_inferred=True)
    for ending in guide["endings"]:
        for check in ending["checks"]:
            if "holders" in check:
                holders = check.pop("holders")
                check["holder"] = "、".join(dict.fromkeys(holder_names.get(uid, "其他调查员")
                                                      for uid in holders)) or "全队已知"
    audience_count = sum(1 for m in info["members"] if room_kp.is_active_member(m))
    options = keeper_table.resolve_options(info)
    return dict(ruleset=room_rules.resolve_rule_id(info), audience_count=audience_count,
                mental_enabled=options.sanity_state, bout_enabled=options.sanity_state and options.sanity_bout,
                npcs=npcs, world=world, assets=assets, players=people, extensions=extensions,
                primary=room_kp.is_primary_kp(info, session["user_id"]))


def deliver(info, member, data, db):
    keeper_table.check_branch(info, data)
    scope = _scope(info, member)
    if data.get("recipient_card") and (not scope or data["recipient_card"] != scope[2]):
        raise keeper_extensions.Refusal("收件调查员已更换角色卡，请重新确认", 409, "whisper_card_changed")
    body = str(data.get("body") or "").strip()
    skill = str(data.get("skill") or "").strip()
    difficulty = data.get("difficulty", "regular")
    if not scope or not body or len(body) > 10000 or difficulty not in ("regular", "hard", "extreme"):
        raise ValueError("请确认收件人、正文与难度")
    report = ""
    if skill:
        if info.get("ruleset_id", "coc7") != "coc7":
            raise ValueError("暗投仅支持 CoC7")
        result = check_service.run_room_check_entry(member, name=skill, difficulty=difficulty,
                                                    ruleset_id="coc7")
        if result.get("error") or type(result.get("success")) is not bool:
            raise ValueError("技能无法检定")
        report = result["summary"]
        if not result["success"]:
            body = ""
    db.execute("""INSERT INTO private_intel(id,uid,room,card,epoch,turn,created,body,result)
                  VALUES(?,?,?,?,?,?,?,?,?)""",
               (uuid4().hex, *scope, "keeper-" + uuid4().hex,
                datetime.now().isoformat(timespec="minutes"), body, report))


def _npc(directory, runtime, story, data):
    key = str(data.get("id") or "npc_" + uuid4().hex)
    patch = {k: str(data[k])[:4000] for k in ("location", "status", "kp_notes", "following",
                                              "restrained_by", "public_name") if k in data}
    if "attitude" in data:
        patch["attitude"] = int(data["attitude"])
    if "visible" in data:
        patch["visible"] = data["visible"] is True
    if runtime:
        node = runtime.node(key)
        if not node or node.kind != "npc":
            raise ValueError("未知 NPC")
    else:
        def update(state):
            manual = state.setdefault("keeper_npcs", {})
            row = manual.setdefault(key, dict(id=key, kind="npc"))
            for field in ("title", "summary", "body", "aliases"):
                if field in data:
                    row[field] = data[field]
            if not str(row.get("title") or "").strip():
                raise ValueError("请填写称呼")
            return state
        mutate_room_state(directory, update)
    story.setdefault("npc_state", {}).setdefault(key, {}).update(patch)


def _reveal(runtime, directory, story, key, uid):
    if not runtime:
        raise ValueError("本房没有图谱")
    obj = next((o for o in _objects(runtime) if o["key"] == key), None)
    if obj:
        if obj.get("visibility") == "kp_only":
            raise ValueError("仅 KP 可见的物件不能发放")
        rows = story.setdefault("keeper_objects", {})
        if key not in rows:
            rows[key] = [uid] if uid else []
        elif not uid:
            rows[key] = []
        elif rows[key] and uid not in rows[key]:
            rows[key].append(uid)
    else:
        result = runtime.reveal_clue(key, pc=uid)
        if not result.get("already_revealed"):
            return
        cid = result["clue_id"]
        # reveal_clue is idempotent per world. Expand the existing audience without
        # firing a second discovery trigger or narrowing an already public clue.
        known = story["pc_known_clues"]
        if not uid:
            for seen in known.values():
                if cid in seen:
                    seen.remove(cid)
        elif any(cid in seen for seen in known.values()) and cid not in known.setdefault(uid, []):
            known[uid].append(cid)
    state_store.save_narrative_state(directory, story)


def change(directory, info, runtime, db, data, *, move_ids=None, move_team=False):
    action = data.get("action")
    uid = str(data.get("user_id") or "")
    people = players(info)
    member = people.get(uid)
    if (uid or action in ("hp", "san", "item", "intel")) and not member:
        raise ValueError("请选择当前参团的调查员")
    actor = dict(actor=session.get("username"), actor_id=session["user_id"])
    story = runtime.narrative if runtime else state_store.load_narrative_state(directory)
    key = str(data.get("id") or "").strip()
    if action in ("hp", "san") and not member.get("character_state"):
        from trpg_server.room_ops.cards import _ensure_character_state
        _ensure_character_state(member)
    if action == "intel":
        deliver(info, member, data, db)
    elif action == "item":
        quantity = int(data["delta"])
        if not 0 < abs(quantity) <= 999:
            raise ValueError("数量超出范围")
        operation = room_rules.add_item if quantity > 0 else room_rules.remove_item
        operation(directory, info, member, name=data["name"], quantity=abs(quantity), source="keeper", **actor)
    elif action == "san":
        room_rules.apply_san_change(directory, info, member, delta=int(data["delta"]),
                                    reason="守密人调整", source="keeper", **actor)
    elif action == "hp":
        from trpg_server.room_ops.cards import apply_injury, hero_in_combat, record_hero_health
        if hero_in_combat(directory, member):
            raise ValueError("参战英雄请在战斗中结算伤害与治疗")
        delta = int(data["delta"])
        if not 0 < abs(delta) <= 999:
            raise ValueError("请填写 1 到 999 的调整量")
        state = member.setdefault("character_state", {})
        records = state.setdefault("injury_records", [])
        record = dict(id=uuid4().hex, type="damage" if delta < 0 else "heal", value=abs(delta),
                      reason="守密人调整", created_at=_timestamp(), created_by=session["user_id"])
        if delta < 0:
            state.update(first_aid_used=False, medicine_used=False, stable=False)
            record["elapsed"] = (room_clock.read_clock(info) or {}).get("elapsed_seconds")
            state.setdefault("max_hp", member["character_card"].get("maxHp") or 1)
            apply_injury(member, state, -delta, record)
        else:
            card = member["character_card"]
            if card.get("pulp") and (state.get("dead") or (card.get("status") or {}).get("dead")):
                raise ValueError("英雄已经死亡，不能直接加血。符合条件时可由玩家确认幸运避死。")
            result = room_rules.adjust_member_hp(member, delta)
            if card.get("pulp") and result["before"] == 0 and result["after"] > 0:
                state.update(dying=False, unconscious=False, stable=True)
                state.pop("dying_grace", None)
                card.setdefault("status", {})["unconscious"] = False
            record.update(value=result["delta"], hp_before=result["before"], hp_after=result["after"])
            records.insert(0, record)
            record_hero_health(member, record)
        room_rules.save_room_info(directory, info)
        from trpg_server import keeper_care
        keeper_care.sync(directory, member, keeper_care.WOUNDS)
    elif action == "time":
        step = data.get("step")
        seconds = {"15m": 900, "1h": 3600, "day": 86400}.get(step)
        target = room_clock.parse_moment(data.get("moment")) if step == "set" else None
        if not seconds and not target:
            raise ValueError("剧情时间无效，请输入日期或日期与时刻，例如 1924-12-24 07:30")
        previous = room_clock.read_stored_clock(info)
        initialize = target is not None and previous is None
        disabled = not room_clock.is_enabled(info)
        if disabled and data.get("enable") is not True:
            raise ValueError("请先开启游戏时钟")
        if initialize:
            # Seed the clock at the story epoch, even for a future scenario.
            info[room_clock.CLOCK_KEY] = room_clock._new_clock(target, actor["actor"])
        if disabled:
            info.setdefault("house_rules", {})[room_clock.ENABLED_RULE_KEY] = True
        if disabled or initialize:
            _write_room(directory, info)
        if target:
            from trpg_server import room_sanity

            reason = str(data.get("reason") or "").strip() or "守密人设定剧情时间"
            room_clock.correct_clock(directory, target, reason=reason, **actor)
            if previous:
                delta = int((target - room_clock.parse_moment(previous["current"])).total_seconds())
                try:
                    room_sanity.reanchor_bouts(directory, None, delta)
                except Exception:  # Clock correction has already been committed.
                    current_app.logger.exception("剧情时间已校正，理智计时平移失败")
            return []
        room_clock.advance_clock(directory, seconds=seconds, actor=actor["actor"])
        _settle_after_time_change(directory, info["id"], current_app.config.get("CONFIG_DIR"), seconds)
    elif action == "ending":
        room_interlude.request_interlude(directory, info, mark_ending=True, reason="守密人标记结局", **actor)
    elif action == "memo":
        mutate_room_state(directory, lambda state: dict(state, keeper_memo=str(data["text"])[:20000]))
    elif action == "trigger":
        spec = runtime.resolver().trigger(key) if runtime else None
        if not spec or spec.get("visibility") == "kp_only":
            raise ValueError("触发器不可用")
        result = runtime.force_trigger(key, audience="player", actor_id=str(actor["actor_id"]))
        if not result.get("triggered"):
            raise ValueError("触发器不可用")
        # Explicit public handout only. Never broadcast the graph or its ledger.
        if data.get("publish") is True:
            for msg in result.get("direct_messages", []):
                append_message(directory, dict(msg, id=uuid4().hex, created_at=_timestamp(),
                                               time=datetime.now().strftime("%H:%M")))
            socket = current_app.extensions.get("socketio")
            if socket:
                socket.emit("room_messages_changed", {"room_id": info["id"]}, room=info["id"])
    elif action == "reveal" and key:
        _reveal(runtime, directory, story, key, uid)
    else:
        if action == "npc":
            _npc(directory, runtime, story, data)
        elif action == "flag" and key:
            if runtime:
                runtime.record(dict(kind="flag", name=key, value=data["value"]), summary="守密人调整旗标")
                return []
            story["flags"][key] = data["value"]
        elif action == "clock" and key:
            if runtime:
                runtime.record(dict(kind="clock", clock_id=key, delta=int(data["delta"])), summary="守密人调整时钟")
                return []
            entry = story["clocks"].setdefault(key, {"value": 0})
            entry["value"] = max(0, entry["value"] + int(data["delta"]))
        elif action == "move" and key:
            if runtime and (not runtime.node(key) or runtime.node(key).kind not in ("location", "ending", "area")):
                raise ValueError("目标地点无效")
            if runtime and not story.get("location") and not story.get("party_locations"):
                story["location"] = (runtime.bundle.start or {}).get("location_id")
            if move_ids is not None and (not move_ids or not set(move_ids) <= people.keys()):
                raise ValueError("调查员已变更")
            positions = scene_travel.party_keys(info, story)
            party = story.setdefault("party_locations", {})
            for player in people:
                party.setdefault(positions.get(player, player), story.get("location"))
            if not uid and (move_ids is None or move_team):
                for place, status in story["node_status"].items():
                    if status == "active":
                        story["node_status"][place] = "visited"
                story["location"] = key
                story["node_status"][key] = "active"
                story["visit_log"].append(key)
            if data.get("scope") != "scene":
                for player in (move_ids or ([uid] if uid else people)):
                    party[positions.get(player, player)] = key
            story["party_split"] = len(set(party.values())) > 1
        else:
            raise ValueError("未知操作或缺少目标")
        if runtime and action in ("move", "npc"):
            fields = ("npc_state",) if action == "npc" else ("location", "party_locations", "party_split",
                                                               "visit_log", "node_status")
            runtime.record(dict(kind="state_patch", patch={k:story[k] for k in fields}), summary="守密人更新世界状态")
        else:
            state_store.save_narrative_state(directory, story)
        if action == "move":
            room_kp.emit(info, "atlas_updated", [m.get("user_id") for m in info["members"]])
        if runtime and action in ("move", "npc"):
            return []
    if runtime and action != "intel":
        # A private audit marker never embeds NPC secrets, note text or a card.
        ledger.append_ledger_event(directory, dict(kind="action", source="kp", key=action,
                                   actor_id=str(actor["actor_id"]), summary="守密人操作 " + action))
    return [uid] if uid else list(people)


def deliver_batch(info, data, db):
    keeper_table.check_branch(info, data, required=True)
    ids, cards = data["user_ids"], data["recipient_cards"]
    if not isinstance(ids, list) or not ids or not isinstance(cards, dict):
        raise ValueError("请选择收件人并确认角色卡")
    ids = [str(uid) for uid in ids]
    if len(set(ids)) != len(ids):
        raise ValueError("收件人重复")
    targets = [keeper_table.bound(info, uid, cards.get(uid)) for uid in ids]
    for uid, member in zip(ids, targets):
        deliver(info, member, dict(data, recipient_card=cards[uid]), db)
    return ids
