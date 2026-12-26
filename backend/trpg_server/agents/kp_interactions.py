"""Small, scene-scoped memories of *public* conversations, carried by dialogue checkpoints.

Nothing here grants a clue, moves an actor, or adjudicates a player's claim. An
exchange belongs to the active card, not to the party or to a name in the text.
"""
from __future__ import annotations

import hashlib
import json
import re

from trpg_server.agents import kp_continuity as kp, scene_travel
from trpg_server.agents.case_record import time_change
from trpg_server.agents.tools.private_intel import bindings

_REPLAY = re.compile(r"复述|原话|重讲|再讲|重新说|再说(?:一下|一次|一遍)|重说|回顾|没听清|没听见|没看清|从头讲|一字不漏|详细(?:点|些|说|讲|介绍|描述|再)|仔细说|重复一遍|再描述|说完整|逐字")
_EXCEPTION = re.compile(r"拿出|递给|出示|展示|摊开|对质|指认|指着|核对|对比|质问|威胁|加钱|证据|新线索|重新搜|换个|换一种|再检查|检定|暗骰|私下|耳语|悄悄|单独|偷偷|只告诉|低声")
_QUESTION = re.compile(r"[?？]|询问|打听|问|哪里|在哪|怎么|谁|何时|什么|几[时点]|有没有|多少|是否|为什么|哪儿|哪[一条个]|能否|可否")
_LOOK = re.compile(r"^(?:我|再|想|要|也|去|仔细|重新)*(?:看看|环顾|查看|观察|打量|看一看|看|检查|瞧瞧|瞧)(?:一下|了)?")
_DIRECT = re.compile(r"^(?:我|再|还|想|要|继续|也|又|来|麻烦|请问|请|能否|能不能|告诉我|请教|询问|打听|问问|问|一下|一遍|说)+")
_ROUTINE = re.compile(r"^(?:我|先|想|要|再|轻轻|慢慢|小心地?)*(?:点头|摇头|坐下|站起|起身|伸手|抬头|转身|敲门|推门|关门|开门|拿起|放下|收起|戴上|摘下|道谢|打招呼|看向|看看|走近)")
_INTENSE = re.compile(r"追逐|逃跑|突袭|追赶|抓捕|强行|拔枪|开枪|攻击|战斗|搏斗|挣脱|拦截|夺下|逮捕")
_TENSE = re.compile(r"血迹|黑暗|脚步声|敲门声|异响|失踪|尸体|怪物|尖叫|恐惧|惊恐|恐怖|诡异|黑影|低语|熄灭|跟踪")
_BLOCK = re.compile(r"没能|未能|没听到|没听见|没理会|没回应|听不见|没说出口|没有回答|检定失败|尚未|未确认|请先|先做.*检定|掷骰|听不清|说不出")
_PRESSURE = re.compile(r"威胁|恐吓|胁迫|要挟|不然我就|否则我就|否则别怪|不说就|再不说|给我老实|信不信我|别逼我")
_POLITE = re.compile(r"道歉|抱歉|对不起|赔礼|向你致歉")
_PROMISE = re.compile(r"我保证|我答应|我承诺|我发誓|我一定会")
_KIND = re.compile(r"谢谢|感谢|多谢|道谢|我来帮你")
_NON_ACT = re.compile(r"假如|要是|如果|听说|别人说|有人说|据说|是不是|(?:没|没有|不|并非|别|不会|从未|不想|打算|准备|想要)(?:再|过|去)?(?:威胁|恐吓|胁迫|要挟|道歉|答应|保证)|(?:他|她|有人|谁)(?:在|曾经|曾)?(?:威胁|恐吓|答应)")
_SPOKEN = re.compile(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"')
_SEGMENT = re.compile(r'[^。！？\n]+[。！？]*')
_TOKEN = re.compile(r"\w+|(?<=\d)[.．:：/／\-－—,，](?=\d)")
_PRIVATE = re.compile(r"耳语|私下|单独|只告诉|悄悄|小声|低声|传纸条|只有你|只有我|独自|暗骰|^/")
_ACT_TO = re.compile(r"^我?(?:(?:直接|当面)?(?:威胁|恐吓|要挟|感谢|谢谢)(?P<object>[^，、。！？：\s]{1,15})|"
                     r"(?:向|跟|对)(?P<target>[^，、。！？：\s]{1,15}?)(?:赔礼道歉|道歉|道谢|承诺|保证))(?=[，。！：\s]|$)")
_SCOPE_LIMIT = 24


def _id(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, default=str).encode()).hexdigest()[:20]


