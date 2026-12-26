"""Room-local evidence for face-to-face dialogue. Never add graph nodes or grant tool access."""
import re

from trpg_server.agents import kp_agency, kp_continuity as kp, kp_roles, map_sightings, scene_travel
from trpg_server.agents.kp_roles import public_aliases
from trpg_server.agents.narrative.model import VISIBILITY_KP_ONLY, VISIBILITY_PUBLIC

# Only a named subject doing something in the scene, or an explicit voice tag.
# Quoted words, reported speech and player text are never parsed as stage directions.
_QUOTES = re.compile(r'“[^”]*(?:”|$)|‘[^’]*(?:’|$)|「[^」]*(?:」|$)|『[^』]*(?:』|$)|"[^"]*(?:"|$)')
_NAME = r"[一-鿿·]{2,12}?|[A-Za-z][A-Za-z.'-]{1,24}"
_TAG = re.compile(r"【NPC[：:]\s*(" + _NAME + r")\s*】", re.I)
_GONE = (r"(?:已经|早已|随即|转身|起身|随后|也|便|就|悄悄|快步|径直|终于|又|向你挥手后|突然|猛地|拔腿|飞快地?|撒腿|立刻|忽然|头也不回地?)*"
         r"(?:沿着?[^，。！？\s]{1,8}?(?:向|往|朝)?|(?:向|往|朝)(?:着)?(?:东|南|西|北){1,2}(?:面|边|方|侧)?|从(?:后|前|侧)?门(?:口)?)?"
         r"(?:离开(?!的|前)|离场|走远|走出|走了|退了出去|退场|消失|不在(?:这里|场|了|屋里)|死了|倒地身亡|"
         r"跑(?:开|远|走|掉|去|进|出|向(?!你|我|这边)|了|(?=[，,]|$))|逃(?:跑|离|走|开|向|进|出|窜|脱|掉|了|去)|"
         r"冲[出进]|飞?奔(?:向(?!你|我|这边)|[入去]|(?=[，,]|$))|溜[走进]|钻进|躲进|拐进|"
         r"(?:走进|进入)(?=了?[^，,。！？\n]{0,16}(?:酒店|旅馆|客栈|酒馆|大堂|报社|邮局|教堂|银行|车站|医院|公寓)(?:[，,]|$)))")
_ACTION = (r"(?:轻声|低声|缓缓|开口|小声|突然|随即|微微|慢慢|又|也|转身|轻轻|压低声音|正在|正)*"
           r"(?:说(?!过|不定|起来)道?|回答|答道|问道|开口|接话|应声|反问|没有(?:立刻|马上)?(?:接话|回答)|"
           r"把|将|抬(?:起|头|手|眼)|点头|摇头|看(?:向|着|了)|望向|盯着|递给|走[近来进到]|"
           r"翻开|抽出|下车|带领|带着|领着|率领|停下脚步|蹲在|往前(?:挪了?|走了?)?[一两半]步|"
           r"没有(?:立刻|马上)?答话(?=[，,][^。！？]{0,40}(?:他|她)?(?:抬手|伸手|转身|点头|摇头))|"
           r"站在|站起身|坐在|推开|放下|掏出|伸(?:出|手)|皱(?:眉|起)|笑(?:了|着)|合上|接过|冲你|朝你|举[着起]|踮着脚|回头|回身|转过身|"
           r"(?:猛地)?转身(?=[，,])|听完|听到|听罢|目光一闪|走回来|跑回来|重新出现)")
_SUBJECT = re.compile(r"^(?:【旁白】\s*)?(?:站在你(?:们)?面前的|你(?:们)?(?:又|再次|终于|重新)?(?:面前的|看见|看到|眼前的))?"
                      r"(?:那个|这位|那位|这个|一名|一个)?"
                      r"(?P<name>她|他|" + _NAME + r")\s*(?:(?P<gone>" + _GONE + r")|" + _ACTION + r")")
