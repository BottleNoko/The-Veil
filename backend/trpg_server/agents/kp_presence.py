"""Turn-local, speaker-scoped attendance. Never stored in chat or rendered as a player action."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import json
import re

from trpg_server.agents import kp_contacts, kp_continuity, kp_presence_check, scene_travel


@dataclass
class Scene:
    place: str = ""
    detail: str = ""
    speaker: str = ""
    present: list[str] = field(default_factory=list)
    elsewhere: list[str] = field(default_factory=list)
    separate: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    actors: list[str] = field(default_factory=list)
    seen: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    conditions: list[list] = field(default_factory=list)

    def directive(self):
        if not self.place:
            return ("【现场核对】位置未确认。房间卡片只核对身份，不按卡数推断人数、同行或目击；"
                    "先核实所在地点和参与者。")
        data = {"当前位置": self.place, "发言角色": self.speaker,
                "已确认在场调查员": self.present, "在场调查员人数": len(self.present),
                "已确认可见NPC": self.seen, "已确认可见NPC人数": len(self.seen)}
        for key, value in (("局部位置", self.detail), ("本轮行动者", self.actors),
                           ("同一地点但不同局部", self.separate), ("异地", self.elsewhere),
                           ("位置待核实", self.unknown), ("曾目击但当前未确认在场", self.missing),
                           ("已结算状态", self.conditions)):
            if value:
                data[key] = value
        return ("【现场核对·仅供KP】" + json.dumps(data, ensure_ascii=False, separators=(",", ":"))
                + "\n以此刻的位置和身份为准，后续变化只认成功的工具结果。卡片、剧本和旧对话不能证明同场。"
                  "在场不等于参与或知情。分开的人不能隔空说话、目击或交接。昏迷、死亡者不能主动回应。"
                  "同名先核实。不要展示名单或透露他人私密信息。")

    def conflicts(self, request, text):
        if text and ("【现场核对" in text or '"已确认在场调查员"' in text or '"已确认可见NPC"' in text):
            return True
        if (not self.speaker or not self.present or kp_continuity._RECAP.search(request)
                or kp_continuity._REMOTE.search(request) or re.search(r"切换视角|镜头转向|另一边", request)):
            return False
        return kp_presence_check.conflict(
            text, present=self.present, away=self.elsewhere + self.separate,
            unavailable=self.missing, speaker=self.speaker, complete=not self.unknown)


def resolve(dialogue, identity, *, opening=False):
    """Compute from confirmed positions, never from the most recent speaker or the map pin."""
    runtime = dialogue.runtime
    info, state = runtime.room_info, runtime.narrative
    members = scene_travel.card_members(info)
    keys = scene_travel.party_keys(info, state)
    uid = str(dialogue.user_id)
    focus = keys.get(uid)
    place = state.get("location") if opening else scene_travel.actor_place(state, focus)
    if not place:
        return Scene()
    node = runtime.node(place)
    if not node:
        return Scene()
    detail = scene_travel.detail_at(dialogue.details, focus, place) if not opening else ""
    scene = Scene(place=scene_travel._public_title(node.title or "") or "当前地点", detail=detail)
    names = {k: str(m["character_card"]["name"]).strip()[:60] for k, m in members.items()}
    counts = Counter(n.casefold() for n in names.values())
    if not opening:
        scene.speaker = names.get(uid, "")
    party = set(dialogue.tools.get("scene_party") or [focus])
    for player, name in names.items():
        key = keys.get(player)
        location = scene_travel.actor_place(state, key)
        if not location or runtime.node(location) is None:
            scene.unknown.append(name)
        elif location != place:
            scene.elsewhere.append(name)
        elif scene_travel.detail_at(dialogue.details, key, location) != detail:
            scene.separate.append(name)
        else:
            scene.present.append(name)
            if key in party and not opening:
                scene.actors.append(name)
            if identity and counts[name.casefold()] == 1 and player in identity.conditions:
                scene.conditions.append([name, identity.conditions[player]])
    if not opening:
        scene.seen, scene.missing = kp_contacts.contacts(runtime, dialogue, place, detail)
    return scene
