"""Resolve explicit travel against the room graph, before building the KP prompt."""
from __future__ import annotations

import re
from collections import Counter, deque

from trpg_server.agents.narrative.conditions import evaluate_condition
from trpg_server.agents.room_state import load_room_state, mutate_room_state

# Only imperative trips. A reference in dialogue or a future plan is not a trip.
_TRIP = re.compile(
    r"^\s*(?:@KP\s*)?(?:我们?|大家|全队|一行人)?(?:[一二两三四五六七八九十\d]{1,3}个?人)?"
    r"(?:跟着?[^，。！？、；,.!?;\n]{1,20}?(?:一起|一同))?"
    r"(?:一起|一同|独自|单独|直接|现在|先|决定|也|出发)*"
    r"(?:从(?P<origin>[^，。！？、；,.!?;\n]{1,24}?)(?:出发)?(?:一起)?)?"
    r"(?:前往|赶往|走到|走进|去往|回到|返回|进入|到达|去|进|到|往|回)(?!问|询问|打听|找人问|看|听|提醒|接触|调查一下|忆|答|顾|想)"
    r"\s*(?P<place>[^，。！？、；,.!?;\n]{1,40})")
_SUFFIX = re.compile(r"(?:走去|看看|调查|搜索|搜查|寻找|找|拜访|询问|问|打听|检查|接应|休息|睡觉|吧|啊|！|啦|[了把去]$).*")
_PLACE = re.compile(
    r"邮局|邮政局|报社|主街|大街|街道|警察局|客栈|旅馆|酒店|酒馆|图书馆|车站|商业区|码头|医院|仓库|教堂|警局|"
    r"村庄|公墓|商店|药房|银行|广场|学校|餐厅|书房|大厅|大堂|地下室|车库|卧室|档案室|站台|杂货铺|博物馆|"
    r"住宅|宅邸|故居|(?<=\d)\s*号?房|(?<=[一-龥])家$")
_SECTION = re.compile(r"^\s*\d+[.、]\s*")
_UNSAFE = re.compile(r"上锁|锁住|密室|结局|幻境|梦境|秘密|隐藏|封闭|禁入|封锁|仅限|死亡|尸变|战斗")
_CONTROL = re.compile(r"吗|么[？?。]?$|不要|不去|不想|不跟|不走|不打算|不一起|如果|假如|是否|能否|能不能|要不要|[？?]|或者|等到|先.*再|尝试|强行|偷偷|潜入")
_DIRECTIONS = re.compile(r"怎么(?:去|走|到|回|进|往|前往|才能)|如何(?:去|到|走|进|前往)|"
                         r"在哪|从哪|往哪|去哪里|去哪个|多少路|多远|多久|要多久|路线|能去|可以去|通往|的路(?:上|线|口|怎么|在|$)")
_ENTRY = re.compile(r"(?:入口|大堂|大厅|前台)$")
_AUTO_TRAVEL = ("hybrid", "sandbox", "hub")
_FOLLOW = re.compile(
    r"^\s*(?:我们?|大家)?(?:快步|赶忙|赶紧|立刻|一起|一同|也|紧紧|马上|悄悄|小心地|继续)*"
    r"(?:跟过去|跟上去?|跟着(?:他|她|对方)?过去|跟随|追上去?|追过去|追出去)(?:他|她|对方)?[吧啊。！!]*\s*$")
_INSPECT = re.compile(
    r"^(?:我(?:要|想|来)?|先|再|仔细|直接|继续|重新|孤注一掷|过)*"
    r"(?:搜查|调查|检查|搜索|搜寻|侦[查察]|翻找|翻查|查看|翻看)(?:一下|下)?\s*"
    r"([^，。！？?]{1,24})")
