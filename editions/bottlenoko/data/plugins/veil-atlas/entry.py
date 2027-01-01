"""CoC investigation maps. Room-local marker calibration and explicit keeper moves."""
import base64
import hashlib
import hmac
import json

from flask import Blueprint, after_this_request, current_app, request, session

from trpg_server import room_kp
from trpg_server.agents.investigation_map import snapshot, _number
from trpg_server.agents.narrative.store import NarrativeStoreError
from trpg_server.json_store import read_json, write_json_atomic
from trpg_server.responses import error_response, success_response
from trpg_server.room_access import find_active_member, find_room
from trpg_server.room_clock import room_lock
from trpg_server.room_ops.views import _room_ruleset_id
from trpg_server.ruleset.registry import RulesetSelectionError

bp = Blueprint("veil_atlas", __name__, url_prefix="/api/plugins/veil-atlas")


def _private(response):
    response.headers["Cache-Control"] = "private, no-store"
    response.vary.add("Cookie")
    response.vary.add("X-Atlas-User")
    response.vary.add("X-Atlas-Cache")
    return response


def _can_register(info, uid):
    if room_kp.is_human_kp_mode(info):
        return room_kp.is_primary_kp(info, uid)
    return str(info.get("creator_id")) == uid and room_kp.is_room_kp(info, uid)


