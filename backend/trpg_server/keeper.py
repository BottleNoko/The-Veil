"""Live keeper projections. Never serialize these to an investigator's personal book."""
from datetime import datetime
from uuid import uuid4

from flask import current_app, session

from trpg_server import check_service, keeper_extensions, room_clock, room_interlude, room_kp, room_rules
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
    from trpg_server import keeper_ambience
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
    people = []
    positions = scene_travel.party_keys(info, story)
    known = story.get("pc_known_clues", {})
    recipients = {}
    for actor, ids in known.items():
        for cid in ids:
            recipients.setdefault(cid, []).append(actor)
    for uid, member in players(info).items():
        card = member["character_card"]
        personal = personal_status(directory, str(info["id"]), member, str(card.get("id") or ""))
        keys = {uid, str(card.get("id")), card["name"], positions.get(uid)}
        people.append(dict(user_id=uid, username=member.get("username"), card=card,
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
    assets = dict(clues=[dict(n, recipients=recipients.get(n["id"], [])) for n in nodes if n["kind"] == "clue"],
                  objects=list(_objects(runtime)), props=store.list_index(directory),
                  materials=iter_scenario_trigger_catalog(scenario or {}))
    extensions = keeper_extensions.snapshot(directory, info, db, state)
    extensions["ambience"] = keeper_ambience.snapshot(directory, info, state, runtime)
    return dict(npcs=npcs, world=world, assets=assets, players=people, extensions=extensions,
                primary=room_kp.is_primary_kp(info, session["user_id"]))


def deliver(info, member, data, db):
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


def change(directory, info, runtime, db, data):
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
        from trpg_server.room_ops.cards import apply_injury
        delta = int(data["delta"])
        if not 0 < abs(delta) <= 999:
            raise ValueError("请填写 1 到 999 的调整量")
        state = member.setdefault("character_state", {})
        records = state.setdefault("injury_records", [])
        record = dict(id=uuid4().hex, type="damage" if delta < 0 else "heal", value=abs(delta),
                      reason="守密人调整", created_at=_timestamp(), created_by=session["user_id"])
        if delta < 0:
            state.setdefault("max_hp", member["character_card"].get("maxHp") or 1)
            apply_injury(member, state, -delta, record)
        else:
            result = room_rules.adjust_member_hp(member, delta)
            record.update(value=result["delta"], hp_before=result["before"], hp_after=result["after"])
            records.insert(0, record)
        room_rules.save_room_info(directory, info)
    elif action == "time":
        seconds = {"15m": 900, "1h": 3600, "day": 86400}[data["step"]]
        if not room_clock.is_enabled(info):
            if data.get("enable") is not True:
                raise ValueError("请先开启游戏时钟")
            info.setdefault("house_rules", {})[room_clock.ENABLED_RULE_KEY] = True
            _write_room(directory, info)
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
            positions = scene_travel.party_keys(info, story)
            party = story.setdefault("party_locations", {})
            for player in people:
                party.setdefault(positions.get(player, player), story.get("location"))
            if not uid:
                for place, status in story["node_status"].items():
                    if status == "active":
                        story["node_status"][place] = "visited"
                story["location"] = key
                story["node_status"][key] = "active"
                story["visit_log"].append(key)
            if data.get("scope") != "scene":
                for player in ([uid] if uid else people):
                    party[positions.get(player, player)] = key
            story["party_split"] = len(set(party.values())) > 1
        else:
            raise ValueError("未知操作或缺少目标")
        if runtime and action in ("move", "npc"):
            fields = ("npc_state",) if action == "npc" else ("location", "party_locations", "party_split",
                                                               "visit_log", "node_status")
            runtime.record(dict(kind="state_patch", patch={k:story[k] for k in fields}), summary="守密人更新世界状态")
            return []
        state_store.save_narrative_state(directory, story)
    if runtime and action != "intel":
        # A private audit marker never embeds NPC secrets, note text or a card.
        ledger.append_ledger_event(directory, dict(kind="action", source="kp", key=action,
                                   actor_id=str(actor["actor_id"]), summary="守密人操作 " + action))
    return [uid] if uid else list(people)