_DETAIL = re.compile(r"夹道|后巷|小巷|巷子|拐角|墙角|街角|门廊|墙根|走廊尽头")
# Read confirmed indoor details, but never turn a mention of a room into
# an automatic follow command. Real room nodes still require normal travel.
_ROOM_DETAIL = re.compile(r"(?:[一二三四五六七八九十\d]{1,3}楼)?(?:大厅|大堂|前台|走廊|柜台|后台|后室|办公室|书房|卧室|厨房|档案室|地下室|\d{1,4}号?房(?:间)?)")
_INDOOR = re.compile(r"酒店|宾馆|客栈|旅馆|邮局|报社|警局|警察局|图书馆|学校|医院|博物馆|公寓|宅邸|住宅|大楼|商店|银行|教堂|大堂|大厅")
_ENTER = r"(?:走进|进入|走到|来到|回到|拐进|踏进|迈进|转入)"
_ROOM_REQUEST = re.compile(r"^(?:我)?(?:独自|单独)?(?:" + _ENTER + r"|去)(" + _ROOM_DETAIL.pattern + r")[。！!]?$")
_DETAIL_MOVE = re.compile(r"走[进向到]|拐[进向入]|钻[进入]|转[进入]|迈进|踏进|领路|带路|示意|招手|指了指|沿着|往|朝")
_EXIT_MOVE = re.compile(r"(?:走进|跑进|冲进|退回|拐进|奔向|跑向|钻进|跑下楼来到)([^。，！？；]{1,22})")
_NON_EVENT = re.compile(r"电话|回忆|想起|记得|据说|听说|假如|如果|也许|准备|打算|即将|可能|没有|并未|不曾|是否|想要|[？?]")
_CONTAINER = re.compile(r"公文包|手提包|行李箱|保险柜|行李包|工具箱|储物柜|文件柜|书柜|抽屉|衣柜|木箱|铁箱|旅行箱|背包|皮箱")
_OPEN = re.compile(r"^(?:我(?:要|想|来)?|先|再|仔细|直接|继续|重新)*(?:看一下|看看|查看|检查|打开|翻开|翻找|翻看|搜查|调查|搜寻)(?:一下|下)?")


def asking_directions(text):
    """A route query without a question mark is still a question."""
    primary = re.split(r"[，。！？,;；\n]|询问|问问|打听|问", text, 1)[0]
    return bool(_DIRECTIONS.search(primary))


def _public_title(title):
    # Imported chapter headings can contain a colon followed by unrevealed events.
    title = re.split(r"[：:（(｜|—]", _SECTION.sub("", title), 1)[0].strip()
    venue = _PLACE.search(title)
    if venue and re.match(r"入住|晨间|遭遇|与|初遇|相遇|调查|发现|深夜|次日", title[venue.end():]):
        return title[:venue.end()]
    return title


def destination(text, bundle):
    """Return (player wording, node id or None). Never guess between unrelated venues."""
    if "\n" in text.strip() or re.search("等(?:到)?(?:第二天|明天|天亮)", text):
        return "", None
    match = _TRIP.match(text)
    if not match or _CONTROL.search(text) or asking_directions(text):
        return "", None
    if match["origin"] and re.search(r"询问|问|调查|打听|搜索|先|再|之后|听说|得知", match["origin"]):
        return "", None
    phrase = _SUFFIX.sub("", match["place"].strip()).strip().casefold()
    if len(phrase) < 2:
        return "", None
    candidates = []
    for node in bundle.location_nodes:
        names = [node.id, node.title, *node.aliases]
        names = [_SECTION.sub("", x).strip().casefold() for x in names if x]
        if phrase in names:
            candidates.append((3, node.id))
        elif _PLACE.search(phrase) and phrase in _public_title(node.title).casefold():
            # Prefer the physical entrance over later plot beats set in the same building.
            score = 2 if _ENTRY.search(_public_title(node.title)) else 1
            candidates.append((score, node.id))
    if not candidates:
        return (phrase, None) if _PLACE.search(phrase) else ("", None)
    best = max(score for score, _ in candidates)
    winners = [key for score, key in candidates if score == best]
    return phrase, winners[0] if len(winners) == 1 else None


