"""Shared, physical changes to a scene. These never unlock a graph edge or a clue.

Keep only a small vocabulary of confirmed changes in the existing dialogue
checkpoint. A summary, a player's intention or an NPC's claim is not evidence.
"""
from __future__ import annotations

import logging
import re
from functools import cached_property
from pathlib import Path

from trpg_server.agents import case_record, kp_agency, kp_continuity as kp, scene_travel
from trpg_server.agents.narrative import ledger
from trpg_server.json_store import read_json

log = logging.getLogger(__name__)


def legacy_turns(runtime, room_dir, messages=None):
    """Join old public replies to actual server turns, never by message proximity.

    Reuse the branch/id convention of case_record._clock_event. Messages without
    a verified speaker, a matching branch or an event location cannot assign facts.
    """
    if not room_dir:
        return
    directory = Path(room_dir)
    info = runtime.room_info
    branch = "case:" + case_record._id(info.get("scenario_id"), info.get("dialogue_epoch"))
    try:
        events = ledger.read_ledger_events(directory, limit=ledger.MAX_KEYFRAME_EVENTS)
        places = {e["id"]: e["location_id"] for e in events
                  if e.get("source") == "system" and e.get("kind") == "dialogue"
                  and isinstance(e.get("id"), str) and isinstance(e.get("location_id"), str) and e["location_id"]}
        if not places:
            return
        if messages is None:
            messages = read_json(directory / "messages.json", default=[])
    except (OSError, ValueError):
        log.warning("Cannot reconstruct legacy scene turns", exc_info=True)
        return
    if not isinstance(messages, list):
        return
    players = {}
    replies = {}
    for row in messages:
        if not isinstance(row, dict) or not isinstance(row.get("content"), str):
            continue
        meta = row.get("metadata")
        if not isinstance(meta, dict) or any(row.get(k) or meta.get(k) for k in (
                "private", "target_role", "revealed_to", "prop_id", "direct_message", "deleted", "retracted")):
            continue
        if row.get("type") == "player" and meta.get("chat_target") == "kp":
            if row.get("sender_id") is not None and row.get("id"):
                players[str(row.get("id"))] = row
            continue
        quotes = meta.get("reply_quotes")
        request = meta.get("aiRequestId")
        if not (row.get("type") == "kp" and request and isinstance(quotes, list)
                and len(quotes) == 1 and isinstance(quotes[0], dict) and quotes[0].get("id")):
            continue
        source = players.get(str(quotes[0]["id"]))
        if source:
            quote = quotes[0]
            excerpt = " ".join(source["content"].split())
            if ("excerpt" in quote and quote["excerpt"] != excerpt[:120] + ("…" if len(excerpt) > 120 else "")
                    or quote.get("character") and quote["character"] != source["metadata"].get("speaker_character")):
                continue
            key = "turn_" + case_record._id(branch, str(source["sender_id"]), str(request))
            if key in places:
                replies.setdefault(key, (row, source, places[key]))
    for key in places:
        if key in replies:
            yield replies[key]


# Canonical name, related terms, completed change, work, and observed result.
# Use a separate name per door. An open front door says nothing about the back.
_READY = {}
_WORK = {}
_AFTER = {}
_BEFORE = {}
_LABELS = {}


def _register(aliases, status, task, completed):
    name = aliases.split("|")[0]
    for word in aliases.split("|"):
        _LABELS[word] = name
    _READY[name] = status
    _WORK[name] = re.compile(task)
    _AFTER[name] = re.compile(rf"(?:{completed})")
    _BEFORE[name] = re.compile(rf"(?:{completed})(?<!在)(?:了|一|两|那|这|块|把|架|根|座|扇|好|稳|牢|的)*$")


_register("梯子|木梯|长梯|竹梯|绳梯|铁梯", "已架好", r"架|搭|支起|固定",
          r"(?:架|搭|支)(?:稳|好|起|设好|牢|上|在|了|着)|放稳|靠稳|固定好")
