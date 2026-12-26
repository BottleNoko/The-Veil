"""Bind pronouns to their own turns. Wearing is a narrative declaration, never an inventory edit."""
import json
import re

_WEAR = r"手套|口罩|面具|帽子|眼镜|护目镜|头盔|围巾|戒指|项链|手表|防弹衣|外套|大衣|雨衣|靴子"
_DECLARATION = re.compile(
    r"^(?:@KP\s*)?(?:我(?:自己)?(?:已经|还|正|仍然|一直|现在)?)?(?:直接|先)?"
    r"(戴着|戴上|戴了|带着|穿着|穿上|摘下|摘掉|脱下|脱掉|取下|没戴|不戴)(?:了)?"
    r"(?:一[副双件只顶]|我的|那[副双件只顶]|这[副双件只顶])?[\u4e00-\u9fff]{0,8}?(" + _WEAR + r")"
    r"(?=[，。！、,；\s]|走|去|打开|检查|调查|继续|摸|推|敲|拿|触碰|搜索|$)")
_REMOVE = ("摘下","摘掉","脱下","脱掉","取下","没戴","不戴")
_DENIED = re.compile(r"没能|无法|不能|并未|失败|未能|不成功|不允许|尚未|没戴|没穿|不足|未批准|"
                     r"(?:没有|并不|没法|并无)(?:戴|拿|穿|找到|取|摘|脱|成功)|"
                     r"没有(?:任何|什么|一副)?(?:" + _WEAR + r")|还需要核对")
_PICKUP = re.compile(
    r"^(?:@KP\s*)?我?(?:直接|先)?(?:拿走|拿起|捡起|拾起|取走|取过)"
    r"(?:[这那一]?[副双件只顶]?(?:黑色|深色|皮)?(" + _WEAR + r")|它)?"
    r"[，, ]*(?:来|并|再|然后|直接)?(戴上|穿上)?[。！! ]*$")
_LOOSE = re.compile(
    r"(" + _WEAR + r")(?:脱了|取下|被|就|还|已经|正|仍)*(?:搁|落|放|扔|摆|丢|留)在"
    r"|(?:放|搁|落|摆|丢|留)着(?:一[副双件只顶])?[^。，？！\n]{0,5}?(" + _WEAR + r")")
_HISTORY_STATUS = re.compile(
    r"(?:^|[。！？\n】])\s*([^，。！？\n]{1,32}?)(?:仍然|依然|一直|仍|还)(?:处于|在|是|然)?"
    r"(中毒|昏迷|重伤|濒死|受伤)(?:中|状态|着)?(?=[，。！,；\s]|$)")
_WEAR_EFFECT = re.compile(
    r"(" + _WEAR + r")上[^。？！\n]{0,35}?(?:带着|牵动|拉着|扯着|拽着)(你|他|她)的(?:手|胳膊|脖子|脚|头)")
_PUT_ON = re.compile(r"戴上|套上|戴好|戴着|穿上|穿好|穿着|戴了|套进|伸进")
_REMOVED = re.compile(r"摘下|脱下|取下|摘掉|脱掉")
_ASSERT = re.compile(
    r"(?:^|[。！？\n】])\s*([^，。！？\n]{1,24}?)(?:的手上|手上|双手|手里|头上|脸上|身上)?"
    r"(?:仍然|依然|正|还|已经|一直|也|又|仍|现在|牢牢|紧紧)*"
    r"(?:(?:用|伸出|抬起|举起|那双|的那双)?戴着|戴上了?|带着|穿着|穿上了?|摘下了?|脱下了?|的|手上戴的)"
    r"[^。！？，“”\n]{0,9}?(" + _WEAR + r")")


def format_user_content(content, speaker=None):
    if not speaker:
        return content

    parts = [f"speaker={speaker.get('username') or speaker.get('user_id')}"]
    character_name = speaker.get("character_name")
    if character_name:
        parts.append(f"character={character_name}")
    return f"[{'; '.join(parts)}]\n{content}"


def label(speaker):
    return str(speaker.get("character_name") or speaker.get("username") or speaker.get("user_id") or "")[:60]


