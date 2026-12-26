"""Turn-local decisions. Never infer durable facts from generated prose."""
import re
from dataclasses import replace

from trpg_server.agents.narrative.conditions import evaluate_condition

RULES = """【行动与连续性】
先承接最近一轮实际发生的地点、时刻、在场人物。章节序号、出口列表、回忆、任务期限不能重置时间或重演登场。记录冲突时暂停转场，必要时询问玩家。
允许剧本未列出的合理行动。按动机、距离和阻力处理交涉、设伏、抓捕等尝试，结果不确定就按规则检定。多步计划先处理首个未决动作，不能代玩家决定、默认成功、跳过路程或擅自分队。
普通且无阻力的动作直接给出可见反馈；有代价或对抗时先核对角色能力、手段和真实阻碍，缺条件只交代障碍。成功与失败都要承接已结算的影响；原定桥段前提失效时顺势调整，禁止强行重演、凭空补发线索或强制回到旧章节。
已知线索按角色区分，玩家猜测、私有情报、主持人真相不能直接成为全队知识。关键线索、结局与跨场景移动须满足原剧本条件。工具拒绝后停在原处，不得改走相邻章节或声称已抵达。只写变化，避免重复景物。
问话前先核对发问者和对象是否同地且可见。询问某人的下落不等于向本人问话。未确认在场时不能安排本人回答、凭空登场或更新其位置。远程交流需有已建立的渠道。提到地名、询问去向、在原地走近某人都不算转场。"""

_MOVE = re.compile(r"前往|去往|进入|赶往|走到|走出|走去|前进|出门|回村|出城|进村|下楼|上楼|撤退|转向|穿过|抵达|绕到|开往|过河|赶路|跟上|回去|返回|回到|转移到|移动到|出发|离开|赶到|走向|走进|驶向|过去|去|转场|切换场景|/scene|\b(?:go to|enter|leave)\b", re.I)
_ACTION = re.compile(r"抓(?!紧时间)|逮捕|拘捕|拘留|制服|制伏|绑住|捆住|铐住|控制住|摁住|按住|按倒|扣押|"
                     r"释放|放走|松绑|解开束缚|放开|放了|放掉|带.{0,6}走|押送|设伏|埋伏|谈判|盘问|审问|搜查|劝说|跟踪")
_DENY = re.compile(r"(?:不要|不想|不去|别|暂不|不再|先不|如果|假如|能否|是否|要不要|能不能|打算以后).{0,6}(?:去|往|走|进|转场|离开|返回|回到)|[？?]")
_RECAP = re.compile(r"回顾|复述|重读|再说一遍|提醒我|总结|回忆|再看一遍")
_ENGINE_DETAILS = re.compile(r"(?:场景|叙事|剧情)(?:场景)?指针|(?:剧情|场景|图谱)节点|转场被拒绝|"
                             r"(?:系统|引擎)(?:不允许|拒绝|判定|限制).{0,16}(?:移动|转场|跳到|切换)|"
                             r"(?i:\bmodule_\d+\b|\bnot_adjacent\b)")
_CONTROL = re.compile(r"^\s*(?:你们?|大家|全队|所有人)(?:都|便|于是|最终|立刻|擅自|不由自主地)?(?:决定|下定决心|一致同意|选择了?|主动答应|毫不犹豫地)([^。！？]+)")
_MARK = re.compile(r"^(\s*【(?:旁白|NPC[：:][^】]+)】\s*)")
_SENTENCES = re.compile(r'[^。！？\n]+[。！？]*[”」』]*|[。！？]+')
_BUDGET = {"concise": 280, "standard": 600, "immersive": 1300}