def _inspection_target(text, bundle):
    """A search of a room requires presence. Looking at a photograph does not."""
    action = re.split(r"[，,](?=我要)", text.strip(), maxsplit=1)[-1]
    match = _INSPECT.match(action)
    if not match or re.search("照片|图片|档案|地图|记录|笔记|线索|回忆|打听|搜索引擎|怎么去", action):
        return None
    label = re.split(r"还有|有没有|是否|[里内的]", match[1])[0].strip()
    number = re.fullmatch(r"(\d{2,5})(?:号?房间?)?", label)
    if number:
        candidates = [n.id for n in bundle.location_nodes
                      if any(re.fullmatch(number[1] + r"\s*号?房间?", x.strip()) for x in [n.title, *n.aliases])]
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            return None
    _, key = destination("去" + label, bundle)
    if key and (_PLACE.search(label) or re.fullmatch(r"\d{2,5}", label)):
        return key
    return None


def witnessed_objects(runtime, prose):
    """Only keep physical containers actually placed here, never unseen scenario aliases."""
    node = runtime.location_node()
    if not node or node.visibility != "public":
        return {}
    objects = set(_CONTAINER.findall(" ".join(node.aliases)))
    found = {}
    for line in re.split(r"[。！？\n]", prose):
        if _NON_EVENT.search(line) or re.search("【NPC|听见|照片|画像|带走|拿走|手里|随身", line):
            continue
        if re.search("桌|地[上毯板]|床|椅|角落|窗台|墙边|放在|搁在|摆着|倒扣|散落", line):
            found.update({word: node.id for word in objects if word in line})
    return found


def _remote_object(text, runtime, actor, hint):
    if not _OPEN.match(text) or re.search("自己|随身|我[的手]|身上|带来|交给|递给|照片|记录|笔记|回忆|资料|图像|怎么|哪里", text):
        return False
    from trpg_server.agents.kp_identity import holdings
    member = next((m for m in runtime.room_info.get("members", []) if str(m.get("user_id")) == str(actor)), {})
    owned = " ".join(holdings(member.get("character_card") or {}))
    for item in _CONTAINER.findall(text):
        room = (hint.get("objects") or {}).get(item)
        if (room and room != runtime.location_id and item not in owned
                and room in (runtime.narrative.get("party_locations") or {}).values()):
            return True
    return False


def local_room(runtime, detail):
    """A subroom can refine a site, never bypass an authored room or its locks."""
    node = runtime.location_node()
    if (not node or not _ROOM_DETAIL.fullmatch(detail) or not _INDOOR.search(_public_title(node.title))
            or not _supports_travel(runtime.bundle) or not _public_site(runtime, node)):
        return False
    normalized = re.sub(r"^[一二三四五六七八九十\d]{1,3}楼", "", detail)
    normalized = re.sub(r"^(\d{1,4})号?房间?$", r"\1", normalized)
    for room in runtime.bundle.location_nodes:
        for label in (room.title, *room.aliases):
            if normalized in re.sub(r"\s+", "", label or ""):
                return False
    return True


def confirmed_detail(tools, prose, name):
    """The refusal, the request and a quoted sentence cannot confirm an arrival."""
    leaving = tools.get("leave_detail")
    target = leaving or tools.get("detail_request")
    if not target or not name:
        return False
    from trpg_server.agents.travel_narration import _TALK
    action = r"(?:走出|离开)" if leaving else _ENTER
    return bool(re.search(r"(?:^|[。！？\n])\s*(?:【旁白】)?(?:你|" + re.escape(name) +
                          r")(?:已经|独自|顺利|小心地|终于|随后|推门)*" + action +
                          r"了?" + re.escape(target) + r"(?:里|内)?(?=[，。！？\n]|$)", _TALK.sub("□", prose)))