_EXIT = re.compile(r"^[，,、\s]*(?:然后|随即|说完|说罢|随后)?[，,、\s]*" + _GONE)
_UNSAFE = re.compile(r"想起|信中|信上|纸条上|转述|据说|听说|仿佛|似乎|如果|假如|也许|或许|原本|昨晚|昨天|当年|曾经")
_NOT_NAME = re.compile(
    r"^(?:你|我|他|她|它|有人|众人|大家|对方|一个|一只|一阵|风|雨|雪|声音|窗外|门外|远处|身后|"
    r"当|在|从|正|刚|曾|之前|先前|此时|这时|眼前|随后|忽然|只见|等到|说完|没有|不|若|让|请|听|看)"
    r"|[的地了着过]|(?:没|不|也|正|想|要|还|曾|才|能|时|前|后)$")
_ROLE = r"女人|女子|女士|小姐|男人|男子|男士|先生|姑娘|女孩|男孩|年轻人|老人|" + kp_roles.WORDS
_DESCRIPTOR = r"(?:这|那|一)?(?:个|名|位)?(?:年轻|中年|年迈|年老)?"
_PERSON = re.compile(r"^" + _DESCRIPTOR + r"(她|他|对方|" + _ROLE + r")(?!们|的)")
_ROLE_NAME = re.compile(r"^" + _DESCRIPTOR + "(" + _ROLE + ")$")
_INTRODUCES_SELF = re.compile(
    r"^(?:【旁白】)?(?:那|这)?(她|他|女人|男人|女子|男子|女孩|男孩|年轻人)(?:[^“”「」『』。！？\n]{0,65})"
    r"(?:开口|说|说道|回答|答道)[：:，,\s]*[“「『](?:我叫|我的名字是)?"
    r"([一-鿿]{2,6})[。！]\2·[一-鿿·]{1,12}[。！][”」』]")
# An unnamed actor doing something on stage. A photograph or a description on
# a poster is not an actor, nor is a story about somebody doing it elsewhere.
_INTRO = re.compile(
    r"^(?:【旁白】)?(?:[^，。！？]{0,18}(?:上|边|前|旁|下|后|里|处|口|面))?"
    r"(?:有|站着|坐着|走来|来了|出现了)(?:一)?(?:个|名|位)(?:[^，。！？]{1,14}的)?"
    + _DESCRIPTOR + r"(?P<role>" + _ROLE + r")[，,]?\s*(?:正|一边)?"
    + _ACTION)
_PICTURE = re.compile(r"照片|画面|海报|图像|画像|纸上|屏幕|报纸|启事|视频|故事|新闻|记录|笔记|记得|听见|传闻")
_SEX = {"她": "女", "女人": "女", "女子": "女", "女士": "女", "姑娘": "女", "女孩": "女",
        "他": "男", "男人": "男", "男子": "男", "男士": "男", "男孩": "男", "先生": "男", "小姐": "女"}
_LEADER = re.compile(
    r"^(?:【旁白】)?(?:走在(?:最)?前面(?:的|那个|那人)|带队的|领头的)(?:你(?:们)?认得)?"
    r"(?:是|正是|——|，是)(" + _NAME + r")(?=[，,]|$)")
_POLICE_ARRIVED = re.compile(r"(?:警车(?:刚刚|已经|缓缓)?(?:停|驶来|开到)|(?:警察|警员|巡警)(?:赶到|到场|到达))")