_ASK = re.compile(r"询问|请问|追问|盘问|审问|问问|问一下|问一问|问道|问|打听|搭话|对话|交谈")
_REMOTE = re.compile(r"打电话|拨(?:打|通)|电话里|通话|对讲机|无线电|发短信|发消息|写信|发电报|远程|回忆|回放|录音|梦里")
_ABOUT = re.compile(r"^(?:先生|女士|小姐)?(?:的(?:位置|下落|行踪|去向|情况|消息|住址)|在哪里|在哪儿|在哪[？?。]|去了哪里|是谁)")
_ADDRESS = re.compile(r"(?:向|跟|找|(?<![核比校])对(?!照|比|应)|和|与)着?([^，。！？、：:“”\s]{1,18}?)"
                      r"\s*[,，]?\s*(?:低声|轻声|小声|大声|悄悄|继续|又|再|开口)*地?"
                      r"(?:询问|问(?!题|卷)|打听|搭话|对话|交谈|说(?!法|辞|明书))")
_ASK_DIRECT = re.compile(r"(?:询问|追问|盘问|审问|问问|问一下|问一问|问)(?:了|一下)?[\s：:]*")
_TELL_DIRECT = re.compile(r"^\s*(?:我(?:们)?(?:想|要|决定|继续|再|也|直接|主动)?)?"
                          r"(?:(?:把|将)[^，。！？\n]{1,64}?)?(?:告诉|告知)(?:了)?(?!我|你|大家|所有人)")
_NAME_LIKE = re.compile(r"^(?:老|小)[一-龥]{1,2}(?:[，：:“、\s]|$)|^[一-龥]{1,6}(?:先生|女士|小姐)")


def _npc_names(node):
    names = {node.title, *node.aliases}
    names.add(re.split("[（(]", node.title)[0].strip())
    return sorted((n for n in names if n), key=len, reverse=True)


def asking_about_people(text):
    return bool((_ASK.search(text) or "找" in text or _ADDRESS.search(text) or _TELL_DIRECT.match(text))
                and not _REMOTE.search(text) and not _RECAP.search(text))


def npc_unavailable(entry):
    return (entry.get("visible") is False or entry.get("alive") is False
            or entry.get("status") in ("dead", "死亡", "离场", "失踪"))


def npc_presence(runtime, npc, location, dialogue=None):
    """Live state overrides initial graph placement. Missing evidence is not presence."""
    entry = (runtime.narrative.get("npc_state") or {}).get(npc.id) or {}
    if npc_unavailable(entry):
        return "unavailable"
    # A witnessed exchange can reconcile old coordinates for conversation only.
    # Tool permissions always use the unmodified graph.
    witnessed = dialogue.status(npc, location) if dialogue else None
    if witnessed:
        return witnessed
    if not runtime.node_visible(npc.id):
        return "unavailable"
    if not location:
        return "unknown"
    if entry.get("location"):
        return "present" if entry["location"] == location else "away"
    homes = {edge.to_id for edge in runtime.bundle.edges if edge.type == "inhabits"
             and edge.from_id == npc.id and edge.visibility == "public"
             and (not edge.condition or evaluate_condition(edge.condition, runtime.narrative).ok)}
    if not homes and npc.parent:
        homes = {npc.parent}
    if len(homes) != 1:
        return "unknown"
    return "present" if location in homes else "away"


def _speaker_location(runtime, user_id):
    from trpg_server.agents.scene_travel import actor_place, card_members, party_keys
    info, state = runtime.room_info, runtime.narrative
    # Older solo rooms without any bindings used a shared scene.
    key = party_keys(info, state).get(str(user_id)) if card_members(info) else str(user_id)
    return actor_place(state, key)