_register("木板|板子|跳板|长板|门板|踏板", "已铺好", r"铺|搭|架|固定|垫",
          r"(?:铺|搭|架|垫)(?:稳|好|起|牢|平|上|住|在|了|着)|固定好")
_register("木桥|便桥|绳桥|吊桥|小桥|木板桥", "已搭好", r"搭|架|修建",
          r"(?:搭|架|修)(?:好|起|成|设好|完|在|了)")
_register("绳索|绳子|麻绳|缆绳|安全绳", "已固定", r"系|绑|拴|固定|捆",
          r"(?:系|绑|拴|捆|扎)(?:紧|牢|好|实|住|在|上|了)|固定")
_register("路障|障碍物|障碍|堵路的石块", "已清除", r"清|移|搬|挪",
          r"清(?:除|空|完|理干净)|(?:挪|移|搬)(?:走|开|掉)|扫除")
for _door in ("前门", "后门", "正门", "大门", "侧门", "铁门", "木门", "房门", "暗门", "石门", "门"):
    _register(_door, "已打开", r"开|撬|解锁|破门", r"推开|打开|撞开|踹开|撬开|敞开|开启|拉开|开着|开了")
_THING = re.compile("(?:" + "|".join(sorted(_LABELS, key=len, reverse=True)) +
                    r")(?!把手|铃|牌|框|槛|口|外|边|后|前|缝|卫|廊|锁孔)")
_UNSAFE = re.compile(
    r"假如|倘若|如果|要是|只要|即便|一旦|计划|打算|准备|正在|试图|想要|尝试|需要|必须|得先|还得|请|"
    r"只需|建议|不妨|考虑|将要|尚待|(?:可以|想|要|让)(?:先|把|将|你|架|搭|铺|固定|尝试|用|解开|打开)|仍需|只等|就能|"
    r"没有|没能|没法|不能|无法|尚未|还没|并未|未能|不曾|未曾|失败|差点|能否|是否|也许|可能|似乎|仿佛|"
    r"说|声称|转述|照片|想起|听到|回忆|记得|曾经|原本|昨天|视频|隔壁|别处|[?？]|"
    r"并没|还未|没(?:搭|架|铺|打|开|解|绑|系|固定|清|搬|断|坏|松|被)|不会|并非|未完|"
    r"检定|判定|的话|一条缝|一半|另一|第二[扇架块根]")
_REMOVED = re.compile(r"拆(?:除|掉|走|下|了)|取[走下]|拿[走下]|搬走|收(?:走|回|起)|撤(?:掉|走|下)|冲(?:走|垮)|"
                      r"坍塌|倒塌|倒了|塌了|断(?:裂|了|开|掉)|[折刮扯踩砍剪割崩]断|损坏|坏了|松(?:了|脱|动)|滑落|移走|挪走|吹倒|踢翻|"
                      r"卸下|解(?:开|下)|不见了|摧毁|被毁")
_CLOSED = re.compile(r"锁上|锁住|上锁|落锁|反锁|锁死|关上|关了|关紧|合上|紧闭|关闭")
_UNLOCKED = re.compile(r"锁(?:头|芯)?(?:已|经|被|顺利|成功|彻底|重新|给|你|他|她|撬|解|打|拧|扭|的|了)*开|解锁|开了锁")
_PREFIX = re.compile(r"^(?:的|已(?:经)?|都|被|也|刚刚?|终于|顺利|稳稳(?:当当)?地?|牢牢地?|成功地?|重新|给|就|又|你|他|她|们|完全|还|依然|正|仍然|仍)*")
_RISK = re.compile(
    r"损坏|裂|腐|朽|破损|湿|滑|松|断|狭窄|窄|晃|摇|倾斜|不稳|塌|冲|大风|狂风|暴风|风雨|涨潮|潮水|浪|"
    r"负重|超重|搬运|抬着|重物|承重|背着|抱着|伤|中毒|追|逃|赶|敌|攻击|战斗|陷阱|受阻|封锁|限时|"
    r"黑暗|昏暗|漆黑|无光|高空|高处|火灾|浓烟|掩护|着火|大雨|暴雨|结冰|机关|听声|观察|对抗|偷袭|"
    r"改造|修补|加固|修理|挪|移动|换|另|第二|新[的木梯绳桥]|再[加放铺搭架]一|拆|检查|调查|搜索|侦查|侦察|"
    r"其他|别的|别处|不同|隔壁|门后|跳|跑|潜行|悄悄|无声|绕过|避开|躲|平衡|同时|两人|多人|失足|"
    r"捆绑|俘虏|绑人|制伏|制服|绑住|抓人|藏身|窥|偷看|救人|救援|撬开箱|打架|殴打|木筏|木棚|棚子|挡板")
