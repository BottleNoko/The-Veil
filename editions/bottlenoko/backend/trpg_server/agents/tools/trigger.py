import logging
import re
from typing import Any, Mapping

from trpg_server.agents.narrative.redaction import (
    redact_map_text,
    scenario_has_map_layer,
    strip_trigger_asset_fields,
)
from trpg_server.agents.tools.base import AgentTool
from trpg_server.agents.trigger_system import find_trigger_definition, validate_trigger
from trpg_server.props import registry as props_registry
from trpg_server.scenario_store import build_trigger_message, find_trigger_by_id, load_scenario_by_id

logger = logging.getLogger(__name__)

# 触发器正文没有显式声明字段时，按这些「长正文槽位」的顺序找落点；都没有就退到
# 模板的第一个 textarea，再没有就用第一个字段。优先匹配，不猜语义。
_CONTENT_FIELD_PREFERENCE = ("body", "col1", "terms", "description", "items", "line", "summary", "occasion")


def _map_layer(context: Any) -> bool:
    room_info = context.room_info() if callable(getattr(context, "room_info", None)) else {}
    room_info = room_info if isinstance(room_info, dict) else {}
    return scenario_has_map_layer(
        getattr(context, "scenarios_dir", None),
        room_info.get("scenario_id"),
        room_info.get("scenario_version"),
    )


def _sanitize_message(message: Any, map_layer: bool) -> Any:
    """地图剧本的触发器消息只留文本；底图/附件地址不进模型工具结果。"""
    if not map_layer or not isinstance(message, dict):
        return message
    result = strip_trigger_asset_fields(dict(message))
    result["content"] = redact_map_text(result.get("content"))
    return result


def _condition_requires_check(condition: str) -> bool:
    text = condition.casefold()
    return any(
        marker in text
        for marker in ("检定", "鉴定", "判定", "技能", "属性", "灵感", "check", "roll", "skill", "attribute")
    )


def _check_evidence(condition, arguments, checks, tool_state):
    """普通房间按剧本里的技能与服务端检定核对。模型传的名称只能进一步约束。"""
    from trpg_server.agents.runtime import _check_label

    text = condition.casefold().replace("侦查", "侦察")
    explicit = _condition_requires_check(text)
    if not explicit and not re.search("成功|通过|失败|succeed|success", text):
        return None

    localize = getattr(checks, "localize_label", str)

    def label(name):
        return _check_label({"skill": localize(name)})

    names = {"侦察", "聆听", "说服", "取悦", "游泳", "力量", "体质", "敏捷", "智力", "魅力", "感知"}
    if callable(getattr(checks, "catalog_names", None)):
        names.update(checks.catalog_names())
        attributes = "STR CON SIZ DEX APP INT POW EDU LUC".split()
        names.update(attributes)
        names.update(map(localize, attributes))
    elif callable(getattr(checks, "list_check_names", None)):
        names.update(_check_label({"skill": item}) for item in checks.list_check_names({}))

    # 避免短名误中长专精，例如「射击」和「射击（手枪）」。
    # 英文短词需要完整匹配，start check 不是美术 (art) 检定。
    matched = {name.casefold() for name in names if len(name) > 1 and name.casefold() in text
               and (not name.isascii() or re.search(r"(?<![a-z])" + re.escape(name.casefold()) + r"(?![a-z])", text))}
    named = {label(name) for name in matched if not any(name != other and name in other for other in matched)}
    if not explicit and not named:
        return None
    result = tool_state.get("last_check")
    if not isinstance(result, dict) or not isinstance(result.get("success"), bool):
        return "conditional trigger requires a preceding dice/check tool result"
    actual = label(_check_label(result))
    declared = _check_label({"skill": arguments.get("check_name")})
    if declared and actual != label(declared):
        return "the preceding check does not match check_name"
    if named and actual not in named:
        return "the preceding check does not match the trigger condition"
    if len(named) > 1 and not re.search(r"或|任选|任一|/|\bor\b", text):
        return "compound trigger requires a separate keeper decision"
    if result["success"] != arguments["condition_met"]:
        return "condition_met does not match the preceding check result"
    return None