def _cast(prose):
    narration = _QUOTES.sub("。", prose)
    # A responder on site reporting *into* a radio doesn't turn other actors
    # into remote callers. Keep the normal veto for voices from the radio.
    channels = re.sub(r"对着?对讲机(?:报|说|喊)", "", narration)
    if kp._REMOTE.search(channels) or re.search(r"电话|听筒|话筒|回想|梦中|视频|电台", channels):
        return
    last = None
    speech = False
    arrival = False
    for sentence in re.split(r"[。！？\n]+|(?=【(?:旁白|NPC[：:]))", narration):
        sentence = sentence.strip()
        if not sentence:
            continue
        led_by_officer, arrival = arrival, False
        tag = _TAG.match(sentence)
        if tag:
            speech = True
            last = tag[1]
            name, role = kp_roles.split_title(last)
            yield name, False, "", role
            continue
        if sentence.startswith("【旁白】"):
            speech = False
        if speech or _UNSAFE.search(sentence):
            last = None
            continue
        if not _PICTURE.search(sentence):
            arrival = bool(_POLICE_ARRIVED.search(sentence))
            leader = _LEADER.match(sentence) if led_by_officer else None
            if leader:
                last, explicit = kp_roles.split_title(leader[1])
                yield last, False, sentence, explicit or "警察"
                continue
        intro = _INTRO.match(sentence)
        if intro:
            if not _PICTURE.search(sentence[:intro.start("role")]):
                last = intro["role"]
                yield last, False, sentence, kp_roles.split_title(last)[1]
            continue
        match = _SUBJECT.match(sentence)
        if match:
            last = match["name"]
            if _PICTURE.search(last) or (match["gone"] and (
                    scene_travel._NON_EVENT.search(sentence[:match.end()])
                    or re.search("想|试图|差点|试着|要|还没|拒绝|假装|并不|不会|不肯|差一点", last))):
                last = None
                continue
            gone = bool(match["gone"] or any(_EXIT.match(part) for part in re.split("[，,]", sentence)[1:]))
            for name in re.split(r"(?<=..)[和与](?=..)", last):
                role = _ROLE_NAME.fullmatch(name)
                name, job = kp_roles.identity(role[1] if role else name, sentence)
                yield name, gone, sentence, job
        elif last and _EXIT.match(sentence):
            name, role = kp_roles.split_title(last)
            yield name, True, sentence, role
            last = None
        else:
            last = None


def _actions(prose):
    for name, gone, sentence, _ in _cast(prose):
        yield name, gone, sentence


def _subjects(prose):
    for name, gone, _ in _actions(prose):
        yield name, gone


def has_participants(prose):
    return next(_subjects(prose), None) is not None