def _norm(text):
    return "".join(_TOKEN.findall(text.casefold()))


def address(request):
    """Resolve an explicit social action through the usual in-scene checks."""
    match = _ACT_TO.match(request)
    if match and not _NON_ACT.search(request):
        target = match["object"] or match["target"]
        if not re.search(r"你|我|大家|所有人|在场|们|的话|一下|过|了|的", target):
            return "对" + target + "说"
    return request


def _facet(question, name):
    """Canonicalize courtesies, not evidence, times, people, polarity or quantities."""
    address = kp._ADDRESS.search(question)
    if address:
        question = question[address.end():]
    q = _DIRECT.sub("", _norm(question))
    if name and q.startswith(name):
        q = _DIRECT.sub("", q[len(name):])
    elif name and kp._ASK_DIRECT.search(question):
        q = re.sub(r"^(?:他|她|对方)(?!们|的)", "", q)
    q = re.sub(r"(?:啊|吧|呢|呀|吗|么呢)+$", "", q)
    q = re.sub(r"在哪儿|在哪里|在什么地方|(?:该|要)?(?:怎么|如何)走|位置在哪|在哪", "在哪", q)
    q = re.sub(r"^(?:怎么去|如何去|去)(.+?)(?:在哪)?$", r"\1在哪", q)
    q = re.sub(r"什么时候|几点钟|什么时间", "何时", q)
    q = re.sub(r"几点(?=开|关|到|离|出|走|来|回|$)", "何时", q)
    return q if 2 <= len(q) <= 80 else ""


def _speaker_key(person, location):
    if not person:
        return ""
    if person.get("id"):
        return _id("node", person["id"])
    # A name introduced by the KP has meaning here, a bare pronoun does not.
    name = person.get("introduced") or person.get("name") or ""
    if not name or name in ("他", "她", "对方", "女人", "男人", "老人", "女士", "先生"):
        return ""
    return _id("local", location, person.get("detail"), name.casefold())


def _event(request):
    if _NON_ACT.search(request) or re.search(r"(?:谁|他|她|有人|其他人|你|对方|他们).{0,5}(?:威胁|恐吓|道歉|承诺|保证)", request):
        return ""
    if _QUESTION.search(request) and re.search(r"(?:曾经|当时|之前|有[人没]|怎么|何时|什么|为什么|谁|是不是)", request):
        return ""
    for pattern, label in ((_PRESSURE, "曾施压"), (_POLITE, "曾道歉"), (_PROMISE, "曾作口头承诺"), (_KIND, "曾表达善意")):
        if pattern.search(request):
            return label
    return ""


def _units(text):
    """Only split plain speech or one balanced quote, never mixed quotes."""
    for line in text.splitlines():
        marker = kp._MARK.match(line)
        tag = marker.group().strip() if marker else ""
        body = line[marker.end():] if marker else line
        if not body.strip():
            continue
        left = right = ""
        speech = _SPOKEN.search(body) if "NPC" in tag else None
        if speech and speech.end() == len(body) and not any(c in body[:speech.start()] for c in '“”「」『』"'):
            left, body, right = body[:speech.start()+1], body[speech.start()+1:-1], body[-1]
        parts = _SEGMENT.findall(body)
        if any(c in body for c in '“”「」『』"') or "".join(parts) != body or not parts:
            parts = [body]
        yield tag, left, parts, right


def _fingerprint(tag, sentence):
    body = re.sub(r"\s+", "", sentence).rstrip("。")
    if len(body) < 6:
        return ""
    return _id(tag.replace("：", ":") if "NPC" in tag else "", body)