def _version(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()[:24]


def _load_marks(path, data):
    records = read_json(path, default={})
    if not isinstance(records, dict):
        records = {}
    places = {p["id"] for p in data["places"]}
    for sheet in data["sheets"]:
        points = records.get(sheet["id"], {})
        if not isinstance(points, dict):
            points = {}
        sheet["revision"] = _version(points)
        sheet["registered"] = []
        for key, xy in points.items():
            if key in places and isinstance(xy, list) and len(xy) == 2 and all(_number(v, 1) for v in xy):
                sheet["points"][key] = xy
                sheet["registered"].append(key)
    return records


def _calibrate(path, records, data, body):
    if not isinstance(body, dict):
        return error_response("无效的地图标记", 400)
    board = next((s for s in data["sheets"] if s["id"] == body.get("sheet")), None)
    if not board or board["revision"] != body.get("revision"):
        return error_response("地图或标记已变更，请刷新后再试", 409)
    key, xy = body.get("location"), body.get("point")
    if not any(p["id"] == key for p in data["places"]):
        return error_response("地点不可用", 400)
    marks = records.setdefault(board["id"], {})
    if not isinstance(marks, dict):
        return error_response("标记记录不可用", 409)
    if body.get("remove") is True:
        marks.pop(key, None)
    elif isinstance(xy, list) and len(xy) == 2 and all(_number(v, 1) for v in xy):
        marks[key] = [round(n, 6) for n in xy]
    else:
        return error_response("标记必须在底图内", 400)
    write_json_atomic(path, records)
    return None


def _roster(directory, info, data):
    from trpg_server import keeper
    from trpg_server.agents import scene_travel
    from trpg_server.agents.narrative.state_store import load_narrative_state

    state = load_narrative_state(directory)
    if data.get("opening"):
        state["location"] = data["location"]
    keys = scene_travel.party_keys(info, state)
    cards = []
    for user, m in keeper.players(info).items():
        card = m["character_card"]
        if m.get("character_card_paused"):
            continue
        cards.append([user, card.get("id"), card["name"], scene_travel.actor_place(state, keys.get(user))])
    data["members"] = [dict(id=u, name=name, location=loc or "") for u, _, name, loc in cards]
    data["moveRevision"] = _version([info["id"], info.get("kp_revision"), info.get("dialogue_epoch"), info.get("scenario_id"),
                                     info.get("scenario_version"), cards, data["location"], data["places"]])


def _move(directory, info, data, body):
    from trpg_server import keeper, keeper_extensions
    from trpg_server.agents.narrative.runtime import NarrativeRuntimeError
    from trpg_server.routes.room_narrative import _open_runtime

    if not data.get("moveRevision") or body.get("revision") != data["moveRevision"]:
        return error_response("队伍或地图已更新，请重新选择", 409)
    target, users = body.get("target"), body.get("users")
    team = body.get("team") is True
    available = {p["id"] for p in data["members"]}
    if not isinstance(target, str) or not any(p["id"] == target for p in data["places"]):
        return error_response("请选择有效地点", 400)
    if (not isinstance(users, list) or not users or not all(isinstance(u, str) and u in available for u in users)
            or len(set(users)) != len(users) or not isinstance(body.get("team"), bool)
            or team and set(users) != available):
        return error_response("请核对参与移动的调查员", 400)
    if all(p["location"] == target for p in data["members"] if p["id"] in users) and (
            not team or data["location"] == target):
        return error_response("所选调查员已在此地", 409)
    runtime, _ = _open_runtime(info["id"])
    if data.get("graph") and not runtime:
        return error_response("剧本暂时不可用，请重试", 409)
    try:
        keeper.change(directory, info, runtime, None, dict(action="move", id=target),
                      move_ids=users, move_team=team)
    except (ValueError, KeyError, NarrativeRuntimeError):
        return error_response("移动失败，请重新核对地点和队伍", 409)
    keeper_extensions.announce(info)
    return success_response({"moved": len(users)})


@bp.route("/rooms/<room_id>", methods=["GET", "POST"])
def atlas(room_id):
    after_this_request(_private)
    if "user_id" not in session:
        return error_response("请先登录", 401)
    uid = str(session["user_id"])
    if request.headers.get("X-Atlas-User") != uid:
        return error_response("登录身份已变更", 403)
    directory, info = find_room(room_id)
    if not directory or not find_active_member(info, uid):
        return error_response("无权查看该地图", 403)
    update = request.method == "POST"
    with room_lock(directory):
        _, info = find_room(room_id)
        member = find_active_member(info, uid)
        if not member or member.get("status", "active") != "active" or info.get("archived"):
            return error_response("房间或席位已变更", 403)
        try:
            rule = _room_ruleset_id(info)
        except RulesetSelectionError:
            return error_response("房间规则集不可用", 409)
        if rule != "coc7":
            return error_response("当前房间不使用调查地图", 404)
        editor = _can_register(info, uid)
        can_move = room_kp.is_human_kp_mode(info) and room_kp.is_room_kp(info, uid)
        body = request.get_json(silent=True) if update else None
        moving = isinstance(body, dict) and body.get("action") == "move"
        if update and not (can_move if moving else editor):
            return error_response("需要当前主持人核准", 403)
        try:
            data = snapshot(directory, info, uid, current_app.config["SCENARIOS_DIR"], keeper_view=can_move)
        except (NarrativeStoreError, ValueError, OSError):
            return error_response("地图资料暂不可用", 409)
        data["room"] = str(info["id"])
        data["editor"] = editor
        if can_move and data["places"]:
            _roster(directory, info, data)
        if moving:
            return _move(directory, info, data, body)
        path = directory / "plugins" / "veil-atlas" / "registrations.json"
        records = _load_marks(path, data)
        if not update:
            # Only the authenticated viewer's current sheets can unlock local copies.
            # Neither these keys nor this private response belong in browser storage.
            if request.headers.get("X-Atlas-Cache") == "1" and current_app.secret_key:
                secret = current_app.secret_key
                if isinstance(secret, str):
                    secret = secret.encode()
                for sheet in data["sheets"]:
                    scope = json.dumps(["veil-atlas-cache-v1", uid, data["room"], sheet["id"]]).encode()
                    key = hmac.digest(secret, scope, "sha256")
                    sheet["cacheKey"] = base64.b64encode(key).decode("ascii")
            # A chat event may leave the entire viewer-specific projection unchanged.
            response = current_app.make_response(success_response(data))
            response.add_etag()
            return response.make_conditional(request)
        error = _calibrate(path, records, data, body)
        if error:
            return error
    # Only announce invalidation, never share one reader's positions or audience.
    room_kp.emit(info, "atlas_updated", [m.get("user_id") for m in info.get("members", [])])
    return success_response({"updated": True})
