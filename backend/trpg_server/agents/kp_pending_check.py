"""Carry a public, settled social check across one blocked NPC reply.

Only the KP dialogue checkpoint can supply this record. The chat message, tool
arguments, other tool results and the rejected prose never enter the checkpoint.
"""
from __future__ import annotations

import re

from trpg_server.agents import kp_continuity, kp_interactions
from trpg_server.agents.kp_findings import SOCIAL_SKILLS


_TOOLS = {"check.roll_room_check": "room", "dice.roll_coc_check": "coc"}
_PRIVATE = re.compile(r"暗[骰投检]|秘密检定|私密|私聊|密函|密语|悄声|耳边|偷偷")


def _hidden(row):
    return not isinstance(row, dict) or any(row.get(k) for k in (
        "private", "dark", "secret", "target_role", "revealed_to", "prop_id",
        "pending", "cancelled", "error",
    ))


def _outcome(row):
    """Rebuild, rather than copy, the numerical result on both write and read."""
    if (_hidden(row) or not isinstance(row.get("label"), str) or row["label"] not in SOCIAL_SKILLS
            or row.get("tool") not in tuple(_TOOLS)):
        return None
    raw = row.get("outcome")
    if (_hidden(raw) or type(raw.get("success")) is not bool or type(raw.get("roll")) is not int
            or not 1 <= raw["roll"] <= 100 or type(raw.get("target")) is not int):
        return None
    out = {k: raw[k] for k in ("roll", "target", "base_target", "threshold", "bonus_dice", "penalty_dice")
           if type(raw.get(k)) is int}
    out.setdefault("bonus_dice", 0)  # runtime also prevents a retry via a bare player d100.
    out.update({k: raw[k] for k in ("success", "critical", "fumble") if type(raw.get(k)) is bool})
    for key, upper in (("rolls", 100), ("faces", 10)):
        values = raw.get(key)
        if isinstance(values, list) and 1 <= len(values) <= 4 and all(
            type(n) is int and 0 <= n <= upper for n in values
        ):
            out[key] = list(values)
    if raw.get("difficulty") in ("regular", "normal", "hard", "extreme"):
        out["difficulty"] = raw["difficulty"]
    if raw.get("success_level") in ("critical", "extreme", "hard", "regular", "success", "failure", "fumble"):
        out["success_level"] = raw["success_level"]
    out["name" if row["tool"] == "check.roll_room_check" else "skill"] = row["label"]
    return out


def _public_roll(row, roller):
    outcome = _outcome(row)
    if not outcome or row.get("roller") != roller:
        return None
    message = row.get("message")
    if _hidden(message) or message.get("type") != "dice":
        return None
    meta = message.get("metadata")
    if _hidden(meta) or meta.get("check_type") != _TOOLS[row["tool"]] or meta.get("tool_name") != row["tool"]:
        return None
    dice = meta.get("dice_roll")
    if (_hidden(dice) or dice.get("mode") != "percentile" or dice.get("roll") != outcome["roll"]
            or dice.get("success") is not outcome["success"] or dice.get("check_name") != row["label"]
            or (dice.get("roller_user_id") is not None and "uid:" + str(dice["roller_user_id"]) != roller)):
        return None
    return outcome


def _action(request):
    # The target has already been matched to one NPC. Keep the actual statement,
    # including negation, amounts and any evidence the investigator introduced.
    match = kp_continuity._ADDRESS.search(request)
    if match:
        request = request[:match.start(1)] + "对方" + request[match.end(1):]
    return kp_interactions._id(request.strip().rstrip("。！？!?"))


class PendingCheck:
    def __init__(self, interactions, progress_history, tool_state):
        self.resumed = False
        self._pending = None
        self._prior = None
        self._binding = None
        self._turn = interactions
        self._tools = tool_state
        if not self._eligible():
            return
        d = interactions.dialogue
        self._roller = f"uid:{d.user_id}"
        info = d.runtime.room_info
        self._binding = kp_interactions._id(info.get("id"), d.scenario, d.epoch, info.get("scenario_version"),
                                            self._roller, interactions.actor, interactions.npc, interactions.scene)
        self._action = _action(interactions.request)
        previous = next((item for item in reversed(progress_history or []) if isinstance(item, dict)
                         and (item.get("role") == "assistant" or item.get("compact"))), {})
        state = previous.get("dialogue_state")
        if not isinstance(state, dict) or state.get("scenario") != d.scenario or state.get("epoch") != d.epoch:
            return
        prior = state.get("pending_check")
        if (not isinstance(prior, dict) or prior.get("binding") != self._binding
                or tool_state.get("turn_checks") or tool_state.get("rolled_checks")):
            return
        # A matching conversation topic may omit a new offer or threat before the address.
        if prior.get("action") != self._action:
            return
        outcome = _outcome(prior)
        if outcome:
            self._prior = {"label": prior["label"], "tool": prior["tool"], "outcome": outcome}
            # No "message": the visible dice card was already delivered by the first request.
            tool_state["turn_checks"] = [{**self._prior, "roller": self._roller}]
            self.resumed = True

    def _eligible(self):
        i = self._turn
        return bool(i and i.actor and i.npc and i.scene and i.person and not i.joint and not i.recap
                    and not _PRIVATE.search(i.request) and not self._tools.get("private_used")
                    and not self._tools.get("kp_moved") and i.place == i.dialogue.place
                    and i.dialogue._valid(i.person) and i.dialogue._nearby(i.person))

    def finish(self, findings, text):
        self._pending = None
        if findings != {"npc_conflict"} or not self._binding or not self._eligible():
            return text
        row = self._prior
        if row is None:
            checks = self._tools.get("rolled_checks") or []
            if not isinstance(checks, list) or len(checks) != 1:
                return text
            outcome = _public_roll(checks[0], self._roller)
            if not outcome:
                return text
            row = {"label": checks[0]["label"], "tool": checks[0]["tool"], "outcome": outcome}
        self._pending = dict(row, binding=self._binding, action=self._action)
        result = "成功" if row["outcome"]["success"] else "失败"
        return f"{row['label']}检定{result}，结果已保留。交谈对象需要确认，请对同一人重述刚才的话，无需重投。"

    def checkpoint(self):
        return self._pending