def follow_cue(runtime, prose):
    """One-turn trail from unquoted, visible action. A cue never authorizes a move itself."""
    if runtime.map_layer_available() or not _supports_travel(runtime.bundle):
        return None
    from trpg_server.agents.travel_narration import _TALK
    directions = set()
    for line in re.split(r"[。！？\n]", _TALK.sub("。", prose)):
        if _NON_EVENT.search(line):
            continue
        if not _UNSAFE.search(line) and not re.search(r"指着|示意|提起|让你|门外|门口|差点|试图", line):
            for match in re.finditer(_ENTER + r"了?(" + _ROOM_DETAIL.pattern + r")(?=[里内，,]|$)", line):
                if local_room(runtime, match[1]):
                    directions.add(("detail", match[1]))
        for match in _DETAIL.finditer(line):
            if not _DETAIL_MOVE.search(line[:match.start()]):
                continue
            detail = match[0]
            # Where the author supplied an actual graph location, ordinary
            # traversal rules apply even to an apparent side alley.
            label, node_id = destination("去" + detail, runtime.bundle)
            if node_id:
                directions.add(("target", node_id))
            elif not label:
                directions.add(("detail", detail))
        for match in _EXIT_MOVE.finditer(line):
            if _DETAIL.search(match[1]):
                continue
            _, node_id = destination("去" + match[1], runtime.bundle)
            if node_id:
                directions.add(("target", node_id))
    if len(directions) == 1:
        kind, value = directions.pop()
        return {kind: value}
    return None


def _scene_hint(history, runtime):
    previous = next((m for m in reversed(history or ()) if isinstance(m, dict)
                     and (m.get("role") == "assistant" or m.get("compact"))), {})
    hint = previous.get("dialogue_state") or {}
    if (hint.get("scenario") == str(runtime.room_info.get("scenario_id") or "")
            and hint.get("epoch") == runtime.room_info.get("dialogue_epoch")):
        return hint
    return {}


def _follow_destination(tools, runtime, hint):
    """Only follow a witnessed departure or a confirmed teammate from this same place."""
    trail = hint.get("trail") or {}
    lead = trail.get("lead")
    party = runtime.narrative.get("party_locations") or {}
    target = trail.get("target")
    if (trail.get("origin") != runtime.location_id or not tools.get("scene_actor")
            or lead and (lead == tools["scene_actor"] or lead not in tools["scene_roster"]
                         or party.get(lead, runtime.location_id) != (target or runtime.location_id))):
        return None
    detail = trail.get("detail")
    previous_detail = trail.get("origin_detail", "")
    if previous_detail != (tools.get("scene_detail") or ""):
        return None
    if detail and (_DETAIL.fullmatch(detail) or local_room(runtime, detail)):
        tools.update(scene_detail=detail, follow_detail=detail, joint_stationary=True)
        return "", None
    node = runtime.node(target) if target else None
    if (node and _public_site(runtime, node) and node.id != runtime.location_id and not node.completion
            and _supports_travel(runtime.bundle) and _venue(runtime.bundle, node) and runtime.node_visible(target)
            and (lead or any(x["target_id"] == target for x in runtime.exits(include_blocked=False)))):
        return _public_title(node.title), node.id
    return None


def _same_public_area(runtime, node):
    """A town grouping may contain multiple sites. Do not cross nested or gated areas."""
    origin = runtime.location_node()
    if not origin or not node or node.parent != origin.parent:
        return False
    if not node.parent:
        return True
    area = runtime.node(node.parent)
    return bool(area and area.kind == "area" and area.visibility == "public" and area.access == "free"
                and not (area.parent or area.reveal_when or area.completion or area.spoiler_level))


def _venue(bundle, node):
    # Authored location names need not contain a conventional venue word.
    return (not _UNSAFE.search(node.title)
            and bool(_PLACE.search(node.title) or
                     (bundle.topology_source == "author" and _public_title(node.title))))


def _public_site(runtime, node):
    return (node and node.kind == "location" and node.visibility == "public"
            and node.access == "free" and not node.reveal_when and not node.spoiler_level
            and not node.is_map and not node.is_poi and _same_public_area(runtime, node))


def _supports_travel(bundle):
    # Editable authored graphs have explicit roads. Never infer roads from chapter order.
    return bundle.topology_source in ("auto", "author") and bundle.topology in _AUTO_TRAVEL