def pacing(request, *, arrival=False, person=False, repeated=False, joint=False):
    if repeated:
        return "同一证人或地点的这件事已公开答过，发问者当时在场。无变化只用一句短答确认核心事实，有新情况只补差异；不再铺景、复述前因、重复检定或提及其他玩家的私事。"
    if _REPLAY.search(request) or kp._RECAP.search(request):
        return "按要求复述自己已听到的内容，分清亲见、证词和猜测；不要替其他人补齐私下经历。"
    if joint:
        return "合并镜头只描述一次共同变化，每个未决动作各给一个落点。"
    if _INTENSE.search(request):
        return "动作紧迫，短句交代眼前阻力、可观察的即时后果。遇到未决检定就停。"
    if person:
        return ("以对方当下的意图和已知范围作答，先给一句符合其身份的台词，必要时加一个动作。"
                "普通问答、澄清和补充姓名直接接话。只有新增诉求遇到实质阻力、主动行骗或施压才考虑社交检定。"
                "听过传闻不等于亲见；沉默或说谎要有动机。")
    if _TENSE.search(request) or arrival:
        return "先交代空间或可感知的变化，必要时用一处有来源的声音或光影形成反差，给玩家留白。关键发现可展开，不为营造恐怖虚构线索、异象或感受。"
    if len(request) < 36 and _ROUTINE.search(request):
        return "这是单个小动作，有明确结果时只写一两句就停，不凑段落；无风险无阻力不检定。"
    return "先给这次行动带来的变化；没有新内容就简短确认，关键发现或危机才展开。不替调查员推理。"