def history_labels(history):
    """Annotate a copy before truncation, including old paired replies without metadata."""
    result = []
    previous = None
    for item in history:
        if not isinstance(item, dict):
            previous = None
            continue
        raw = str(item.get("content") or "")
        speaker = item.get("speaker") or {}
        joint = raw.startswith("【联合行动】")
        if item.get("role") == "assistant" and previous:
            item = {**item, "reply_to": previous}
        previous = ("联合行动" if joint else label(speaker)) if item.get("role") == "user" else None
        result.append(item)
    return result


def declaration(text):
    text = text.strip()
    if re.search(r"[？?]|吗|假如|如果|能否|可否|要不要|是否|没有|不是|或者|别人的|他说|她说", text):
        return None
    m = _DECLARATION.match(text)
    return m.groups() if m else None


def holdings(card):
    for key in ("equipment", "weapons"):
        for row in card.get(key) or []:
            if isinstance(row, dict) and row.get("quantity", 1) not in (0, "0", None):
                name = str(row.get("name") or "").strip()
                if name:
                    yield name[:60]


def active_combatants(room_state):
    """Shared by the KP and the investigator book. Never include queued effects."""
    combat = room_state.get("combat") or {}
    if not combat.get("active"):
        return {}
    return {str(row["user_id"]): row for row in (combat.get("combatants") or {}).values()
            if isinstance(row, dict) and row.get("is_player") and row.get("user_id") is not None}


def bound_combatant(member, players):
    actor = players.get(str(member.get("user_id")), {})
    card = member.get("character_card") or {}
    if actor.get("name") and actor["name"] != (card.get("name") or member.get("username")):
        return {}
    if actor.get("character_card_id") and str(actor["character_card_id"]) != str(card.get("id")):
        return {}
    return actor


def _conditions(member, combatant):
    """Use current, settled state. Never infer an injury from a question or expose pending poison."""
    state = member.get("character_state") or {}
    flags = {"major_wound": "重伤", "dying": "濒死", "unconscious": "昏迷",
             "dead": "死亡", "poisoned": "中毒"}
    result = [label for key, label in flags.items() if combatant.get(key, state.get(key))]
    hp = combatant.get("hp", state.get("current_hp"))
    maximum = combatant.get("max_hp", state.get("max_hp"))
    if isinstance(hp, int) and isinstance(maximum, int) and hp < maximum:
        result.append("受伤")
    return result