def inquiry_guard(text, runtime, user_id, dialogue=None):
    """Resolve the addressee, not people or places mentioned in their question."""
    if not runtime or _RECAP.search(text) or text.startswith("【联合行动】"):
        return None
    address = _ADDRESS.search(text)
    direct = _TELL_DIRECT.match(text) or _ASK_DIRECT.search(text)
    if not address and not direct:
        return None
    if _REMOTE.search(text[:(direct or address).end()]):
        return None
    if address and (not direct or address.start() <= direct.start()):
        target = re.split(r"(?<=.)(?:一起|一同)?(?:对着?|跟|向)(?=.{1,12}$)", address[1])[-1]
        if address[0].startswith("找") and re.search(r"地方|场所|位置|角落|房间", target):
            return None
        if not re.fullmatch(r"(?:那位|这位|那个|这个)?(?:先生|女士|小姐)", target):
            target = re.sub(r"(?:先生|女士|小姐)$", "", target)
        if target in ("我", "我们", "你", "你们"):
            return None
        if target == "附近的人" and "打听" in address[0]:
            # A search for witnesses is not a conversation with the missing NPC.
            return None
        exact = True
    else:
        target = text[direct.end():].lstrip("问")
        exact = False
        if re.match(r"^(?:一下)?(?:关于|有关|是否|附近|哪里|怎么|为什么|如何|有没有|谁|一下)", target):
            return None
    candidates = []
    for npc in runtime.bundle.nodes_of("npc"):
        for name in _npc_names(npc):
            if (target.casefold() == name.casefold() if exact else target.casefold().startswith(name.casefold())):
                candidates.append((len(name), npc))
                break
    from trpg_server.agents.scene_travel import actor_place, card_members, detail_at, party_keys
    players = []
    for uid, member in card_members(runtime.room_info).items():
        for alias in (member["character_card"].get("name"), member.get("username")):
            if alias and (target.casefold() == str(alias).casefold() if exact
                          else target.casefold().startswith(str(alias).casefold())):
                players.append((len(str(alias)), uid))
    size = max((n for n, _ in candidates + players), default=0)
    if size and not exact and _ABOUT.match(target[size:]):
        return None
    matched = {uid for n, uid in players if n == size}
    if matched:
        if len(matched) != 1 or any(n == size for n, _ in candidates):
            return "你想问的是哪一位？请再描述一下对方。"
        state = runtime.narrative
        keys = party_keys(runtime.room_info, state)
        actor, other = keys.get(str(user_id)), keys.get(matched.pop())
        here = actor_place(state, actor)
        details = dialogue.details if dialogue else {}
        if (not here or here != actor_place(state, other)
                or detail_at(details, actor, here) != detail_at(details, other, here)):
            return "你们目前不在同一处或位置尚未确认，无法直接当面交谈。"
        return None
    if not candidates:
        if dialogue:
            clarification = dialogue.resolve(target, exact)
            if clarification or dialogue.selected:
                return clarification
        if re.match(r"^(?:他|她|对方)(?!们|的)", target):
            return "你想问的是哪一位？先确认对方在场，再继续交谈。"
        if exact or _NAME_LIKE.match(target):
            return "你想找的人目前还没确认在场。要先找找看吗？"
        return None
    matches = [npc for n, npc in candidates if n == size]
    if dialogue:
        # A generic scripted "警察" elsewhere must not hide an officer already
        # speaking here. Two distinct local actors still need clarification.
        from trpg_server.agents import kp_roles
        job = kp_roles.address(target, exact)
        if job and job[1] == size and (local := dialogue.local_job(job[0])):
            if len(local) > 1 or any(npc.id != local[0].get("id")
                                     and npc_presence(runtime, npc, dialogue.place, dialogue) == "present"
                                     for npc in matches):
                return "你指的是哪一位？请再描述一下想找的人。"
            dialogue.selected = local[0]
            return None
    if len(matches) != 1:
        return "你指的是哪一位？请再描述一下想找的人。"
    location = _speaker_location(runtime, user_id)
    if not location and runtime.narrative.get("party_split"):
        return "队伍已经分开。你现在从哪个地点发问？"
    status = npc_presence(runtime, matches[0], location, dialogue)
    if status == "away":
        return "你环顾四周，没有看到要问的人。要先找人，还是向在场的人打听？"
    if status != "present":
        return "还不能确认你要问的人就在现场。要先看看周围，还是向旁人打听？"
    if dialogue:
        dialogue.select_node(matches[0], target[:size])
    return None