def public_path(runtime, target):
    """Return road stops after the origin, including the destination, or an empty tuple."""
    bundle = runtime.bundle
    if (not _supports_travel(bundle) or runtime.map_layer_available() or runtime.in_map_room()
            or not _public_site(runtime, target) or not _venue(bundle, target)):
        return ()

    origin = runtime.location_id
    start = runtime.node(origin)
    if not _public_site(runtime, start):
        return ()
    if start.completion and not evaluate_condition(start.completion, runtime.narrative).ok:
        return ()
    required_stops = {str((t.get("binding") or t).get("location_id")) for t in bundle.triggers}
    previous = {origin: None}
    queue = deque([origin])
    while queue:
        here = queue.popleft()
        for edge, key in runtime._movement_edges_from(here):
            if (key in previous or edge.type != "adjacent" or edge.visibility != "public"
                    or edge.hard or edge.condition or edge.reveal_when or not edge.bidirectional):
                continue
            node = runtime.node(key)
            if not _public_site(runtime, node) or node.completion:
                continue
            previous[key] = here
            if key == target.id:
                path = []
                while key != origin:
                    path.append(key)
                    key = previous[key]
                return tuple(reversed(path))
            # An arrival that needs play or can fire an event may never be silently skipped.
            if (node.on_enter or node.on_reenter or node.beats or key in required_stops
                    or not node.repeatable or (bundle.topology_source == "author" and _UNSAFE.search(node.title))):
                continue
            queue.append(key)
    return ()


def open_route(runtime, target):
    return bool(public_path(runtime, target))


def card_members(info):
    """Connection status and administrator privileges are not character bindings."""
    members = {}
    for m in info.get("members") or []:
        card = m.get("character_card") or {}
        if (m.get("kp_seat") or m.get("kp_suspended")
                or not isinstance(card, dict) or not str(card.get("name") or "").strip()
                or m.get("is_active") is False or m.get("status") not in (None, "", "active")
                or m.get("user_id") in (None, "")):
            continue
        members[str(m["user_id"])] = m
    return members


def party_keys(info, narrative):
    """One actor per card. A legacy name must never bind two players to one pawn."""
    members = card_members(info)
    positions = narrative.get("party_locations") or {}
    old_names = {}
    for actor, pc in (narrative.get("pc_state") or {}).items():
        if actor in positions and isinstance(pc, dict) and pc.get("name"):
            old_names.setdefault(str(pc["name"]), set()).add(actor)
    aliases = {}
    for uid, m in members.items():
        card = m["character_card"]
        names = {str(k) for k in (card["name"], m.get("username")) if k}
        matches = {name for name in names if name in positions}
        for name in names:
            matches.update(old_names.get(name, ()))
        aliases[uid] = matches
    counts = Counter(key for matches in aliases.values() for key in matches)
    card_ids = Counter(str(m["character_card"]["id"]) for m in members.values() if m["character_card"].get("id"))
    result = {}
    for uid, m in members.items():
        card_id = str(m["character_card"].get("id") or "")
        if uid in positions:
            result[uid] = uid
        elif card_id and card_id in positions:
            if card_ids[card_id] == 1 and card_id not in members:
                result[uid] = card_id
        elif not aliases[uid]:
            result[uid] = uid
        elif len(aliases[uid]) == 1:
            key = next(iter(aliases[uid]))
            if counts[key] == 1 and key not in members and key not in card_ids:
                result[uid] = key
    return result


def actor_place(state, key):
    if not key:
        return None
    positions = state.get("party_locations") or {}
    if positions.get(key):
        return positions[key]
    if state.get("party_split") or len(set(positions.values())) > 1:
        return None
    return state.get("location")


def detail_at(details, key, place):
    spot = (details or {}).get(key)
    if (place and isinstance(spot, list) and len(spot) == 2 and spot[0] == place
            and isinstance(spot[1], str) and (_DETAIL.fullmatch(spot[1]) or _ROOM_DETAIL.fullmatch(spot[1]))):
        return spot[1]
    return ""


