"""Public forms of address only. A job title never establishes presence."""
import re


_GROUPS = {
    "警察": ("警察", "警员", "警官", "民警"),
    "前台": ("前台", "接待员", "前台接待员", "前台职员"),
    "店员": ("店员", "售货员", "营业员"),
    "邮差": ("邮差", "邮递员"),
    "门房": ("门房", "门卫"),
    "医生": ("医生", "大夫"),
    "护士": ("护士",),
    "救护员": ("救护员", "急救员"),
}
_JOBS = {term: role for role, words in _GROUPS.items() for term in words}
WORDS = "|".join(sorted(_JOBS, key=len, reverse=True))
_TITLE = re.compile(r"^(?:(?:这|那|一)?(?:个|名|位)?(?:年轻|中年|年迈|年老)?)(" + WORDS + r")")
_SUFFIX = re.compile(r"(" + WORDS + r")$")
_NAME = re.compile(r"[一-鿿·]{2,12}|[A-Za-z][A-Za-z.'-]{1,24}")
_POLICE_ESCORT = re.compile(r"^(?:带领|带着|领着|率领)(?:[一二两三几数多]?[位名个])?(?:警察|巡警|警员)")


def split_title(label):
    """Keep the publicly used spelling. Never expand a name using a private node."""
    prefix = _TITLE.match(label)
    if prefix:
        rest = label[prefix.end():]
        if not rest:
            return prefix[1], _JOBS[prefix[1]]
        if _NAME.fullmatch(rest) and not rest.startswith(("的", "在", "和", "与", "向", "跟", "从", "们")):
            return rest, _JOBS[prefix[1]]
    suffix = _SUFFIX.search(label)
    if suffix and _NAME.fullmatch(label[:suffix.start()]):
        return label[:suffix.start()], _JOBS[suffix[1]]
    return label, None


def address(text, exact):
    """A complete occupational address, as distinct from '问警察局在哪里'."""
    match = _TITLE.match(text)
    if not match or (exact and match.end() != len(text)) or text[match.end():].startswith(("局", "署", "厅", "站")):
        return None
    return _JOBS[match[1]], match.end()


def identity(label, sentence):
    name, role = split_title(label)
    if not role and sentence.startswith(name) and _POLICE_ESCORT.match(sentence[len(name):]):
        role = "警察"
    return name, role


def title_role(title):
    """Match a public cast label, never free-form notes, hidden aliases or backstory."""
    label, *parts = re.split(r"[（(]", title, maxsplit=1)
    if parts:
        label_role = _JOBS.get(parts[0].rstrip("）)").strip())
        if label_role:
            return label_role
    return split_title(label.strip())[1]


def roles(person):
    result = {role for role in (person.get("roles") or ()) if role in _GROUPS}
    _, role = split_title(person["name"])
    if role:
        result.add(role)
    return result


def public_aliases(person):
    """Aliases of one witnessed person. Callers still check ambiguity and location."""
    if not person or not person.get("name"):
        return set()
    names = {person["name"]}
    if person.get("introduced"):
        names.add(person["introduced"])
    names.add(split_title(person["name"])[0])
    names.update({s.split("·")[0] for s in names if "·" in s and len(s.split("·")[0]) >= 2})
    for role in roles(person):
        names.update(_GROUPS[role])
    return names