def route(text):
    """A plan to do X and then travel isn't authorization to skip X."""
    from trpg_server.agents.scene_travel import asking_directions
    text = re.sub(r"\[speaker=[^\]]*\]", "", text)
    if asking_directions(text) or _RECAP.search(text):
        return "stay"
    # "看过去" and "把人拖过去" describe gestures/local actions.
    text = re.sub(r"(?:看|望|瞧|扫|拖|推|扔|递|送|伸手|指)过去|过去的|去世|失去|拿去|抹去", "", text)
    text = re.sub(r"去(?=询问|问|打听|盘问|审问|搭话|找人问)", "", text)
    text = re.sub(r"(?:上去|走过去|过去|上前)(?=(?:向|跟|找|对|和|与)[^，。！？]{1,18}(?:说|问|打听|交谈|搭话))", "", text)
    text = re.sub(r"(?:走向|走到|来到|靠近)(?=[^，。！？]{1,10}(?:身边|面前|跟前|旁边))", "", text)
    move = _MOVE.search(text)
    ask = _ASK.search(text) or _ADDRESS.search(text)
    if ask and (not move or ask.start() <= move.start()):
        return "stay"
    action = _ACTION.search(text)
    if re.search(r"不去|别去|不走|不要动|不离开|等(?:到)?(?:第二天|明天|天亮).*去|去[^，。]{1,16}吗[。！]?$", text) or _DENY.search(text) or (action and (not move or action.start() < move.start())):
        return "stay"
    if action or re.search("去村里|去村子|去那里|前往那里", text):
        return "named"
    if move or re.search("继续向前|继续前进|继续赶路|原路折返|往回走|往前走|继续走", text):
        return "move"
    return "stay"


def destination_matches(text, names):
    for raw in names:
        name = re.sub(r"^\s*[0-9.、]+\s*", "", str(raw or "")).strip()
        if len(name) >= 2 and name.casefold() in text.casefold():
            return True
    return False


def restrict_route(text, bundle, contract, tools):
    """Hide misleading chapter exits on local actions and bind named destinations."""
    if bundle is None:
        return contract
    route_kind = tools.get("kp_route")
    if route_kind in ("move", "named"):
        # "从门厅到地下室，问店员怎么去车站" only names one intended destination.
        travel = _ASK.split(text, maxsplit=1)[0]
        move = _MOVE.search(travel)
        destination = travel[move.end():] if move else travel
        targets = {node.id for node in bundle.nodes if node.kind in ("location", "ending")
                   and destination_matches(destination, [node.title, node.id, *node.aliases])}
        if tools.get("kp_targets"):
            targets = tools["kp_targets"]
        current = tools.get("kp_origin") or getattr(contract, "location", None)
        if targets == {current}:
            tools["kp_route"] = "stay"
            tools["kp_already_here"] = True
        elif targets:
            tools["kp_targets"] = targets - {current}
        elif route_kind == "named":
            tools["kp_route"] = "stay"
    if contract is None:
        return None
    if tools.get("kp_route") == "stay":
        return replace(contract, reachable_exits=(), candidate_locations=(),
                       allowed=tuple(x for x in contract.allowed if x.get("action") != "move_to_location"))
    return contract


def move_error(context, names):
    state = getattr(context, "tool_state", {})
    intent = state.get("kp_route")
    if intent is None:
        return None
    wrong_target = state.get("kp_targets") and not state["kp_targets"].intersection(map(str, names))
    if state.get("kp_moved") or state.get("kp_move_failed") or wrong_target or intent == "stay" or (
        intent == "named" and not state.get("kp_targets") and not destination_matches(context.request_content, names)
    ):
        state["kp_move_failed"] = True
        return {"ok": False, "moved": False, "code": "action_before_travel",
                "error": "本轮未确认前往这个地点。留在当前场景处理玩家行动，不要重演旅途或改走其他出口。"}
    return None


