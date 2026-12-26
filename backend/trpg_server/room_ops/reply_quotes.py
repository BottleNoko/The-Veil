"""Link an actual KP turn to its public player messages, independent of arrival order."""
from dataclasses import dataclass, field

from flask import g

from trpg_server.room_ops.storage import mutate_messages


@dataclass
class ReplySources:
    ids: list[str]
    owners: list[str]
    text: str
    answer: str = ""
    published: dict = field(default_factory=dict)

    def quotes(self, messages):
        # Resolve while appending, using the existing room lock and message read.
        wanted = set(self.ids)
        found = {}
        for message in reversed(messages):
            if not isinstance(message, dict) or message.get("id") not in wanted:
                continue
            found[message["id"]] = message
            if len(found) == len(wanted):
                break
        quotes = []
        originals = []
        for mid, uid in zip(self.ids, self.owners):
            source = found.get(mid, {})
            meta = source.get("metadata") or {}
            if (source.get("type") != "player" or str(source.get("sender_id")) != uid
                    or not isinstance(meta, dict) or meta.get("chat_target") != "kp"
                    or any(row.get(k) for row in (source, meta) for k in
                           ("target_role", "prop_id", "private", "revealed_to", "private_intel", "kp_only"))):
                return []
            text = str(source.get("content") or "").strip()
            originals.append(text)
            excerpt = " ".join(text.split())
            quotes.append(dict(id=mid, sender=str(source.get("sender_name") or "")[:64],
                               character=str(meta.get("speaker_character") or "")[:64],
                               excerpt=excerpt[:120] + ("…" if len(excerpt) > 120 else "")))
        return quotes if "\n".join(originals) == self.text else []


def bind_turn_sources(data, ctx):
    """Only verified joint actions may refer to another participant's message."""
    if data.get("prop_id") or not data.get("ai_request_id"):
        return
    if data.get("joint_ids"):
        actions = ctx.tool_state.get("verified_actions") or []
        ids = [a.get("id") for a in actions]
        owners = [str(a["uid"]) for a in actions]
        text = "\n".join(a["content"] for a in actions)
    else:
        ids = data.get("source_ids")
        if not isinstance(ids, list):
            return
        owners = [str(ctx.user_id)] * len(ids)
        text = str(data.get("content") or "").strip()
    if (ids and all(isinstance(mid, str) and 0 < len(mid) <= 80 for mid in ids)
            and len(set(ids)) == len(ids)):
        g.kp_sources = ReplySources(ids, owners, text)


def save_reply(room_dir, message, sources):
    meta = message["metadata"]
    def append(messages):
        quotes = sources.quotes(messages)
        if quotes:
            meta["reply_quotes"] = quotes
            meta["reply_to_name"] = "、".join(dict.fromkeys(q["character"] or q["sender"] for q in quotes))
        messages.append(message)

    mutate_messages(room_dir, append)
    if meta.get("reply_quotes"):
        sources.published[message["id"]] = {k: meta[k] for k in ("reply_quotes", "reply_to_name")}