def bound_details(runtime, checkpoint):
    """Do not carry a previous investigator's subroom over to a replacement card."""
    details = checkpoint.get("details")
    if not isinstance(details, dict) or not details:
        return {}
    old = checkpoint.get("sightings") or {}
    result = {}
    keys = party_keys(runtime.room_info, runtime.narrative)
    for uid, m in card_members(runtime.room_info).items():
        card = m["character_card"]
        key = keys.get(uid)
        saved = old.get(uid) if isinstance(old, dict) else None
        if isinstance(saved, dict) and saved.get("card") and saved["card"] != str(card.get("id") or card["name"]):
            continue
        if key and detail_at(details, key, actor_place(runtime.narrative, key)):
            result[key] = details[key]
    return result


def prepare_party(context, runtime):
    keys = party_keys(runtime.room_info, runtime.narrative)
    uid = str(context.user_id)
    if runtime.map_layer_available():
        return
    if uid not in keys:
        cards = card_members(runtime.room_info)
        if cards or runtime.narrative.get("party_split"):
            context.tool_state["unassigned_actor"] = True
            if uid in cards:
                context.tool_state["travel_block"] = "角色与旧位置记录无法唯一对应，请先确认角色和位置。"
        return
    actor = keys[uid]
    members = context.tool_state.get("joint_members") or [uid]
    if not actor_place(runtime.narrative, actor) and (runtime.narrative.get("party_split")
                                                      or runtime.narrative.get("party_locations")):
        context.tool_state["travel_block"] = "队伍已分开，请先确认你的所在地点。"
        return
    context.tool_state.update(scene_actor=actor, scene_roster=list(keys.values()),
                              scene_party=[keys[u] for u in members if u in keys])
    focus(runtime.narrative, actor)


def focus(state, actor):
    """Project only the request's in-memory copy. Never overwrite other PCs on read."""
    loc = (state.get("party_locations") or {}).get(actor)
    if loc:
        state["location"] = loc


def route_hint(runtime, reason="没有找到可以直接通行的路线"):
    """Only suggest exits seen and currently usable by this actor."""
    choices = []
    for exit_ in runtime.exits(include_blocked=False):
        node = runtime.node(exit_["target_id"])
        if (not _public_site(runtime, node) or not _venue(runtime.bundle, node)
                or (node.completion and not evaluate_condition(node.completion, runtime.narrative).ok)):
            continue
        place = _public_title(node.title)
        if place and place not in choices:
            choices.append(place)
    hint = "可先前往" + "、".join(choices[:3]) + "。" if choices else "可以先查看附近的路标，或向在场的人问路。"
    return f"{reason}，你仍在原处。" + hint


def blocked(context, runtime, target, reason="当前位置无法直达目的地"):
    """Keep the retry count per actor and origin, but give useful help on the first try."""
    actor = str(context.user_id)
    key = [runtime.location_id, target, len(runtime.narrative.get("visit_log", []))]

    def update(state):
        failures = state.setdefault("travel_blocks", {})
        old = failures.get(actor, {})
        failures[actor] = {"key": key, "count": 1 + (old.get("count", 0) if old.get("key") == key else 0)}

    saved = mutate_room_state(context.room_dir, update)
    prefix = "已重新核对路线，" if saved["travel_blocks"][actor]["count"] > 1 else ""
    return prefix + route_hint(runtime, reason)


def prepare_trip(context, text, ids=None, *, history=None):
    from trpg_server.agents.narrative.runtime import NarrativeRuntime
    from trpg_server.room_ops.joint_turns import claim_group
    from trpg_server.room_clock import room_lock

    if "verified_actions" in context.tool_state:
        group = context.tool_state["verified_actions"]
        # Queuing one player's declaration during reading time does not make it
        # a party move. Keep solo subroom and follow checks available.
        if len({str(a["uid"]) for a in group}) == 1 and group[0]["place"] != "@follow":
            group = []
    else:
        group = claim_group(context.room_id, context.user_id, ids)
    with room_lock(context.room_dir):
        runtime = NarrativeRuntime.load(context)
        _resolve_trip(context, runtime, text, group, history)
        return runtime


