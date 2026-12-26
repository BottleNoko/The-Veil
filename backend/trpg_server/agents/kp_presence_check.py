"""Reject explicit contradictions of a turn's attendance, never infer movement from prose."""
from __future__ import annotations

import re

_QUOTES = re.compile(r'“[^”]*(?:”|$)|‘[^’]*(?:’|$)|「[^」]*(?:」|$)|『[^』]*(?:』|$)|"[^"]*(?:"|$)')
_VOICE = re.compile(r"【\s*(?:旁白\s*|叙述\s*|NPC\s*[：:]([^】\n]{1,72}))】", re.I)
_SENTENCE = re.compile(r"[^。！？!?\n；;]+[。！？!?；;]?")
# A voice tag in a call, a quotation or a cutaway is not evidence of proximity.
_OTHER_CONTEXT = re.compile(
    r"电话|听筒|无线电|对讲|电台|远程|通话|通讯|广播|视频|录音|录影|录像|回放|回忆|回想|转述|梦中|梦里|"
    r"另一边|另一头|另一处|与此同时|镜头|画面|分头|隔着|隔壁|远处|传来[^。！？\n]{0,16}(?:声音|说话|问候|喊声)|"
    r"回来|返回|折返|赶到|重新出现|进来|推门而入")
_UNCERTAIN = re.compile(
    r"[？?]|如果|假设|假如|倘若|要是|也许|似乎|仿佛|可能|是否|难道|或许|听说|据说|提起|提到|"
    r"昨天|昨晚|当时|曾经|之前|先前|记得|想起|以为|照片[中上里]|画像|纸上|信中|信上|记录中|写着|不在|离开|消失|"
    r"加入|算上|陪同|在内|加上")
_DIGITS = {"两": 2, "俩": 2, "仨": 3, **{c: i for i, c in enumerate("零一二三四五六七八九十")}}
_NUMBER = r"([零一两二三四五六七八九十]|\d{1,2})"
_TOTAL = re.compile(
    r"^(?:在场|现场|此处|这里)(?:的?调查员(?:人数)?(?:一共|总共|仅|只|共)?(?:有|是|为|：|:)?"
    + _NUMBER + r"(?:个?人|位|名)?|(?:一共|总共|仅|只|共)?有?(?:你们)?" + _NUMBER + r"(?:位|名|个)调查员)$")
_GROUP = re.compile(r"^(?:你们(?:一行)?|全队|全体|全部)(?:" + _NUMBER + r"(?:个?人|位调查员|名调查员)|(俩|仨))"
                    r"(?:也|都|正|一起|一同|同时|此刻|仍){0,3}(?:在场|在这里|站在|聚在|围在|坐在|看见|看到|听到|听见|目睹|检查|搜查)")
_SIDE = r"(?:身边|身旁|身后|面前|旁边|眼前|耳边|一旁|对面)"
_TOGETHER = r"(?:也|都|正|正在|一起|一同|同时|并肩|一齐|共同){0,3}(?:听到|听见|看到|看见|目睹|检查|搜查|围在|站在|坐在)"


def _wrong_count(clause, size):
    clause = clause.replace(" ", "")
    total = _TOTAL.match(clause)
    match = total or _GROUP.match(clause)
    if not match:
        return False
    raw = match[1] or match[2]
    number = int(raw) if raw.isdecimal() else _DIGITS[raw]
    # "你们两人一起检查" may single out two people within a larger party.
    return number != size if total else number > size


def _nearby(absent, speaker):
    who = "(?:" + "|".join(re.escape(n) for n in sorted(absent, key=len, reverse=True)) + ")"
    here = r"(?:你们?|" + re.escape(speaker) + ")" if speaker else r"你们?"
    beside = here + "的?" + _SIDE
    action = (r"\s*(?:也|就|正|仍|仍然|还|低声|轻声|开口|此刻){0,3}"
              r"(?:(?:站在|坐在|蹲在|靠在|在|出现在|走到)" + beside +
              r"|在场(?!的|时|过)|在这里(?!的|时|留|曾|待|过)|说道|答道|问道|说[：:□]|回答(?!过)|接话|递给你|向你点头|"
              r"(?:也|一同|同时)(?:看见|看到|听见|听到|目睹|检查|搜查))")
    pair = rf"(?:{who}(?:和|与|跟){here}|{here}(?:和|与|跟){who})"
    return re.compile(rf"^(?:{who}{action}|(?:站在|坐在)?{beside}的{who}(?!的)|{pair}{_TOGETHER})", re.I)


def conflict(text: str, *, present: list[str], away: list[str], unavailable: list[str],
             speaker: str, complete: bool) -> bool:
    """Only check explicit co-presence, not bare mentions, hearsay, or NPC group sizes."""
    if not text:
        return False
    absent = {n.strip().casefold() for n in [*away, *unavailable] if n and n.strip()}
    absent.difference_update(n.strip().casefold() for n in [*present, speaker] if n)
    if not absent and not complete:
        return False
    prose = _QUOTES.sub("□", text)
    if _OTHER_CONTEXT.search(prose):
        return False
    nearby = _nearby(absent, speaker) if absent else None
    # NPC speech may mention any number of absent people. Only check the speaker
    # of the tag itself, resuming narration at the next explicit narration tag.
    parts = _VOICE.split(prose)
    for i in range(0, len(parts), 2):
        voice = parts[i - 1] if i else None
        if voice:
            if voice.strip().casefold() in absent:
                return True
            continue
        for sentence in _SENTENCE.findall(parts[i]):
            if _UNCERTAIN.search(sentence):
                continue
            for clause in re.split(r"[，,]", sentence):
                clause = clause.strip(" \t*_。！!；;")
                if complete and _wrong_count(clause, len(present)):
                    return True
                if nearby and nearby.match(clause):
                    return True
    return False