def _trigger_prop_declaration(spec: Any) -> dict[str, Any] | None:
    """读触发器 spec 上的「用某模板渲染」声明；没声明时返回 ``None``。

    触发器 schema 由另一条线在改，这里刻意只做鸭子类型，不校验 schema：
    两种写法都认——

    - ``"template": "letter-1920"``（字段取触发器内的 ``template_fields``）；
    - ``"template": {"id"|"template_id": ..., "fields": {...}, "title": ..., "wear": {...}}``。
    """
    if not isinstance(spec, Mapping):
        return None
    raw = spec.get("template")
    declaration: dict[str, Any] = {}
    if isinstance(raw, str):
        declaration["template_id"] = raw.strip()
    elif isinstance(raw, Mapping):
        declaration["template_id"] = str(raw.get("template_id") or raw.get("id") or "").strip()
        for key in ("title", "fields", "style", "wear", "redaction", "message"):
            if raw.get(key) not in (None, "", {}, []):
                declaration[key] = raw[key]
    else:
        return None
    if not declaration.get("template_id"):
        return None
    # 扁平写法：模板声明写在触发器顶层（触发器 spec 还没定稿，两种都留口子）。
    for source, target in (
        ("template_fields", "fields"),
        ("template_title", "title"),
        ("template_wear", "wear"),
    ):
        if target not in declaration and spec.get(source) not in (None, "", {}, []):
            declaration[target] = spec[source]
    return declaration


def _content_fields(manifest: Mapping[str, Any], content: str) -> dict[str, str]:
    """把触发器正文填进模板的一个长文本字段。"""
    fields = [item for item in manifest.get("fields") or [] if isinstance(item, Mapping) and item.get("key")]
    if not fields or not content:
        return {}
    by_key = {str(item.get("key")): item for item in fields}
    for key in _CONTENT_FIELD_PREFERENCE:
        if key in by_key:
            return {key: content}
    textarea = next(
        (item for item in fields if str(item.get("type") or "") == "textarea"),
        fields[0],
    )
    return {str(textarea.get("key")): content}


def _publish_trigger_prop(trigger_spec: Any, message: Any, context: Any) -> dict[str, Any] | None:
    """触发器揭示时优先渲染成道具；取不到就返回 ``None`` 让调用方回退纯文本。

    任何一步失败都只记日志（``fallback_reason=...``），不抛异常、不改触发器的
    揭示结果——这条线只是「能做成实物就做成实物」的增强。
    """
    declaration = _trigger_prop_declaration(trigger_spec)
    if declaration is None:
        return None
    template_id = str(declaration.get("template_id") or "")
    trigger_id = str(
        (trigger_spec.get("id") if isinstance(trigger_spec, Mapping) else "") or ""
    )
    try:
        manifest = props_registry.get_template(template_id)
    except Exception as exc:  # noqa: BLE001 - 模板不存在/坏了都走纯文本回退
        logger.warning(
            "trigger prop fallback trigger_id=%s template=%s fallback_reason=%s",
            trigger_id,
            template_id,
            f"template_unavailable:{exc}",
        )
        return None

    content = str((message or {}).get("content") or "").strip() if isinstance(message, Mapping) else ""
    declared_fields = declaration.get("fields")
    fields = dict(declared_fields) if isinstance(declared_fields, Mapping) else _content_fields(manifest, content)
    arguments: dict[str, Any] = {
        "template_id": template_id,
        "title": str(declaration.get("title") or (message or {}).get("sender_name") or manifest.get("name") or template_id),
        "fields": fields,
        # 触发器的揭示面向整个房间；按收件人定向投递是道具工具自己的参数。
        "to": "all",
    }
    for key in ("style", "wear", "redaction", "message"):
        if declaration.get(key) not in (None, "", {}, []):
            arguments[key] = declaration[key]

    try:
        from trpg_server.agents.tools.props import execute_publish_prop

        result = execute_publish_prop(arguments, context)
    except Exception as exc:  # noqa: BLE001 - 渲染失败不能打断触发器揭示
        logger.warning(
            "trigger prop render crashed trigger_id=%s template=%s fallback_reason=%s",
            trigger_id,
            template_id,
            exc,
            exc_info=True,
        )
        return None
    if not result.get("ok"):
        logger.warning(
            "trigger prop fallback trigger_id=%s template=%s fallback_reason=%s",
            trigger_id,
            template_id,
            result.get("error") or "publish_failed",
        )
        return None
    logger.info(
        "trigger prop rendered trigger_id=%s template=%s prop_id=%s",
        trigger_id,
        template_id,
        result.get("prop_id"),
    )
    return result