def _resolve_trip(context, runtime, text, group, history=None):
    from trpg_server.agents.narrative.runtime import NarrativeRuntimeError
    tools = context.tool_state
    if group:
        tools["joint_members"] = list(dict.fromkeys(str(a["uid"]) for a in group))
    prepare_party(context, runtime)
    if tools.get("travel_block"):
        return
    if not group and text.startswith("【联合行动】"):
        tools["travel_block"] = "同行声明已过期，位置未改变。请各自重新确认行动。"
        return
    if runtime.map_layer_available() or runtime.in_map_room() or not runtime.location_id:
        return
    if not runtime.node(runtime.narrative.get("location")):
        return
    tools["trip_origin"] = runtime.location_id
    hint = _scene_hint(history, runtime)
    details = bound_details(runtime, hint)
    detail = detail_at(details, tools.get("scene_actor"), runtime.location_id)
    if detail:
        tools.update(scene_detail=detail, origin_detail=detail)
    if len(tools.get("scene_party") or ()) == 1 and not group:
        # Leaving an unmodelled subroom returns to the known main site only.
        # Never use "出去" to guess a street, building or graph exit.
        if detail and _ROOM_DETAIL.fullmatch(detail) and re.fullmatch(
                r"我?(?:走出|离开)(?:这间)?" + re.escape(detail) + r"[。！!]?", text.strip()):
            tools.update(leave_detail=detail, joint_stationary=True)
            return
        requested = _ROOM_REQUEST.fullmatch(text.strip())
        if requested and local_room(runtime, requested[1]):
            tools.update(detail_request=requested[1], joint_stationary=True)
            return
    if group:
        party = tools.get("scene_party", [])
        if len(group) == 1 and not party:
            return
        if (len(set(party)) != len(tools["joint_members"])
                or any(actor_place(runtime.narrative, k) != runtime.location_id
                       or detail_at(details, k, runtime.location_id) != detail for k in party)):
            tools["travel_block"] = "无法确认所有人都在同一地点，请各自声明行动。"
            return
        lines = [a["content"] for a in group if a["place"] != "@follow"]
    else:
        lines = [text]
    trips = [destination(line, runtime.bundle) for line in lines]
    if not group and _FOLLOW.fullmatch(text):
        follow = _follow_destination(tools, runtime, hint)
        if follow is None:
            tools["travel_block"] = route_hint(runtime, "暂时不能确认要跟上谁、往哪里走，请说出目标或地点")
            return
        trips = [follow]
    if not group and not trips[0][0]:
        inspection = _inspection_target(text, runtime.bundle)
        if inspection and inspection != runtime.location_id and runtime.node_visible(inspection):
            tools["travel_block"] = route_hint(runtime, "你还没到要搜查的地点，无法直接检查那里")
            return
        if _remote_object(text, runtime, context.user_id, hint):
            tools["travel_block"] = "你和那件物品最后出现的位置不同。你是要查看自己手里的物品，还是先去现场？"
            return
    if not trips or not all(p for p, _ in trips):
        if group and (len(group) > 1 or not lines):
            tools["joint_stationary"] = True
        return
    phrase, key = trips[0]
    if not key or any(k != key for _, k in trips):
        tools["travel_block"] = blocked(context, runtime, phrase, "无法确认唯一的目的地，请说出具体地名")
        return
    tools["kp_targets"] = {key}
    if key == runtime.location_id:
        tools["kp_already_here"] = True
        return
    target = runtime.node(key)
    if not _supports_travel(runtime.bundle):
        return
    if not runtime.node_visible(key):
        tools["travel_block"] = blocked(context, runtime, phrase, "还无法确认目的地或前往那里的路线")
        return
    if not _public_site(runtime, target) or not _venue(runtime.bundle, target) or target.completion:
        return
    # Some authored aliases are clues, items or NPC names, not travel instructions.
    if (runtime.bundle.topology_source == "author" and not _PLACE.search(phrase)
            and phrase not in _public_title(target.title).casefold()):
        return
    if tools.get("unassigned_actor"):
        tools["travel_block"] = "请先确认行动角色和所在位置。"
        return
    from trpg_server.room_chase import get_chase
    state = load_room_state(context.room_dir)
    if (state.get("combat") or {}).get("active") or get_chase(state) or get_chase(runtime.room_info):
        tools["travel_block"] = "请先完成当前的战斗或追逐，再前往其他地点。"
        return
    if state.get("completed") or state.get("ending_reached"):
        tools["travel_block"] = "本局已经结束，无法继续移动。"
        return
    try:
        result = runtime.move(key, actor=tools.get("scene_actor"), named_trip=True,
                              actors=tools.get("scene_party", ()), roster=tools.get("scene_roster", ()))
    except NarrativeRuntimeError:
        gated = any(e["target_id"] == key and e["blocked"] for e in runtime.exits())
        reason = "这条路的通行条件还没有满足" if gated else "当前位置无法直达目的地"
        tools["travel_block"] = blocked(context, runtime, phrase, reason)
        return
    if result.get("moved"):
        tools.pop("scene_detail", None)
        tools.update(kp_moved=True, kp_arrival=_public_title(target.title) or phrase,
                     travel_messages=result.get("direct_messages") or [])
        if result.get("via"):
            stops = [runtime.node(k) for k in result["via"]]
            tools["travel_via"] = [_public_title(n.title) for n in stops if _venue(runtime.bundle, n)]