class Dialogue:
    """A small checkpoint on a server-authored KP reply, independent of the model's summary."""
    def __init__(self, runtime, user_id, history):
        self.runtime = runtime
        self.user_id = user_id
        self.selected = None
        self.witness = None
        self.scenario = str(runtime.room_info.get("scenario_id") or "")
        self.epoch = runtime.room_info.get("dialogue_epoch")
        self.people = []
        self.tools = {}
        self.cue = None
        self.details = {}
        self.sightings = {}
        self.observed = []
        self.objects = {}
        self.exchanges = []
        self.bonds = {}
        self.players = {alias.casefold() for _, alias in kp_agency._aliases(dict(kp_agency._names(runtime.room_info)))}
        self.players.update(str(m.get("username") or "").casefold() for m in runtime.room_info.get("members", []))
        self.nodes = {}
        self.public_jobs = {}
        for npc in runtime.bundle.nodes_of("npc"):
            if npc.visibility == VISIBILITY_PUBLIC and (job := kp_roles.title_role(npc.title)):
                self.public_jobs[npc.id] = job
            for alias in kp._npc_names(npc):
                for spelling in {alias.casefold(), kp_roles.split_title(alias)[0].casefold()}:
                    choices = self.nodes.setdefault(spelling, [])
                    if npc not in choices:
                        choices.append(npc)
        previous = next((m for m in reversed(history) if isinstance(m, dict) and
                         (m.get("role") == "assistant" or m.get("compact"))), {})
        saved = previous.get("dialogue_state")
        if isinstance(saved, dict):
            if saved.get("scenario") == self.scenario and saved.get("epoch") == self.epoch:
                self.people = [dict(p) for p in saved.get("people", []) if isinstance(p, dict)]
                self._upgrade_roles(history)
                self.details = scene_travel.bound_details(runtime, saved)
                if isinstance(saved.get("sightings"), dict):
                    self.sightings = dict(saved["sightings"])
                self.objects = dict(saved.get("objects") or {})
                exchanges = saved.get("exchanges")
                bonds = saved.get("bonds")
                self.exchanges = [row for row in (exchanges[-24:] if isinstance(exchanges, list) else [])
                                  if isinstance(row, dict) and isinstance(row.get("heard"), list)
                                  and isinstance(row.get("said"), list)
                                  and all(isinstance(k, str) for k in row["heard"] + row["said"])]
                self.bonds = {key: row for key, row in (list(bonds.items())[-48:] if isinstance(bonds, dict) else [])
                              if isinstance(row, dict) and isinstance(row.get("events"), list)
                              and all(isinstance(k, str) for k in row["events"])}
        elif not self.epoch and previous and previous.get("graph_progress"):
            # Upgrade only immediately preceding, unchanged, attributable turns.
            self._recover(history)
        self.initial_people = [dict(p) for p in self.people]
        self.companions = []
        self._prune()

    def bind_scene(self, tools):
        self.tools = tools
        # Each PC can be in a different part of a street. The graph still governs
        # real travel, visibility, combat and tool permissions.
        actors = tools.get("scene_party") or []
        if tools.get("kp_moved"):
            tools.pop("scene_detail", None)
            self.selected = None
        # Resolve old checkpoints before a follower leaves the original spot.
        if any("detail" not in person for person in self.people):
            for person in self.people:
                if "detail" in person or person["place"] != self.place:
                    continue
                previous = scene_travel.detail_at(self.details, tools.get("scene_actor"), self.place)
                if not self.details or map_sightings.shared_detail(self.runtime, self.details, self.place, previous):
                    person["detail"] = previous
        for actor in actors:
            if tools.get("kp_moved"):
                self.details.pop(actor, None)
            elif tools.get("follow_detail"):
                self.details[actor] = [self.place, tools["follow_detail"]]
        # Carry only a previously encountered companion whom the movement engine
        # actually moved. An arbitrary NPC appearing at the destination is not one.
        if tools.get("kp_moved") and tools.get("trip_origin"):
            states = self.runtime.narrative.get("npc_state") or {}
            for person in self.initial_people:
                entry = states.get(person.get("id")) or {}
                if (person.get("gone") or person.get("place") != tools["trip_origin"]
                        or not entry.get("following") or entry["following"] not in actors
                        or entry.get("location") != self.place):
                    continue
                arrived = dict(person, place=self.place, at=self.place)
                arrived["detail"] = ""
                if self._valid(arrived):
                    self.people = [p for p in self.people if p.get("id") != arrived["id"]]
                    self.people.append(arrived)
                    self.companions.append(arrived)
        present = [p for p in self.people if self._nearby(p)]
        tools["local_contacts"] = [p["id"] for p in present if p.get("id")]
        tools["distant_contacts"] = [p["id"] for p in self.people if p.get("id") and not self._nearby(p)]
        tools["temporary_contacts"] = [p["name"] for p in present if not p.get("id")]
        tools["party_details"] = self.details
        map_sightings.confirm_follow(self)

    @property
    def place(self):
        return kp._speaker_location(self.runtime, self.user_id)

    def in_scene(self):
        return bool(self.selected or self.cue or self.objects or self.tools.get("scene_detail")
                    or any(p["place"] == self.place for p in self.people))

    def _recover(self, history):
        state = self.runtime.narrative
        if not self.place or (state.get("party_split") and
                              (state.get("party_locations") or {}).get(str(self.user_id)) != self.place):
            return
        key = kp_agency.progress_key(state)
        recent = []
        for index in range(len(history) - 1, max(0, len(history) - 7), -2):
            q, a = history[index-1:index+1]
            if not (key and isinstance(q, dict) and isinstance(a, dict) and q.get("role") == "user"
                    and a.get("role") == "assistant" and not a.get("compact") and a.get("graph_progress") == key
                    and isinstance(q.get("content"), str) and isinstance(a.get("content"), str)
                    and str((q.get("speaker") or {}).get("user_id")) == str(self.user_id)):
                break
            recent.append((q["content"], a["content"]))
        for question, answer in reversed(recent):
            self.observe(question, answer)

    def _upgrade_roles(self, history):
        """Old checkpoints may lack a role. Enrich existing contacts, never add or move one."""
        pending = [p for p in self.people if p.get("name") and "roles" not in p and not p.get("gone")]
        if not pending:
            return
        progress = kp_agency.progress_key(self.runtime.narrative)
        for turn in reversed(history[-24:]):
            if not isinstance(turn, dict) or turn.get("role") != "assistant" or turn.get("compact"):
                continue
            saved = turn.get("dialogue_state") or {}
            if saved.get("scenario") != self.scenario or saved.get("epoch") != self.epoch:
                break
            unchanged = (progress and turn.get("graph_progress") == progress
                         and not self.runtime.narrative.get("party_split") and not saved.get("details"))
            for name, gone, _, role in _cast(turn.get("content") or ""):
                if not role or gone or _ROLE_NAME.fullmatch(name):
                    continue
                matches = [p for p in pending if name in public_aliases(p)]
                if len(matches) != 1 or matches[0].get("roles"):
                    continue
                p = matches[0]
                witnessed = any(old.get("place") == p.get("place") and old.get("detail") == p.get("detail")
                                and not old.get("gone") and name in public_aliases(old)
                                and old.get("id") == p.get("id") for old in saved.get("people", [])
                                if isinstance(old, dict))
                # Earlier clients skipped the whole paragraph if a rescuer used
                # a radio. Accept its full name only with unchanged scene evidence.
                if witnessed or (unchanged and name == p["name"] and not p.get("detail") and p.get("place") == self.place):
                    p["roles"] = [role]
        for p in pending:
            p.setdefault("roles", [])

    def _valid(self, person):
        if not person.get("id"):
            return True
        npc = self.runtime.bundle.node(person["id"])
        entry = (self.runtime.narrative.get("npc_state") or {}).get(person["id"]) or {}
        return (npc and npc.visibility != VISIBILITY_KP_ONLY and entry.get("location") == person.get("at")
                and not kp.npc_unavailable(entry)
                and (self.runtime.node_visible(npc.id) or entry.get("visible") is True))

    def _prune(self):
        state = self.runtime.narrative
        occupied = set((state.get("party_locations") or {}).values()) | {self.place}
        self.objects = {k: v for k, v in self.objects.items() if v in occupied}
        self.people = [p for p in self.people if (p.get("place") in occupied or p.get("gone")) and p.get("name")
                       and p["name"].casefold() not in self.players and self._valid(p)]
        for person in self.people:
            if person.get("id") in self.public_jobs and not kp_roles.roles(person):
                person["roles"] = [self.public_jobs[person["id"]]]

    def _nearby(self, person):
        return not person.get("gone") and map_sightings.same_spot(
            person, self.place, self.tools.get("scene_detail"), shared=not self.details)

    def status(self, npc, place):
        person = next((p for p in self.people if p.get("id") == npc.id and self._valid(p)), None)
        if person and place:
            return "present" if place == self.place and self._nearby(person) else "away"
        return None

    def conflicts(self, prose):
        """An inquiry about somebody cannot become proof they spoke in person."""
        for name, gone in _subjects(prose):
            if gone or self.speaking_as(name):
                continue
            for npc in self.nodes.get(name.casefold(), []):
                if kp.npc_presence(self.runtime, npc, self.place, self) != "present":
                    return True
            same_name = [p for p in self.people if name in public_aliases(p)]
            if same_name and not any(self._nearby(p) for p in same_name):
                return True
        return False

    def _pronoun(self, word):
        options = [p for p in self.people if self._nearby(p) and self._valid(p)]
        sex = _SEX.get(word)
        if sex:
            known = [p for p in options if p.get("sex") == sex]
            return known or [p for p in options if not p.get("sex")]
        focused = [p for p in options if p.get("focus")]
        return focused or options

    def local_job(self, role):
        return [p for p in self.people if self._nearby(p) and self._valid(p) and role in kp_roles.roles(p)]

    def speaking_as(self, title):
        """The reply can use the same job title already resolved to this interlocutor."""
        if not self.selected or not title:
            return False
        job = kp_roles.address(title, True)
        return bool(job and job[0] in kp_roles.roles(self.selected)
                    and self._nearby(self.selected) and self._valid(self.selected))

    def resolve(self, target, exact):
        """Bind a temporary or descriptive name. Return a clarification only on a conflict."""
        ref = _PERSON.match(target)
        job = kp_roles.address(target, exact)
        if ref and not exact and not job and kp_roles.address(ref[1], True):
            return None
        if job:
            role, length = job
            matches = self.local_job(role)
        elif ref and (not exact or ref.end() == len(target)):
            matches = self._pronoun(ref[1])
            length = ref.end()
        else:
            label, occupation = kp_roles.split_title(target) if exact else (target, None)
            nearby = [p for p in self.people if self._nearby(p) and self._valid(p)]
            lengths = [(len(alias), p) for p in nearby if not occupation or occupation in kp_roles.roles(p)
                       for alias in public_aliases(p) if (label.casefold() == alias.casefold() if exact else
                       target.casefold().startswith(alias.casefold()))]
            length = max((n for n, _ in lengths), default=0)
            matches = [p for n, p in lengths if n == length]
        if not exact and kp._ABOUT.match(target[length:]):
            return None
        if len(matches) == 1:
            self.selected = matches[0]
            return None
        if matches or (ref and not job):
            return "你想问的是哪一位？可以说名字或描述一下对方。"
        if any((job and job[0] in kp_roles.roles(p)) or target.startswith(p["name"]) for p in self.people):
            return "你环顾四周，没有看到要问的人。要先找人，还是向在场的人打听？"
        if job:
            return "你想找的人目前还没确认在场。要先找找看吗？"
        return None

    def select_node(self, npc, alias):
        person = next((p for p in self.people if p.get("id") == npc.id), None)
        if person:
            self.selected = person
        elif re.fullmatch(_NAME, alias):
            # The graph already established presence. Use the matched public alias only,
            # and wait for KP's reaction before recording a continuing conversation.
            entry = (self.runtime.narrative.get("npc_state") or {}).get(npc.id) or {}
            self.selected = dict(name=alias, id=npc.id, place=self.place, at=entry.get("location"),
                                 detail=self.tools.get("scene_detail") or "")

    def observe(self, request, prose):
        """Accept stage directions from reviewed public KP prose only, before voice tags are stripped."""
        self.witness = None
        self.observed = []
        self._prune()
        place = self.place
        if not place or not prose or kp._REMOTE.search(request) or kp._RECAP.search(request):
            return
        actor = self.tools.get("scene_actor")
        if actor and (self.tools.get("detail_request") or self.tools.get("leave_detail")):
            member = scene_travel.card_members(self.runtime.room_info).get(str(self.user_id), {})
            name = (member.get("character_card") or {}).get("name")
            if scene_travel.confirmed_detail(self.tools, prose, name):
                if self.tools.get("leave_detail"):
                    self.details.pop(actor, None)
                    self.tools.pop("scene_detail", None)
                else:
                    spot = self.tools["detail_request"]
                    self.details[actor] = [place, spot]
                    self.tools.update(scene_detail=spot, follow_detail=spot)
        self.cue = scene_travel.follow_cue(self.runtime, prose)
        self.objects.update(scene_travel.witnessed_objects(self.runtime, _QUOTES.sub("。", prose)))
        # A repeated first + full name in an explicit self-introduction links the
        # description to later named actions, without revealing hidden graph names.
        introduction = _INTRODUCES_SELF.match(prose.strip())
        if introduction and not _UNSAFE.search(introduction[0]):
            candidates = self._pronoun(introduction[1])
            if len(candidates) == 1 and not candidates[0].get("id") and _ROLE_NAME.fullmatch(candidates[0]["name"]):
                candidates[0]["introduced"] = introduction[2]
                self.observed.append((dict(candidates[0]), ""))
        active = []
        for name, gone, sentence, job in _cast(prose):
            if name in ("她", "他"):
                antecedent = active[-1] if active else self.selected
                options = ([antecedent] if antecedent and antecedent.get("sex") in (None, _SEX[name])
                           and not antecedent.get("gone") else self._pronoun(name))
                if len(options) != 1:
                    continue
                person = options[0]
                if not self._valid(person) or person["place"] != place:
                    continue
                if person not in self.people:
                    self.people.append(person)
                person["sex"] = _SEX[name]
            else:
                # Reuse a role or short name only when there is one possible
                # referent at this exact spot. A second officer is not Bill.
                if job and _ROLE_NAME.fullmatch(name):
                    local = self.local_job(job)
                    if len(local) > 1:
                        if self.selected not in local:
                            continue
                        name = self.selected["name"]
                    elif local:
                        name = local[0]["name"]
                elif "·" not in name:
                    local = [p for p in self.people if self._nearby(p) and "·" in p["name"]
                             and p["name"].split("·")[0] == name]
                    if len(local) == 1 and name.casefold() not in self.nodes:
                        name = local[0]["name"]
                nodes = self.nodes.get(name.casefold(), [])
                if (name.casefold() in self.players or len(nodes) > 1
                        or (not nodes and _NOT_NAME.search(name))):
                    continue
                npc = nodes[0] if nodes else None
                prior = next((p for p in self.people if (p.get("id") == npc.id if npc else
                              p["name"] == name and p["place"] == place)), None)
                if not prior:
                    prior = next((p for p in self.people if p["place"] == place and p.get("introduced") and
                                  (p["introduced"] == name or npc and p["introduced"] in kp._npc_names(npc))), None)
                if not prior and "·" in name and not npc:
                    prior = next((p for p in self.people if self._nearby(p) and not p.get("id")
                                  and p["name"] == name.split("·")[0]), None)
                jobs = kp_roles.roles(prior) if prior else set()
                job = job or (self.public_jobs.get(npc.id) if npc else None)
                if job:
                    jobs.add(job)
                if prior and prior["name"].startswith(name + "·"):
                    name = prior["name"]
                person = {"name": name, "place": place, "roles": sorted(jobs)}
                if npc:
                    entry = (self.runtime.narrative.get("npc_state") or {}).get(npc.id) or {}
                    person.update(id=npc.id, at=entry.get("location"))
                    if not self._valid(person):
                        continue
                if prior:
                    if prior.get("introduced") and prior["name"] == name:
                        person["introduced"] = prior["introduced"]
                    self.people.remove(prior)
                    if prior in active:
                        active.remove(prior)
                sex = _SEX.get(name) or (prior or {}).get("sex")
                if sex:
                    person["sex"] = sex
                self.people.append(person)
            person["gone"] = gone
            person["detail"] = self.tools.get("scene_detail") or ""
            # Only a witnessed move by this subject establishes their new spot.
            # Pointing at an alley or mentioning it never moves the whole cast.
            spot = (self.cue or {}).get("detail")
            if (spot and not gone and spot in sentence and
                    re.search(r"(?:走进|进入|拐进|钻进|转入|迈进|踏进)[^，。！？]{0,16}" + re.escape(spot), sentence)):
                person["detail"] = spot
            self.observed.append((dict(person), sentence))
            if not gone and person not in active:
                active.append(person)
        if (self.cue and self.cue.get("detail") and scene_travel._ROOM_DETAIL.fullmatch(self.cue["detail"])
                and not any(p.get("detail") == self.cue["detail"] for p in active)):
            self.cue = None
        if active or self.selected:
            focus = active[0] if len(active) == 1 else self.selected if not active else None
            # Only this turn can establish who "my father" refers to. A previous
            # turn's focus or a generic role such as "女人" is not a durable name.
            if focus and self._nearby(focus):
                name = focus.get("introduced") or focus["name"]
                if not _ROLE_NAME.fullmatch(name) and name.casefold() not in self.players:
                    self.witness = name
            for person in self.people:
                if self._nearby(person):
                    person["focus"] = person is focus and not person.get("gone")

    def checkpoint(self):
        self._prune()
        point = {"scenario": self.scenario, "epoch": self.epoch, "people": self.people[-16:]}
        if self.bonds:
            point["bonds"] = self.bonds
        if self.exchanges:
            point["exchanges"] = self.exchanges
        if self.details:
            point["details"] = self.details
        if self.sightings:
            point["sightings"] = self.sightings
        if self.objects:
            point["objects"] = dict(list(self.objects.items())[-16:])
        lead = self.tools.get("scene_actor")
        if self.tools.get("kp_moved") and lead and self.tools.get("trip_origin") != self.place:
            point["trail"] = dict(origin=self.tools.get("trip_origin"), target=self.place, lead=lead)
        elif self.tools.get("follow_detail"):
            point["trail"] = dict(origin=self.place, detail=self.tools["follow_detail"], lead=lead)
        elif self.cue:
            point["trail"] = dict(origin=self.place, **self.cue)
        if point.get("trail") and self.tools.get("origin_detail"):
            point["trail"]["origin_detail"] = self.tools["origin_detail"]
        return point