def _reveal_library_trigger(
    scenario: dict[str, Any], trigger_id: Any, context: Any, arguments: dict[str, Any]
) -> dict[str, Any]:
    """解析并揭示「触发器资源库」中的触发器（scenario.trigger_cards / 模块附件）。

    场景栏位触发器由 find_trigger_by_id 处理，资源库触发器没有内联 content，
    内容来自 attachment.resourceRef。这里复用 validate_trigger（条件、剧本版本、
    可见性、剧透等级、是否已触发等）做权威校验，避免 KP 直接泄露未解锁内容。
    """
    definition = find_trigger_definition(scenario, str(trigger_id))
    if not definition:
        return {"error": f"trigger {trigger_id} was not found", "trigger_id": trigger_id}

    room_state = context.room_state() if callable(getattr(context, "room_state", None)) else {}
    room_state = room_state if isinstance(room_state, dict) else {}
    room_info = context.room_info() if callable(getattr(context, "room_info", None)) else {}
    room_info = room_info if isinstance(room_info, dict) else {}

    validation = validate_trigger(
        str(trigger_id),
        {**room_state, "scenario_version": room_info.get("scenario_version")},
        scenario,
        # 工具的返回值会进入房间聊天，也可能作为道具发给全员。
        audience="player",
    )
    if not validation.get("ok"):
        return {
            "error": f"trigger {trigger_id} was not approved: {validation.get('reason')}",
            "trigger_id": trigger_id,
            "reason": validation.get("reason"),
        }

    approved = validation.get("trigger") or {}
    attachments = [item for item in approved.get("attachments", []) if isinstance(item, dict)]
    contents: list[str] = []
    for attachment in attachments:
        resource = attachment.get("resourceRef") or {}
        if resource.get("content"):
            contents.append(str(resource["content"]))
        elif resource.get("url"):
            contents.append(f"[{resource.get('alt')}]({resource.get('url')})")
    if not contents:
        return {"error": f"trigger {trigger_id} has no revealable content", "trigger_id": trigger_id}

    message = _sanitize_message(
        {
            "type": "trigger",
            "sender_name": str(approved.get("text") or f"触发器{trigger_id}"),
            "avatar": "",
            "content": "\n\n".join(contents),
            "metadata": {
                "trigger_id": str(trigger_id),
                "content_mode": "attachment",
                "scene_id": approved.get("sceneId"),
            },
        },
        _map_layer(context),
    )
    prop_result = _publish_trigger_prop(approved, message, context)
    if prop_result is not None:
        return {
            "triggered": True,
            "trigger_id": str(trigger_id),
            "condition": attachments[0].get("condition") if attachments else None,
            "rendered_as": "prop",
            "prop_id": prop_result.get("prop_id"),
            "template_id": prop_result.get("template_id"),
            "message": prop_result.get("summary"),
        }
    return {
        "triggered": True,
        "trigger_id": str(trigger_id),
        "condition": attachments[0].get("condition") if attachments else None,
        "direct_message": message,
        "message": message,
    }


