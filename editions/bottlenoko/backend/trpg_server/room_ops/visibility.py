"""消息可见性：把道具收件人过滤下沉到读取层。

``messages.json`` 保存的是全量消息（含只发给部分玩家的 ``type=prop`` 卡片）。
所有把消息交给客户端的出口都必须经过这里，避免只修了 ``/messages`` 而
房间详情、回档节点、自动存档、团录导出等入口各漏一遍（B2）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from flask import session

from trpg_server.props import policy as props_policy
from trpg_server.room_ops.storage import _read_messages
from trpg_server.room_ops.message_window import recent


def viewer_is_kp(info: Mapping[str, Any] | None, viewer_id: Any = None) -> bool:
    from trpg_server.room_kp import is_room_kp
    return is_room_kp(info or {}, session.get("user_id") if viewer_id is None else viewer_id)


def visible_messages(
    room_dir: str | Path,
    info: Mapping[str, Any] | None = None,
    viewer_id: Any = None,
    *,
    is_kp: bool | None = None,
) -> list[Mapping[str, Any]]:
    """读取房间消息并按查看者过滤；``viewer_id`` 缺省取当前会话。"""
    return list(_visible(room_dir, info, viewer_id, is_kp))


def _visible(room_dir, info, viewer_id, is_kp=None, *, newest=False, rows=None):
    uid = session.get("user_id") if viewer_id is None else viewer_id
    from trpg_server.room_identity import watching, find_active_member
    if watching(find_active_member(info, uid)):
        uid, is_kp = None, False
    elif is_kp is None:
        is_kp = viewer_is_kp(info, uid)
    if rows is None:
        rows = _read_messages(room_dir) or []
    return props_policy.iter_visible(reversed(rows) if newest else rows, uid, is_kp=is_kp)



def filter_payload_messages(
    payload: Any,
    info: Mapping[str, Any] | None = None,
    viewer_id: Any = None,
    *,
    is_kp: bool | None = None,
) -> Any:
    """过滤节点/自动存档这类 ``{"messages": [...]}`` 结构，返回浅拷贝。

    非映射或不含消息列表时原样返回，调用方无需额外判断。
    """
    if not isinstance(payload, Mapping):
        return payload
    payload = {k:v for k,v in payload.items()
               if k not in ("state", "kp_history", "keeper_extensions", "kp_whispers", "kp_copilot",
                            "kp_bookkeeper", "keeper_suggestions", "suggestions_epoch")}
    messages = payload.get("messages")
    if not isinstance(messages, list):
        return dict(payload)
    uid = session.get("user_id") if viewer_id is None else viewer_id
    if is_kp is None:
        is_kp = viewer_is_kp(info, uid)
    result = dict(payload)
    result["messages"] = props_policy.filter_messages(messages, uid, is_kp=is_kp)
    return result


__all__ = ["filter_payload_messages", "viewer_is_kp", "visible_messages"]


def visible_page(room_dir, info, uid, limit, before=None):
    """从末尾按查看者权限取一页。游标只匹配可见消息，旧记录缺少 ID 时继续向前取。"""
    rows, partial = recent(room_dir, _read_messages)
    page = _page(_visible(room_dir, info, uid, newest=True, rows=rows or []), limit, before)
    # 旧游标、缺 ID 或末尾密信过多时，必须回到完整记录判断更早的页。
    if partial and (page is None or page["messages_before"] is None):
        return _page(_visible(room_dir, info, uid, newest=True), limit, before)
    return page


def _page(rows, limit, before):
    if before:
        for row in rows:
            if str(row.get("id") or "") == before:
                break
        else:
            return None
    page = []
    size = max(1, min(limit, 100))
    cursor = None
    for row in rows:
        # 多看到一条可见消息，才能确认还有更早的一页。
        if len(page) >= size and page[-1].get("id"):
            cursor = str(page[-1]["id"])
            break
        page.append(row)
    page.reverse()
    return {"messages": page, "messages_before": cursor}


def room_chat_payload(room_dir, info, uid):
    """Old clients and exports retain the full history. Member refreshes need none."""
    from flask import request
    limit = request.args.get("message_limit", type=int)
    if limit == 0:
        return {}
    if limit is None:
        return {"messages": visible_messages(room_dir, info, uid)}
    return visible_page(room_dir, info, uid, limit)
