"""Opt-in transport for the already authorized, visible tail of a room."""
import base64
import hmac
import json
import re
import time

from flask import current_app, request, session

from trpg_server.room_access import find_active_member
from trpg_server.room_identity import watching

WEEK = 7 * 24 * 3600
_CARD = ("name", "occupation", "profession", "class", "level", "race")
_TYPES = ("player", "narrator", "user", "assistant", "kp", "dm", "system", "chat")


def _projection(data):
    # Leave all IDs, timestamps, dice, props, attachments and card state on the live path.
    texts, cards = [], []
    messages = data.get("messages") or []
    if len(messages) > 50:
        return
    for i, row in enumerate(messages):
        if not isinstance(row, dict) or row.get("type") not in _TYPES:
            continue
        text = row.get("content")
        if isinstance(text, str) and 0 < len(text) <= 32768 and "data:" not in text.lower():
            texts.append([i, text])
    for i, member in enumerate(data.get("members") or []):
        card = member.get("character_card")
        if not member.get("is_active") or not isinstance(card, dict):
            continue
        summary = {k: card[k] for k in _CARD if k in card and (
            (isinstance(card[k], str) and len(card[k]) <= 100) or
            (k == "level" and type(card[k]) is int and 0 <= card[k] <= 1000))}
        if summary:
            cards.append([i, summary])
    if texts or cards:
        return [texts, cards]


def _overlap(directory, info, uid, current, tail):
    """Re-read the earlier window through the same visibility filter, never by raw file offsets."""
    from trpg_server.room_ops.visibility import visible_page
    cursor = request.headers.get("X-Veil-Tail","")
    if not re.fullmatch("[a-f0-9]{24}",cursor):
        return
    for count in range(1,len(current)):
        if tail(current[-1-count]) != cursor:
            continue
        page = visible_page(directory,info,uid,50+count)["messages"]
        if page[-len(current):] == current:
            return page[:-count], count
        break


def negotiate(info, data, directory):
    """Run only after membership checks, message filtering and card redaction."""
    token = request.headers.get("X-Veil-Return", "")
    uid = session.get("user_id")
    if not token or not uid or request.headers.get("X-Veil-Viewer") != str(uid):
        return
    secret = current_app.secret_key
    if (not secret or request.method != "GET" or request.args.get("message_limit") != "50"
            or info.get("archived") or session.get("impersonation_mode")):
        return
    member = find_active_member(info, uid)
    if not member or watching(member) or member.get("kp_suspended"):
        return
    parts = _projection(data)
    if not parts:
        return
    # Cache only the two whitelists. Bind the grant to the current viewer, seat,
    # exact ordered projection and issue time, including across deletes/rollbacks.
    scope = ["veil-return-v1", str(uid), session.get("role"), info.get("id"),
             member.get("room_role"), member.get("kp_seat"), info.get("kp_revision"),
             info.get("scenario_id"), info.get("scenario_version")]
    secret = secret.encode() if isinstance(secret, str) else secret
    def tail(message):
        mid = message.get("id")
        if mid is None:
            return ""
        ident = json.dumps(scope+[mid], separators=(",",":")).encode()
        return hmac.digest(secret,b"tail/"+ident,"sha256").hex()[:24]
    def version(rows, projection):
        raw = json.dumps(scope+[[r.get("id") for r in rows],projection], separators=(",",":")).encode()
        if len(raw)<=1024*1024:
            return hmac.digest(secret,raw,"sha256")
    def stamp(key,t):
        mac=hmac.digest(key,b"tag/"+str(t).encode(),"sha256")
        return f"{t}." + base64.urlsafe_b64encode(mac).decode().rstrip("=")
    def unlock(key,tag):
        return base64.b64encode(hmac.digest(key,b"key/"+tag.encode(),"sha256")).decode()
    rows = data["messages"]
    key = version(rows,parts)
    if not key:
        return
    now = int(time.time())
    issued = int(token[:10]) if re.fullmatch(r"[0-9]{10}\.[\w-]{43}", token, re.ASCII) else 0
    fresh = 0 <= now-issued < WEEK
    grant = {}
    if not fresh or not hmac.compare_digest(stamp(key,issued),token):
        overlap = fresh and _overlap(directory,info,uid,rows,tail)
        if overlap:
            old,count = overlap
            previous = version(old,_projection({"messages":old,"members":data["members"]}))
            if previous and hmac.compare_digest(stamp(previous,issued),token):
                # The whole prior projection is still visible. Only send the new suffix.
                grant.update(prior=unlock(previous,token), skip=len(old)+count-len(rows),
                             parts=[[[i,text] for i,text in parts[0] if i>=len(rows)-count],parts[1]])
        if not grant:
            issued = now
            grant["parts"]=parts
        token = stamp(key,issued)
    grant.update(tag=token,key=unlock(key,token),ttl=issued+WEEK-now,tail=tail(rows[-1]) if rows else "")
    # Do not modify the data held by the storage layer or any other caller.
    for i, _ in parts[0]:
        data["messages"][i] = {k: v for k, v in data["messages"][i].items() if k != "content"}
    for i, fields in parts[1]:
        target = data["members"][i]
        target["character_card"] = {k: v for k, v in target["character_card"].items() if k not in fields}
    data["_return"] = grant