def reveal_scenario_trigger(arguments: dict[str, Any], context: Any) -> dict[str, Any]:
    room_info = context.room_info()
    scenario_id = room_info.get("scenario_id")
    if scenario_id in (None, ""):
        return {"error": "current room has no bound scenario"}

    trigger_id = arguments.get("trigger_id") or arguments.get("id")
    if trigger_id in (None, ""):
        return {"error": "trigger_id is required"}

    scenarios_dir = context.scenarios_dir
    if not scenarios_dir:
        return {"error": "scenarios directory is not configured"}

    _, scenario = load_scenario_by_id(scenarios_dir, scenario_id, scenario_version=room_info.get("scenario_version"))
    if not scenario:
        return {"error": f"scenario {scenario_id} was not found"}

    trigger = find_trigger_by_id(scenario, trigger_id)
    if not trigger:
        # 场景栏位触发器未命中时回退到「触发器资源库」（trigger_cards / 模块附件）。
        return _reveal_library_trigger(scenario, trigger_id, context, arguments)

    if trigger.get("visibility") == "kp_only":
        return {"error": "visibility_denied", "trigger_id": trigger_id}
    condition = str(trigger.get("condition") or "").strip()
    condition_met = arguments.get("condition_met")
    tool_state = getattr(context, "tool_state", {}) or {}
    is_explicit_trigger_request = bool(tool_state.get("allow_unconditional_trigger"))
    if not condition and not is_explicit_trigger_request:
        return {
            "error": (
                "trigger has no explicit condition; do not reveal it automatically. "
                "A room manager must use the manual trigger command."
            ),
            "trigger_id": trigger_id,
        }
    if condition:
        if not isinstance(condition_met, bool):
            return {
                "error": "condition_met must be provided for conditional triggers",
                "trigger_id": trigger_id,
                "condition": condition,
            }
        from trpg_server.agents.tools.dice import _checks_capability
        checks = _checks_capability(room_info.get("ruleset_id") or scenario.get("ruleset_id"))
        rejection = _check_evidence(condition, arguments, checks, tool_state)
        if rejection:
            return {"error": rejection, "trigger_id": trigger_id, "condition": condition}
        if not condition_met:
            return {
                "triggered": False,
                "trigger_id": trigger_id,
                "condition": condition,
                "message": "trigger condition was not met",
            }

    message = build_trigger_message(scenario, trigger_id)
    if not message:
        return {"error": f"trigger {trigger_id} was not found"}
    message = _sanitize_message(message, _map_layer(context))

    # 「线索是实体文件」时优先渲染成道具（声明了 template 才走这条）；取不到就回退纯文本。
    prop_result = _publish_trigger_prop(trigger, message, context)
    if prop_result is not None:
        return {
            "triggered": True,
            "condition": condition,
            "rendered_as": "prop",
            "prop_id": prop_result.get("prop_id"),
            "template_id": prop_result.get("template_id"),
            "message": prop_result.get("summary"),
        }

    return {
        "triggered": True,
        "condition": condition,
        "direct_message": message,
        "message": message,
    }


def reveal_trigger_after_check(trigger_id: Any, success: bool, context: Any, result=None) -> dict[str, Any]:
    """在检定完成的同一轮内按检定结果揭示触发器。

    检定工具可选的 ``trigger_id`` 参数会走到这里：复用 :func:`reveal_scenario_trigger`
    的全部条件/版本/可见性/剧透校验，并强制以工具自身算出的 ``success`` 作为
    ``condition_met``，模型无法改写判定。检定失败时不显示内容，与 kp.md 一致。
    """
    if not success:
        return {
            "triggered": False,
            "trigger_id": str(trigger_id),
            "message": "check failed; trigger content withheld",
        }
    tool_state = getattr(context, "tool_state", None)
    if isinstance(tool_state, dict):
        # reveal_scenario_trigger 会校验「前一次检定」的存在与结果；同轮合并时先写入，
        # 使语义与原先「先检定、再单独调用触发器工具」完全等价。
        from trpg_server.agents.runtime import _check_label
        tool_state["last_check"] = {"success": True, "skill": _check_label(result)}
    return reveal_scenario_trigger({"trigger_id": trigger_id, "condition_met": True}, context)


REVEAL_SCENARIO_TRIGGER_TOOL = AgentTool(
    name="trigger.reveal_scenario_trigger",
    description=(
        "Reveal a stored trigger by id after its condition has been evaluated. Supports both scene-slot triggers "
        "and triggers from the scenario trigger library (trigger_cards). "
        "For check-based conditions, a preceding check.roll_room_check or dice.roll_coc_check result is required. "
        "Do not invent trigger content."
    ),
    parameters={
        "type": "object",
        "properties": {
            "trigger_id": {
                "type": ["integer", "string"],
                "description": "场景栏位触发器为数字 id；触发器资源库卡片为字符串 id（如 trg_...）。",
            },
            "condition_met": {
                "type": "boolean",
                "description": "Whether the trigger condition is satisfied after evaluating the current action and any check result.",
            },
            "check_name": {
                "type": "string",
                "description": "The skill or attribute name used by the preceding check, when applicable.",
            },
        },
        "required": ["trigger_id"],
    },
    handler=reveal_scenario_trigger,
)