_TRAVERSE = re.compile(r"走过|走上|通过|通行|过去|爬上|攀爬|爬下|踩着|踏上|跨过|上楼|下楼|往上走|往下走|越过")
_INSTRUCTION = re.compile(r"^(?:【旁白】)?(?:请|麻烦|你们?还?(?:需(?:要)?|必须|得)|还?需(?:要)?|必须|还得|得先|先请|请先)")
_ROLL = re.compile(r"检定|判定|投骰|掷骰|投掷|重投")
_NEGATE = re.compile(r"无需|不必|不用|可以直接|免[检判]|不需要|不再|不需|无须")
_LIMIT = 48

# A makeshift replacement is one scene change (a covered gap), not a generic
# claim that every ladder on the stairs is now safe to climb.
_STEP = "楼梯缺口"
_READY[_STEP] = "已用木板补作踏板"
_STEP_WORDS = re.compile("旋梯|楼梯|台阶|踏板|门板|木板")
_PATCH = re.compile(r"(?:架|铺|搭|垫|固定|横放)(?:好|稳|在|住|了|上)|横跨|补上|补好")
_STABLE_STEP = re.compile(r"(?<!有)没(?:有)?(?:松动|晃动|摇晃)(?=[，,；;。！!\n]|$)")
_STALE_STEP = re.compile(r"(踏板(?:没了|缺失)[，,](?:[^，,。！？\n]{1,18}[，,])?)"
                         r"(?:中间)?(?:只剩|留下|空出)(?:一段|一个)?(?:[^，,。！？\n]{1,9}的)?(?:空当|缺口|空隙)")
_NO_EDIT = re.compile(r'[“”‘’「」『』"？?]|据说|听说|原来|之前|当时|记得|如果|要是|刚才|已经补|木板|门板')


def _changes(prose):
    if not _THING.search(prose):
        return
    narration = case_record._QUOTED.sub("。", case_record._NPC_PASSAGE.sub("\n", prose))
    narration = re.sub(r"‘[^’]*(?:’|$)", "。", narration)
    for sentence in re.split(r"(?<=[。！？!?\n])", narration):
        # “没有松动” confirms stability. Keep negations of the repair and any later damage.
        if _STEP_WORDS.search(sentence) and _PATCH.search(sentence):
            sentence = _STABLE_STEP.sub("稳固", sentence)
        if _UNSAFE.search(sentence) or kp._REMOTE.search(sentence):
            continue
        if (re.search("旋梯|楼梯|台阶", sentence) and re.search("门板|木板|板子", sentence)
                and re.search("缺|踏板|台阶", sentence) and (patch := _PATCH.search(sentence))):
            # Removing a door *before* using it as a step is part of the repair.
            yield _STEP, "已失效" if _REMOVED.search(sentence, patch.end()) else _READY[_STEP]
            continue
        for clause in re.split(r"[，,；;。！？!\n]", sentence):
            objects = list(_THING.finditer(clause))
            for i, match in enumerate(objects):
                name = _LABELS[match[0]]
                start = objects[i - 1].end() if i else 0
                end = objects[i + 1].start() if i + 1 < len(objects) else len(clause)
                before = clause[start:match.start()][-12:]
                after = clause[match.end():end][:22]
                near = before + after
                if _READY[name] == "已打开":
                    if _CLOSED.search(near):
                        yield name, "已关闭或锁上"
                        continue
                    if _UNLOCKED.search(after) or "解锁" in before:
                        yield name, "已解锁"
                        continue
                elif name == "路障":
                    if re.search(r"又堵|重新堵|重新设置|重新堆|挡住|堵死", near):
                        yield name, "再次受阻"
                        continue
                elif _REMOVED.search(near) or (match[0] != "踏板" and after.startswith("没了")):
                    yield name, "已失效"
                    continue
                if _AFTER[name].match(_PREFIX.sub("", after)) or _BEFORE[name].search(before):
                    yield name, _READY[name]