class TurnIdentity:
    def __init__(self, info, speaker, text, history, room_state=None):
        self.uid = str(speaker.get("user_id"))
        self.joint = text.startswith("【联合行动】")
        self.text = text
        self.clarification = "这件物品的穿戴者还需要核对。你指的是自己，还是另一位调查员？"
        room_state = room_state or {}
        narrative = room_state.get("narrative") or {}
        self.location = str(narrative.get("location") or room_state.get("active_scene_id") or "")
        self.conditions = {}
        self.people = {}
        self.cards = {}
        self.held = {}
        for member in info.get("members") or []:
            if member.get("is_active") is False or member.get("status") == "removed":
                continue
            uid = str(member.get("user_id"))
            card = member.get("character_card") or {}
            name = card.get("name") or member.get("username")
            if not name:
                continue
            self.people[uid] = str(name)[:60]
            self.cards[uid] = str(card.get("id") or name)
            self.held[uid] = list(holdings(card))
        self.refresh_conditions(info, room_state)
        self.worn = {}
        self.carried = {}
        self.seen = {}
        # Last checkpoint survives rolling compaction. Reconstruct older rooms from
        # paired player declarations only, never from an unlabelled KP "you".
        start = 0
        for i in range(len(history) - 1, -1, -1):
            item = history[i]
            if isinstance(item, dict) and isinstance(item.get("wear_state"), dict):
                for uid, entry in item["wear_state"].items():
                    if uid in self.cards and entry.get("card") == self.cards[uid]:
                        for thing, sight in (entry.get("seen") or {}).items():
                            if (isinstance(sight, dict) and isinstance(sight.get("ttl"), int)
                                    and sight["ttl"] > 0 and re.fullmatch(_WEAR, thing)
                                    and (uid != self.uid or sight.get("location") == self.location)):
                                self.seen.setdefault(uid, {})[thing] = dict(sight)
                        for field, table in (("items", self.worn), ("carried", self.carried)):
                            # A tool can award the item after its declaration in the same turn.
                            # Once backed by inventory, transfers invalidate the old declaration.
                            kept = {}
                            for thing, backed in entry.get(field, {}).items():
                                held = any(thing in name for name in self.held[uid])
                                if held or not backed:
                                    kept[thing] = held
                            if kept:
                                table[uid] = kept
                start = i + 1
                break
        for i in range(start, len(history) - 1):
            item, answer = history[i:i+2]
            if item.get("role") != "user" or answer.get("role") != "assistant":
                continue
            old = item.get("speaker") or {}
            uid = str(old.get("user_id"))
            if self.people.get(uid) == label(old):
                previous_text = item.get("content") or ""
                self.record(uid, self._action(uid, previous_text), answer.get("content") or "", previous_text)
        self.action = None if self.joint else self._action(self.uid, text)
        self.relevant = {uid: [name for name in rows if name in text or any(
            w in text for w in re.findall(_WEAR, name))] for uid, rows in self.held.items()}

    @property
    def needs_context(self):
        return bool(len(self.people) > 1 or self.action or self.worn or self.carried
                    or self.conditions or self.seen.get(self.uid))

    def _action(self, uid, text):
        pickup = _PICKUP.fullmatch(text.strip())
        if not pickup:
            return declaration(text)
        item, verb = pickup.groups()
        recent = self.seen.get(uid, {})
        if not item and len(recent) == 1:
            item = next(iter(recent))
        return (verb or "拿走", item) if item else None

    def record(self, uid, action, answer, text=""):
        if uid not in self.cards:
            return
        # A prop seen by a particular investigator is evidence of a prior sighting,
        # never an inventory grant. Keep only a short, scene-bound reference.
        for recent in self.seen.values():
            for item, sight in list(recent.items()):
                sight["ttl"] -= 1
                if sight["ttl"] <= 0:
                    del recent[item]
        for clause in re.split(r"[。！\n，]", answer):
            if re.search(r"[?？]|如果|仿佛|没有|并未|未曾|可能|似乎|假如|别处|不在", clause):
                continue
            for match in _LOOSE.finditer(clause):
                item = match[1] or match[2]
                self.seen.setdefault(uid, {})[item] = {"location": self.location, "ttl": 6}
        if not action or not answer.strip() or _DENIED.search(answer) or answer == self.clarification:
            return
        verb, item = action
        if verb in _REMOVE:
            if verb not in ("没戴", "不戴") and not _REMOVED.search(answer):
                return
            self.worn.get(uid, {}).pop(item, None)
            self.carried.get(uid, {}).pop(item, None)
        elif not re.search(r"(?:摘下|脱下|取下|摘掉|脱掉).{0,6}"+item, answer):
            backed = any(item in name for name in self.held[uid])
            if not backed and item not in self.seen.get(uid, {}) and any(
                    item in row for owner, row in self.worn.items() if owner != uid):
                return
            if _PICKUP.fullmatch(text.strip()):
                if item not in answer:
                    return
                if not _PUT_ON.search(answer):
                    if not re.search("拿起|捡起|拿走|拾起|抓起|收起", answer):
                        return
                    verb = "拿走"
            elif verb in ("戴上", "穿上") and not _PUT_ON.search(answer):
                return
            self.seen.get(uid, {}).pop(item, None)
            # 带着 can simply mean carrying. Require confirmation for ambiguous wording.
            if verb in ("带着", "拿走") and not (item in answer and _PUT_ON.search(answer)):
                self.carried.setdefault(uid, {})[item] = backed
                return
            self.carried.get(uid, {}).pop(item, None)
            self.worn.setdefault(uid, {})[item] = backed

    def checkpoint(self, answer):
        if not self.joint:
            self.record(self.uid, self.action, answer, self.text)
        return {
            uid: dict(card=self.cards[uid], items=self.worn.get(uid, {}), carried=self.carried.get(uid, {}),
                      seen=self.seen.get(uid, {}))
            for uid in self.people if self.worn.get(uid) or self.carried.get(uid) or self.seen.get(uid)
        }

    def refresh_conditions(self, info, room_state):
        """After a resolved tool call only use the same investigator's current status."""
        players = active_combatants(room_state)
        self.conditions.clear()
        for member in info.get("members") or []:
            uid = str(member.get("user_id"))
            card = member.get("character_card") or {}
            name = card.get("name") or member.get("username")
            if (member.get("is_active") is False or member.get("status") == "removed"
                    or uid not in self.cards or self.cards[uid] != str(card.get("id") or name)):
                continue
            states = _conditions(member, bound_combatant(member, players))
            if states:
                self.conditions[uid] = states

    def directive(self):
        rows = [{"角色": name, "提及的持有物": self.relevant[uid][:8],
                 "此前声明穿戴": list(self.worn.get(uid, {})),
                 "仅声明携带": list(self.carried.get(uid, {})),
                 "已核实状态": self.conditions.get(uid, [])}
                for uid, name in self.people.items()
                if self.relevant[uid] or self.worn.get(uid) or self.carried.get(uid) or self.conditions.get(uid)]
        target = "联合行动，逐条按各自署名处理" if self.joint else self.people.get(self.uid, "未绑定角色")
        recent = list(self.seen.get(self.uid, {})) if not self.joint else []
        return ("【人物归属】历史中的我和你仅指该轮发言人及其角色。本轮我和你指本轮角色。"
                "多人互动用角色名。提问、指认、猜测不改变他人的穿戴、伤势、动作或所有权。"
                "伤势和中毒按角色最新结算，既有伤势不会随发言人改变。未确认的病情不要补写。"
                "持有不代表穿戴，穿戴声明不发放物品。以实际转交回执为准。未知就询问，不泄露私有背包。"
                + json.dumps({"本轮角色": target, "相关记录": rows,
                              "本轮角色近期看见放下的物品（未确认取得）": recent}, ensure_ascii=False))

    def _subject(self, subject):
        subject = subject.strip()
        if subject == "你":
            return None if self.joint else self.uid
        matches = [uid for uid, name in self.people.items() if name == subject]
        return matches[0] if len(matches) == 1 else None

    def _wrong_owner(self, uid, item):
        if not uid:
            return False
        if (item in self.worn.get(uid, {}) or item in self.carried.get(uid, {})
                or any(item in name for name in self.held[uid])):
            return False
        if uid == self.uid and self.action and self.action[1] == item:
            # A second item can exist, but a declaration alone cannot move a worn one.
            return item not in self.seen.get(uid, {}) and any(item in row for row in self.worn.values())
        return (any(item in row for row in self.worn.values())
                or any(item in row for row in self.carried.values())
                or any(item in name for names in self.held.values() for name in names))

    def conflict(self, answer):
        if self.uid not in self.people:
            return False
        for match in _HISTORY_STATUS.finditer(answer):
            uid, condition = self._subject(match[1]), match[2]
            if (uid and condition not in self.conditions.get(uid, [])
                    and any(condition in row for row in self.conditions.values())):
                self.clarification = "这项身体状态的归属还需要核对。你想检查自己，还是某位同伴？"
                return True
        if not self.joint:
            for item in self.seen.get(self.uid, {}):
                if (item in self.text and re.search(r"(?:没有|并无|从未有过)(?:任何|什么|一副)?" + item + r"(?=[。！\n]|$)", answer)
                        and not re.search("已被|被人|不见了|消失|拿走了|收起了|带走了", answer)):
                    self.clarification = f"你刚才见过{item}，还需要确认它现在的位置。要回到刚才看见它的地方检查吗？"
                    return True
            # Only resolve a pronoun when this paragraph anchors it to one named actor.
            for paragraph in answer.splitlines():
                for match in _WEAR_EFFECT.finditer(paragraph):
                    before = paragraph[:match.start()]
                    subjects = [uid for uid, name in self.people.items() if name in before]
                    if (match[2] == "你" or subjects == [self.uid]) and self._wrong_owner(self.uid, match[1]):
                        return True
        for m in _ASSERT.finditer(answer):
            subject, item = m.groups()
            if re.match("的(?:同伴|朋友|队友|人|调查员)", answer[m.end():]) or "没有" in m.group():
                continue
            if re.search("[？?]", answer[m.end():].split("。",1)[0].split("\n",1)[0]):
                continue
            if self._wrong_owner(self._subject(subject), item):
                return True
        return False
