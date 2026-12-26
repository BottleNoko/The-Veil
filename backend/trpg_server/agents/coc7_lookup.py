"""Short, deterministic CoC7 rule lookups for adjudication, not every dialogue turn."""
import re

_TOPICS = (
    (r"濒死|濒临死亡", "濒死"),
    (r"急救|包扎|止血", "急救"),
    (r"重伤|重创", "重伤"),
    (r"中毒|毒素|毒剂|解毒", "中毒"),
    (r"临时性?疯狂|不定性?疯狂|疯狂发作", "疯狂发作"),
    (r"理智(?:值|检定|损失|判定)|掉理智|扣理智|(?<![a-z])(?:san|sc)(?![a-z])", "理智检定"),
    (r"孤注一[掷骰]|强推(?:检定|骰)", "孤注一掷"),
    (r"奖励骰|惩罚骰", "奖励骰和惩罚骰"),
    (r"追逐|追车", "追逐"),
    (r"开枪|射击|连射|扫射", "射击"),
    (r"战技|擒抱|抓人|制服他|缴械|摔倒对方", "战技"),
    (r"近战|反击|闪避|斗殴", "近身战斗"),
    (r"(?:过|投|申请|来)(?:一下|一次|一个)?灵感|灵感检定", "灵感检定"),
    (r"(?:过|投|进行|来|申请|请求)(?:一下|一次|一个)?(?:侦查|侦察|聆听|心理学|历史)|检定|大失败|大成功", "常规难度"),
)


def topic_for(text):
    for pattern, topic in _TOPICS:
        if re.search(pattern, text, re.I):
            return topic
    return ""


def topic_for_tools(completed):
    """KP may roll without the player naming a rule. Prefer specific checks."""
    if completed.intersection({"san.roll_sanity_check", "sanity.roll_sanity_check"}):
        return "理智检定"
    if "combat.attack" in completed:
        return "战斗动作"
    if completed.intersection({"check.roll_room_check", "dice.roll_coc_check"}):
        return "常规难度"
    return ""


def include_prefetch(usage, references):
    """Report only references actually provided to the KP. Keep distinct tool lookups."""
    if not references:
        return usage
    rules = usage["ruleset"]
    rules["called"] = usage["used"] = True
    rules["calls"] += 1
    existing = set(rules["citations"])
    added = [r for r in references if not r.get("citation") or r["citation"] not in existing]
    rules["chunks"] += len(added)
    usage["total_chunks"] += len(added)
    for target, key in (("ruleset_ids", "ruleset_id"), ("knowledge_versions", "knowledge_version"),
                        ("topics", "topic"), ("citations", "citation")):
        rules[target] = list(dict.fromkeys([*rules[target], *(str(r[key]) for r in references if r.get(key))]))
    rules["sources"] = max(rules["sources"], len(rules["citations"]))
    return usage