class Interactions:
    """Only evidence of actual public exchanges is retained, never invented NPC beliefs."""
    def __init__(self, dialogue, request, attendance):
        self.dialogue = dialogue
        self.request = request
        self.person = dialogue.selected or {}
        self.name = str(self.person.get("introduced") or self.person.get("name") or "")
        self.place = dialogue.place
        self.scene = _id(self.place, attendance.detail)
        self.npc = _speaker_key(self.person, self.place)
        self.audience = []
        self.actor = ""
        self.topic = ""
        self.previous = []
        self.contact = None
        self.recap = bool(_REPLAY.search(request) or kp._RECAP.search(request))
        self.joint = request.startswith("【联合行动】")
        self.scoped = bool(self.recap or self.person or self.joint or _EXCEPTION.search(request) or _PRIVATE.search(request)
                           or _QUESTION.search(request) or kp._REMOTE.search(request)
                           or dialogue.tools.get("kp_moved"))
        info = dialogue.runtime.room_info
        members = scene_travel.card_members(info)
        keys = scene_travel.party_keys(info, dialogue.runtime.narrative)
        if (self.joint or self.recap or not self.place or not attendance.place
                or kp._REMOTE.search(request) or dialogue.tools.get("kp_moved")
                or _PRIVATE.search(request)):
            return
        unavailable = {name for name, flags in attendance.conditions if set(flags) & {"昏迷", "濒死", "死亡"}}
        cards = bindings(info)
        for uid, member in members.items():
            key = keys.get(uid)
            name = str(member["character_card"]["name"]).strip()
            if (scene_travel.actor_place(dialogue.runtime.narrative, key) == self.place
                    and scene_travel.detail_at(dialogue.details, key, self.place) == attendance.detail
                    and name not in unavailable and attendance.present.count(name) == 1):
                token = _id(uid, cards[uid])
                self.audience.append(token)
                if uid == str(dialogue.user_id):
                    self.actor = token
        if not self.actor:
            return
        if self.npc:
            self.contact = dialogue.bonds.get(_id(self.npc, self.actor))
        if _EXCEPTION.search(request):
            return
        ask = _QUESTION.search(request)
        if not ask and not _LOOK.match(request):
            return
        q = _facet(request, self.name.casefold()) if ask else _norm(_LOOK.sub("", request))
        if not q or (not self.npc and (kp._ADDRESS.search(request) or kp._ASK_DIRECT.search(request))):
            return
        self.topic = _id(self.scene, self.npc, "ask" if ask else "look", q)
        self.scoped = True
        self.previous = [entry for entry in dialogue.exchanges if entry.get("key") == self.topic
                         and self.actor in entry.get("heard", [])]

    def directive(self):
        result = pacing(self.request, person=bool(self.person), arrival=self.dialogue.tools.get("kp_moved"),
                        repeated=bool(self.previous), joint=self.joint)
        if self.contact and self.contact.get("events"):
            result += (" 交谈对象本人和发问者有过直接接触。" + "、".join(self.contact.get("events", []))
                       + "。这些是发问者过去对本人的举动，只影响此人对这张角色卡的口吻、戒心和合作意愿。"
                         "道歉不抹掉经历，承诺不代表已兑现；依剧本性格与动机判断，不给同伴套用。")
        elif self.contact:
            result += " 此人已和发问者当面交谈过，维持原有称呼和态度，不重新自我介绍。"
        elif self.npc and self.actor:
            result += " 只按此人亲历的言行形成对发问者的印象，别把他人的恩怨安到此人身上。"
        return result

    def trim(self, text):
        # A model may paraphrase freely. Only discard *identical* units in the
        # same question's reply. Never fuzzy-delete a new date, negation or fact.
        if (not self.previous or self.dialogue.place != self.place or _PRIVATE.search(text)
                or time_change({}, text) or any(kp._MARK.fullmatch(line) for line in text.splitlines())):
            return text
        seen = {token for prior in self.previous for token in prior.get("said", ())}
        lines = []
        changed = False
        for tag, left, sentences, right in _units(text):
            keep = []
            for sentence in sentences:
                fp = _fingerprint(tag, sentence)
                if fp and fp in seen:
                    changed = True
                else:
                    keep.append(sentence)
            if keep:
                lines.append(tag + left + "".join(keep) + right)
            elif len(left) > 1:
                # Don't discard a new action just because its trailing quote
                # is old, or leave a dangling speech cue such as “他补充说：”.
                return text
        if not changed:
            return text
        if lines:
            return "\n".join(lines).strip()
        if len(text) <= 38:
            return text
        # Prefer the witness's own short answer when it stands on its own.
        # Don't extract a phrase from a longer account with qualifications.
        if self.npc:
            spoken = [(tag, left, parts, right) for tag, left, parts, right in _units(text)
                      if "NPC" in tag]
            if len(spoken) == 1:
                tag, left, parts, right = spoken[0]
                if len(parts) == 1 and len(parts[0]) <= 28:
                    return tag + left + parts[0] + right
        return "对方的回答和之前一致。" if self.npc else "你确认了一遍，情况没变。"

    def record(self, prose):
        if (not self.actor or not prose or self.dialogue.place != self.place or _BLOCK.search(prose)
                or _PRIVATE.search(prose) or any(kp._MARK.fullmatch(line) for line in prose.splitlines())):
            return
        if self.npc:
            if not self.dialogue._nearby(self.person) or not self.dialogue.witness or self.dialogue.witness != self.name:
                return
            bond = _id(self.npc, self.actor)
            contacts = self.dialogue.bonds
            previous = contacts.pop(bond, {})
            event = _event(self.request)
            events = list(previous.get("events", []))
            if event:
                events = [item for item in events if item != event] + [event]
            contacts[bond] = {"events": events[-4:]}
            if len(contacts) > 48:
                contacts.pop(next(iter(contacts)))
        if not self.topic or (not self.npc and self.dialogue.witness):
            return
        tokens = [_fingerprint(tag, part) for tag, _, sentences, _ in _units(prose) for part in sentences]
        row = {"key": self.topic, "heard": self.audience, "said": [t for t in tokens if t][:10]}
        exchanges = self.dialogue.exchanges
        if self.previous:
            last = self.previous[-1]
            if set(last["heard"]) == set(row["heard"]):
                row["said"] = list(dict.fromkeys(last["said"] + row["said"]))[-12:]
                exchanges.remove(last)
        exchanges.append(row)
        del exchanges[:-_SCOPE_LIMIT]