_ARRIVAL = re.compile(r"(?:^|[。！？\n]|【旁白】)\s*([^，。！？\n【】]{1,32}?)"
                      r"(?:终于|已经|又|再次|重新|却|仍然|还|依旧|一路|径直|突然|竟然|发现自己|此刻|现在)*"
                      r"(?:抵达|回到|来到|进入|走进|踏进|身处|被困在|停留在|站在|还在|仍在|此刻在|现在在|正位于|位于|正在)(?:了)?([^，。！？\n]{1,36})")


def arrival_conflict(text, runtime):
    """Do not promote a contradictory sentence into a second movement."""
    focus_node = runtime.location_node()
    if not focus_node:
        return False
    actors = dict.fromkeys(("你", "你们", "大家", "一行人", "众人", "全队", "调查员们"), focus_node)
    keys = party_keys(runtime.room_info, runtime.narrative)
    positions = runtime.narrative.get("party_locations") or {}
    for member in runtime.room_info.get("members") or []:
        key = keys.get(str(member.get("user_id")))
        name = (member.get("character_card") or {}).get("name")
        if key and name:
            actors[name] = runtime.node(positions.get(key)) or focus_node
    from trpg_server.agents.travel_narration import _TALK
    text = _TALK.sub("□", text)
    # "韩川一步跨下两级台阶，……人已经顺着楼梯井转到了大堂" still
    # describes this PC arriving elsewhere, even though the subject is implicit.
    for sentence in re.split(r"[。！？\n]", text):
        sentence = sentence.removeprefix("【旁白】").strip()
        who = max((name for name in actors if sentence.startswith(name)), key=len, default=None)
        if not who or _NON_EVENT.search(sentence):
            continue
        moved = re.search(r"(?:转到|跑到|退到|下到|上到|冲进|赶到|踏入|跑进|走到)了?([^，。！？\n]{1,18})", sentence)
        if moved and not re.search("准备|想|指着|望向|窗外|看见|看到|让|目送|看着|打算|眼见|听见|发现|问", sentence[:moved.start()]):
            venue = _PLACE.search(moved[1])
            if venue:
                _, key = destination("去" + moved[1][:venue.end()], runtime.bundle)
                if key and key != actors[who].id:
                    return True
    for match in _ARRIVAL.finditer(text):
        current = actors.get(match[1])
        if not current or _NON_EVENT.search(match[0]):
            continue
        where = match[2]
        if re.search(r"^(?:[^，。]{0,12})(?:的照片|的地图|的画像|附近|对面|方向|后面的夹道|后巷|后夹道)", where):
            continue
        if re.search("幻境|梦境", where) and not re.search("幻境|梦境", current.title):
            return True
        for node in runtime.bundle.location_nodes:
            if node.id != current.id and node.title and where.startswith(node.title) and not where.startswith(current.title):
                return True
        venue = _PLACE.search(where)
        if venue and venue.start() <= 5:
            _, target = destination("去" + where[:venue.end()], runtime.bundle)
            if target and target != current.id and venue.group() not in current.title:
                return True
    return False