def guidance(text, bundle, state, verbosity, intent=None):
    parts = [f"本轮旁白目标不超过{_BUDGET.get(verbosity, 600)}字，优先行动结果和新信息。"]
    if (intent or route(text)) == "stay":
        parts.append("本轮不转场。先处理当前动作，保留后续意图。")
    elif (intent or route(text)) == "named":
        parts.append("行动附带地点，只能移动到玩家明确指定且可达的地点。地点不明时先确认。")
    node = bundle.node(state.get("location")) if bundle else None
    if node and node.completion:
        gate = evaluate_condition(node.completion, state)
        missing = sum(bool(i.get("clue")) for i in gate.missing)
        if not gate.ok and missing:
            parts.append(f"当前节点尚有未满足的线索条件（{missing}项）。保留调查机会，不透露答案或宣布完成。")
    return " ".join(parts)


def validate_transition(response, context, bundle, state, scenario):
    """Structured model output cannot independently advance a graph or finish the game."""
    updates = dict(response.state_updates)
    target = updates.get("active_scene_id") or response.next_scene
    manifest = [m for m in ((scenario or {}).get("scene_manifest") or []) if isinstance(m, dict)]
    scene = next((m for m in manifest if target and str(target) in (str(m.get("id")), str(m.get("module_id")))), {})
    current = state.get("location")
    current_node = bundle.node(current) if bundle else None
    dest = bundle.node(str(target)) if bundle and target else None
    ending = scene.get("type") == "ending" or (dest and dest.kind == "ending")
    same = current or context.tool_state.get("active_scene_id")
    is_current = bool(target and same and str(same) in (str(target), str(scene.get("module_id")), str(scene.get("id"))))
    if target and not is_current:
        if bundle and (bundle.location_nodes or bundle.ending_nodes):
            authorized = str(current) in (str(target), str(scene.get("module_id") or ""))
        else:
            authorized = context.tool_state.get("active_scene_id") == target or not move_error(
                context, [target, scene.get("title"), dest.title if dest else ""])
        if not authorized:
            # Do not publish files or commit state from a rejected future scene.
            return replace(response, state_updates={}, next_scene=None, triggered_files=[], options=[],
                           narration=("已抵达确认的地点，没有继续转场。" if context.tool_state.get("kp_moved")
                                      else "目前仍在原处，尚未转场。"))
    if is_current and (bundle or not context.tool_state.get("kp_moved")):
        # Repeating the current id is not a scene transition. Independent clue triggers still apply.
        target = None
    if not target:
        updates.pop("active_scene_id", None)
    if not (ending or (current_node and current_node.kind == "ending")):
        updates.pop("completed", None)
        updates.pop("ending_reached", None)
    return replace(response, state_updates=updates, next_scene=target)


def _key(text):
    return re.sub(r"[\s*，。！？、,.!?]", "", text.removeprefix("【旁白】"))


def _private_terms(bundle, state):
    if not bundle:
        return set()
    holders = {}
    for pc, clues in state.get("pc_known_clues", {}).items():
        for clue in clues:
            holders.setdefault(clue, set()).add(pc)
    party = set(state.get("pc_state", {})) | set(state.get("pc_known_clues", {})) | set(state.get("party_locations", {}))
    terms = set()
    for clue, owners in holders.items():
        node = bundle.node(clue)
        if node and (len(party) < 2 or not party.issubset(owners)):
            terms.update(t for t in (node.title, *node.aliases) if len(t) >= 2)
    return terms