class SceneFacts:
    """Room/branch scoped, serialized inside Dialogue.checkpoint()."""

    def __init__(self, dialogue, history, room_dir=None, content="", messages=None):
        self.dialogue = dialogue
        self.room_dir = room_dir or getattr(dialogue.runtime, "room_dir", None)
        self.messages = messages
        self.content = str(content or "")
        self._facts = {}
        self._room = str(dialogue.runtime.room_info.get("id") or (Path(self.room_dir).name if self.room_dir else ""))
        previous = next((r for r in reversed(history or []) if isinstance(r, dict)
                         and (r.get("role") == "assistant" or r.get("compact"))), {})
        saved = previous.get("dialogue_state")
        if isinstance(saved, dict) and (saved.get("scenario") != dialogue.scenario or saved.get("epoch") != dialogue.epoch):
            return
        checkpoint = saved.get("scene_facts") if isinstance(saved, dict) else None
        if isinstance(checkpoint, dict):
            if checkpoint.get("room") == self._room and isinstance(checkpoint.get("items"), list):
                for row in checkpoint["items"][-_LIMIT:]:
                    if isinstance(row, list) and len(row) == 4 and all(isinstance(v, str) for v in row):
                        if row[2] in _READY and row[3] in {_READY[row[2]], "已解锁", "已关闭或锁上", "已失效", "再次受阻"}:
                            self._facts[tuple(row[:3])] = row[3]
            return
        # Upgrade once. A raw history pair is usable only on an unchanged graph.
        for answer, question, place in self.legacy:
            self._save(place, "", question["content"], answer["content"])
        if not self.legacy and history and not dialogue.epoch:
            self._recover(history)

    @cached_property
    def legacy(self):
        return list(legacy_turns(self.dialogue.runtime, self.room_dir, self.messages))

    def _recover(self, history):
        rt = self.dialogue.runtime
        state = rt.narrative
        key = kp_agency.progress_key(state)
        actors = scene_travel.party_keys(rt.room_info, state)
        pairs = []
        for i in range(len(history) - 1, 0, -2):
            q, a = history[i - 1:i + 1]
            if not (key and isinstance(q, dict) and isinstance(a, dict) and q.get("role") == "user"
                    and a.get("role") == "assistant" and not a.get("compact") and a.get("graph_progress") == key):
                break
            saved = a.get("dialogue_state") or {}
            if not isinstance(saved, dict) or not isinstance(q.get("speaker"), dict):
                break
            if saved and (saved.get("scenario") != self.dialogue.scenario or saved.get("epoch") != self.dialogue.epoch):
                break
            actor = actors.get(str(q["speaker"].get("user_id")))
            place = scene_travel.actor_place(state, actor)
            if place:
                detail = scene_travel.detail_at(saved.get("details"), actor, place)
                pairs.append((place, detail, str(q.get("content") or ""), str(a.get("content") or "")))
        for pair in reversed(pairs):
            self._save(*pair)

    def _save(self, place, detail, request, prose):
        if not place or kp._REMOTE.search(request) or kp._RECAP.search(request):
            return
        for name, value in _changes(prose):
            if name == "木板" and value == "已失效" and (place, detail, _STEP) in self._facts:
                self._facts[place, detail, _STEP] = value
            key = (place, detail, name)
            self._facts.pop(key, None)
            self._facts[key] = value

    def observe(self, prose):
        self._save(self.dialogue.place, self.dialogue.tools.get("scene_detail") or "", self.content, prose or "")

    def checkpoint(self):
        return {"room": self._room, "items": [[*k, v] for k, v in list(self._facts.items())[-_LIMIT:]]}

    def _here(self):
        place = self.dialogue.place
        detail = self.dialogue.tools.get("scene_detail") or ""
        return {name: status for (p, spot, name), status in self._facts.items() if p == place and spot == detail}

    def directive(self):
        here = self._here()
        if not here:
            return ""
        return ("【现场变更】" + "，".join(k + v for k, v in here.items()) +
                "。在同一处的调查员都可沿用已完成的准备，无需重搭或重复检定。"
                "只对新风险或新的个人动作单独判定并说明理由。若已失效，勿沿用旧结果。不可跳过剧本门槛或自动转场。")

    def _duplicate(self, text):
        if _RISK.search(text) or _NEGATE.search(text):
            return ""
        here = self._here()
        if (here.get(_STEP) == _READY[_STEP] and _STEP_WORDS.search(text)
                and (_TRAVERSE.search(text) or _WORK["木板"].search(text) or re.search("补|跨越|上去", text))):
            return _STEP + _READY[_STEP]
        for match in _THING.finditer(text):
            key = _LABELS[match[0]]
            verb, state = _WORK[key], _READY[key]
            value = here.get(key)
            if value not in (state, "已解锁"):
                continue
            if value == "已解锁" and not re.search(r"解锁|撬|开锁|锁匠", text):
                continue
            if verb.search(text) or _TRAVERSE.search(text):
                return key + value
        return ""

    def check_guard(self, arguments):
        """Reject only redundant preparation. Never resolve a separate hazard."""
        if not isinstance(arguments, dict) or arguments.get("trigger_id") not in (None, ""):
            return ""
        if self._new_risk_or_report():
            return ""
        reason = str(arguments.get("reason") or "")
        fact = self._duplicate(reason)
        return (fact + "，无需再次检定。仅结算独立的新风险并说明理由。") if fact else ""

    def _new_risk_or_report(self):
        return _RISK.search(self.content) or kp._RECAP.search(self.content) or kp._REMOTE.search(self.content)

    def review(self, text):
        """Correct explicit repeats and the old step gap, never quoted dialogue."""
        here = self._here()
        if not text or not here or self._new_risk_or_report() or _REMOVED.search(text) or _CLOSED.search(text):
            return text
        npc = False

        def replace(match):
            nonlocal npc
            sentence = match[0]
            stripped = sentence.strip()
            if re.search(r"【\s*NPC\s*[:：]", stripped, re.I):
                npc = True
            if "【旁白】" in stripped:
                npc = False
            if npc:
                return sentence
            # The missing original step and the replacement can both be true.
            # Keep the original observation while correcting a now-empty gap.
            if (here.get(_STEP) == _READY[_STEP] and _STALE_STEP.search(stripped)
                    and not _NO_EDIT.search(stripped) and not _RISK.search(stripped)):
                return _STALE_STEP.sub(r"\1原先的缺口上仍架着先前铺好的木板", sentence)
            if (_INSTRUCTION.match(stripped) and not re.search(r'[“”‘’「」『』"？?]', stripped)
                    and (_ROLL.search(stripped) or "重新" in stripped or "再搭" in stripped)):
                fact = self._duplicate(stripped)
                if fact:
                    return sentence.replace(stripped, fact + "，无需再次检定。")
            return sentence

        return re.sub(r"[^。！？!?\n]+[。！？!?]?", replace, text)