def review(text, request, history, bundle, state, verbosity, *, stationary=False, runtime=None, user_id=None,
           dialogue=None):
    """Filter high-confidence problems only. Preserve NPC dialogue and consequential facts."""
    if runtime and _ENGINE_DETAILS.search(text):
        return "请从已确认的位置继续。可以先询问路线，或说出下一步要做的事。", {"scene_internal"}
    if runtime and stationary and not _RECAP.search(request) and not runtime.map_layer_available():
        from trpg_server.agents.scene_travel import arrival_conflict
        if arrival_conflict(text, runtime):
            return "你仍在原处，可以先确认周围的情况。", {"unconfirmed_move"}
    prior = [i["content"] for i in history if isinstance(i, dict) and i.get("role") == "assistant"
             and isinstance(i.get("content"), str)][-3:]
    from trpg_server.agents.case_record import time_change
    known = set() if _RECAP.search(request) or (prior and time_change({}, text)) else {
        _key(s) for line in prior for s in _SENTENCES.findall(line)}
    private = _private_terms(bundle, state)
    # Also check speakers in a reply to an indirect question ("向店员打听老张").
    # Never let the off-site subject answer the question in person.
    if runtime and asking_about_people(request):
        location = _speaker_location(runtime, user_id)
        if dialogue and dialogue.conflicts(text):
            return "还不能确认对方在场，请先确认交谈对象。", {"npc_conflict"}
        for person in runtime.bundle.nodes_of("npc"):
            for name in _npc_names(person):
                if name not in text or (dialogue and dialogue.speaking_as(name)):
                    continue
                if (f"【NPC:{name}】" in text or f"【NPC：{name}】" in text or
                        re.search(r"(?:^|[。！？\n】])\s*" + re.escape(name) + r"(?:开口|回答|答道|说[道：:]|点头|走来)", text)):
                    if npc_presence(runtime, person, location, dialogue) != "present":
                        return "还不能确认对方在场，请先确认交谈对象。", {"npc_conflict"}
    dead = []
    for key, entry in state.get("npc_state", {}).items():
        if entry.get("alive") is False or entry.get("status") in ("dead", "死亡"):
            node = bundle.node(key) if bundle else None
            name = (node.title if node else entry.get("name")) or ""
            if name and not (dialogue and dialogue.speaking_as(name)):
                dead.append(name)
    issues, lines = set(), []
    limit = _BUDGET.get(verbosity, 600)
    length = 0
    for line in text.split("\n"):
        marker = _MARK.match(line)
        tag = marker.group() if marker else ""
        npc = "【NPC" in tag
        body = line[len(tag):]
        kept = []
        for sentence in _SENTENCES.findall(body):
            key = _key(sentence)
            if stationary and not npc and not re.search("回忆|回想|记得|假如|如果|似乎|仿佛|梦里", sentence) and re.match(
                    r"^(?:你们?|大家|众人|一行人|全队|卡车|汽车)(?:又|已经|终于|重新|随即|随后|再次|便|于是|一路|径直)*"
                    r"(?:再次进入|重新进入|抵达|来到了?|回到|赶到|驶入|开到|出发前往|动身前往|(?:在[^，。]{1,16})?(?:行驶|颠簸|颠|赶路|奔波)了(?:整整)?[一两三半]天)", sentence.strip()):
                issues.add("unconfirmed_move")
                continue
            decision = _CONTROL.match(sentence) if not npc else None
            if decision and not sentence.endswith(("？", "?")) and _key(decision[1]).strip("了") not in _key(request):
                issues.add("agency")
                continue
            if any(t in sentence or t in tag for t in private):
                issues.add("private_clue")
                continue
            if any((f"NPC:{name}】" in tag or f"NPC：{name}】" in tag or
                    re.match(re.escape(name) + r"(?:走来|开口|回答|站起|点头|推门而入)", sentence.strip()))
                   for name in dead) and not re.search("回忆|录音|遗言|幻觉|梦中|生前|回放|亡魂", line + request):
                issues.add("npc_conflict")
                continue
            if not npc and len(key) >= 12 and key in known and not re.search('[“”「」]', sentence):
                issues.add("repeat")
                continue
            if not npc and length >= limit and re.match(r"^(?:空气中弥漫着|四周再次陷入|一切又归于|夜色依旧|风依旧|雨依旧)", sentence):
                issues.add("length")
                continue
            known.add(key)
            length += len(sentence)
            kept.append(sentence)
        if kept:
            lines.append(tag + "".join(kept))
        elif not line.strip():
            lines.append(line)
    if length > limit:
        issues.add("long")
    if not issues - {"long"}:
        return text, issues
    result = "\n".join(lines).strip()
    if not result:
        if "unconfirmed_move" in issues:
            result = "目前仍在原处，尚未转场。"
        else:
            result = "这一步由你决定。" if "agency" in issues else "暂时没有新的可确认信息。"
    return result, issues
