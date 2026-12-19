"""The knowledge bases: AI Corporate (the `kb_dir` folder) plus the ones the person adds.

The one owner of the settings keys `knowledge_bases` and `current_kb`. AI Corporate is
not stored: its folder is always `kb_dir`, its purpose and topics are the built-in
mission and five topics, and an entry with its id may only carry a new name. Reading
never writes; every change goes through `settings.update_raw`, which keeps every other
key. Unlisting a knowledge base never deletes its folder, its notes or its index.
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

from magpie import kb_db
from magpie import settings as settings_mod
from magpie import topics as topics_mod
from magpie.topics import BUILTIN_ID, BUILTIN_NAME, Profile, Topic

KEY = "knowledge_bases"
CURRENT_KEY = "current_kb"
MAX_NAME = 60
MAX_ABOUT = 600
MAX_TOPICS = 12
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
GENERAL = Topic("general", "General", "")

REASONS = ("unknown_base", "builtin_base", "name_taken", "bad_name", "bad_about", "bad_path",
           "path_overlaps", "bad_topics")
_TEXT = {
    "unknown_base": "no knowledge base named %s",
    "builtin_base": "AI Corporate's purpose and topics are built in, and it cannot be unlisted",
    "name_taken": "another knowledge base is already called %s",
    "bad_name": "a name is 1 to 60 characters with no control characters",
    "bad_about": "the description is at most 600 characters",
    "bad_path": ("the folder must be an absolute folder path: not a file, an app bundle, the home "
                 "folder or a folder holding Magpie's own settings or index"),
    "path_overlaps": "that folder is, or sits inside or around, another knowledge base's folder",
    "bad_topics": "topics are 1 to 12 different names, each with a letter or digit",
}


class BaseError(Exception):
    def __init__(self, reason: str, subject: str = ""):
        text = _TEXT.get(reason, reason)
        super().__init__(text % subject if "%s" in text else text)
        self.reason = reason


class KnowledgeBase(NamedTuple):
    id: str
    name: str
    path: str
    about: str
    topics: Tuple[Topic, ...]
    builtin: bool


# ---------------------------------------------------------------- reading

def _good_name(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    name = value.strip()
    if not name or len(name) > MAX_NAME or _CONTROL.search(name):
        return None
    return name


def _topics_of(value: Any) -> Optional[Tuple[Topic, ...]]:
    if value is None:
        return (GENERAL,)
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_TOPICS:
        return None
    out: List[Topic] = []
    for t in value:
        if not isinstance(t, dict):
            return None
        slug = t.get("slug")
        if not isinstance(slug, str) or not SLUG_RE.match(slug) or slug in [x.slug for x in out]:
            return None
        name = _good_name(t.get("name")) or slug
        desc = t.get("description")
        desc = " ".join(desc.split()) if isinstance(desc, str) else ""
        out.append(Topic(slug, name, desc[:MAX_ABOUT]))
    return tuple(out)


def _entry(raw: Any) -> Optional[KnowledgeBase]:
    if not isinstance(raw, dict):
        return None
    bid, name, path = raw.get("id"), _good_name(raw.get("name")), raw.get("path")
    if not isinstance(bid, str) or not ID_RE.match(bid) or bid == BUILTIN_ID or name is None:
        return None
    if not isinstance(path, str) or not path.strip() or _CONTROL.search(path):
        return None
    path = os.path.expanduser(path.strip())
    if not os.path.isabs(path):
        return None
    about = raw.get("about", "")
    if about is None:
        about = ""
    if not isinstance(about, str) or len(about) > MAX_ABOUT:
        return None
    tops = _topics_of(raw.get("topics"))
    if tops is None:
        return None
    return KnowledgeBase(bid, name, path, about.strip(), tops, False)


def builtin(settings: Dict[str, Any], name: str = BUILTIN_NAME) -> KnowledgeBase:
    return KnowledgeBase(BUILTIN_ID, name, str(settings_mod.kb_dir(settings)), "",
                         topics_mod.TOPICS, True)


def load(settings: Dict[str, Any]) -> Tuple[List[KnowledgeBase], str, List[str]]:
    """(every knowledge base, AI Corporate first; the current id; warnings). Never writes."""
    warnings: List[str] = []
    name = BUILTIN_NAME
    added: List[KnowledgeBase] = []
    raw = settings.get(KEY)
    if raw is not None and not isinstance(raw, list):
        warnings.append("the knowledge bases in the settings file are not a list; only AI Corporate is used")
        raw = []
    renamed = False
    for i, item in enumerate(raw or [], 1):
        if isinstance(item, dict) and item.get("id") == BUILTIN_ID:
            good = _good_name(item.get("name"))
            if renamed or good is None:
                warnings.append("knowledge base %d in the settings file is not valid; skipped" % i)
            else:
                name, renamed = good, True
            continue
        b = _entry(item)
        if b is None:
            warnings.append("knowledge base %d in the settings file is not valid; skipped" % i)
        elif any(x.id == b.id for x in added):
            warnings.append("knowledge base %d in the settings file repeats the id %s; skipped" % (i, b.id))
        else:
            added.append(b)
    found = [builtin(settings, name)] + added
    current = settings.get(CURRENT_KEY)
    if current is None:
        current = BUILTIN_ID
    elif not isinstance(current, str) or current not in [b.id for b in found]:
        warnings.append("current knowledge base not found; using AI Corporate")
        current = BUILTIN_ID
    return found, current, warnings


def find(found: Sequence[KnowledgeBase], name_or_id: str) -> Optional[KnowledgeBase]:
    """By id exactly, else by name ignoring case."""
    key = str(name_or_id or "").strip()
    for b in found:
        if b.id == key:
            return b
    folded = key.casefold()
    for b in found:
        if b.name.casefold() == folded:
            return b
    return None


def _real(path: str) -> str:
    return os.path.realpath(os.path.expanduser(str(path)))


def for_folder(found: Sequence[KnowledgeBase], path: str) -> Optional[KnowledgeBase]:
    """The listed knowledge base whose folder is `path` (symlinks resolved, case ignored), if any."""
    key = _key(path)
    for b in found:
        if _key(b.path) == key:
            return b
    return None


def profile(b: KnowledgeBase) -> Profile:
    if b.builtin:
        return topics_mod.builtin_profile(b.name)
    return topics_mod.added_profile(b.id, b.name, b.about, b.topics)


def current(settings: Dict[str, Any]) -> KnowledgeBase:
    found, cur, _ = load(settings)
    return find(found, cur) or found[0]


# ---------------------------------------------------------------- checks

def _key(path: str) -> str:
    """A folder as compared: symlinks resolved, case folded (APFS ignores case)."""
    return _real(path).casefold()


def _inside(a: str, b: str) -> bool:
    """Whether folder key `a` is `b` or sits inside it."""
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def _forbidden_roots() -> List[str]:
    """Folders a knowledge base may never be, nor contain: the home folder, Magpie's own
    settings folder and its search-index folder."""
    return [os.path.expanduser("~"), str(settings_mod.settings_path().parent), str(kb_db.index_dir())]


def _check_path(path: Any, others: Sequence[KnowledgeBase]) -> str:
    if not isinstance(path, str) or not path.strip() or _CONTROL.search(path):
        raise BaseError("bad_path")
    path = os.path.expanduser(path.strip())
    if not os.path.isabs(path):
        raise BaseError("bad_path")
    path = os.path.normpath(path)
    if os.path.exists(path) and not os.path.isdir(path):
        raise BaseError("bad_path")
    if os.path.splitext(path.rstrip(os.sep))[1].lower() in (".app", ".bundle"):
        raise BaseError("bad_path")
    mine = _key(path)
    for o in others:
        theirs = _key(o.path)
        if _inside(mine, theirs) or _inside(theirs, mine):
            raise BaseError("path_overlaps")
    for root in _forbidden_roots():
        if _inside(_key(root), mine):
            raise BaseError("bad_path")
    return path


def _check_name(name: Any, others: Sequence[KnowledgeBase]) -> str:
    """A usable, unique name. `others` are the other knowledge bases: a name may not equal
    another's name or id, ignoring case, so `--base` is never ambiguous."""
    good = _good_name(name)
    if good is None:
        raise BaseError("bad_name")
    folded = good.casefold()
    if any(o.name.casefold() == folded or o.id.casefold() == folded for o in others):
        raise BaseError("name_taken", good)
    return good


def _check_about(about: Any) -> str:
    text = " ".join(str(about or "").split())
    if len(text) > MAX_ABOUT or _CONTROL.search(text):
        raise BaseError("bad_about")
    return text


def _short_hash(text: str, n: int) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:n]


def id_for(name: str) -> str:
    """The id a name gets: its ASCII slug, or `kb-<hash>` for a name with no Latin letter or digit."""
    return topics_mod.slugify(name) or "kb-%s" % _short_hash(name.casefold(), 8)


def make_topics(names: Sequence[str]) -> Tuple[Topic, ...]:
    if not names:
        return (GENERAL,)
    if len(names) > MAX_TOPICS:
        raise BaseError("bad_topics")
    out: List[Topic] = []
    for n in names:
        name = _good_name(n)
        if not name:
            raise BaseError("bad_topics")
        slug = topics_mod.slugify(name, 48) or "topic-%s" % _short_hash(name.casefold(), 8)
        if slug in [t.slug for t in out]:
            raise BaseError("bad_topics")
        out.append(Topic(slug, name, ""))
    return tuple(out)


def _topic_dicts(tops: Sequence[Topic]) -> List[Dict[str, str]]:
    return [{"slug": t.slug, "name": t.name, "description": t.description} for t in tops]


def _safe_folder_name(name: str) -> str:
    return name.replace("/", "-").replace(":", "-").strip(". ") or "Knowledge base"


# ---------------------------------------------------------------- writing
#
# Every check runs inside the `update_raw` mutator, against the file as it is read for the
# write, so two commands cannot both pass a check on an older copy and then both write.

def _registry(raw: Dict[str, Any]) -> Tuple[Dict[str, Any], List[KnowledgeBase]]:
    """The settings as `load()` would read them from this raw object, and the knowledge bases."""
    s = dict(settings_mod.DEFAULTS)
    for key, value in raw.items():
        if key not in settings_mod.DEFAULTS or settings_mod._valid(key, value):
            s[key] = value
    found, _, _ = load(s)
    return s, found


def _resolve(found: Sequence[KnowledgeBase], name_or_id: str) -> KnowledgeBase:
    b = find(found, name_or_id)
    if b is None:
        raise BaseError("unknown_base", str(name_or_id))
    return b


def _entries(raw: Dict[str, Any]) -> List[Any]:
    items = raw.get(KEY)
    if not isinstance(items, list):
        items = []
        raw[KEY] = items
    return items


def _first_entry(items: List[Any], bid: str) -> Optional[Dict[str, Any]]:
    for item in items:
        if isinstance(item, dict) and item.get("id") == bid:
            return item
    return None


def _reload(bid: str) -> KnowledgeBase:
    s, _ = settings_mod.load()
    return _resolve(load(s)[0], bid)


def _make_folder(folder: str) -> bool:
    existed = os.path.isdir(folder)
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        raise BaseError("bad_path")
    return existed


def add(name: str, path: Optional[str] = None, about: str = "",
        topics: Sequence[str] = ()) -> Tuple[KnowledgeBase, bool]:
    """Add a knowledge base; (the base, whether its folder already existed)."""
    text = _check_about(about)
    tops = make_topics(list(topics))
    out: Dict[str, Any] = {}

    def change(raw):
        s, found = _registry(raw)
        good = _check_name(name, found)
        base_id = id_for(good)
        taken = {b.id for b in found}
        candidate, n = base_id, 2
        while candidate in taken:
            suffix = "-%d" % n
            candidate = base_id[:40 - len(suffix)].rstrip("-") + suffix
            n += 1
        folder_arg = path
        if folder_arg is None or not str(folder_arg).strip():
            parent = os.path.dirname(str(settings_mod.kb_dir(s)).rstrip(os.sep))
            folder_arg = os.path.join(parent, _safe_folder_name(good))
        folder = _check_path(folder_arg, found)
        out["existed"] = _make_folder(folder)
        out["id"] = candidate
        _entries(raw).append({"id": candidate, "name": good, "path": folder, "about": text,
                              "topics": _topic_dicts(tops)})
    settings_mod.update_raw(change)
    return _reload(out["id"]), out["existed"]


def rename(name_or_id: str, new_name: str) -> KnowledgeBase:
    out: Dict[str, str] = {}

    def change(raw):
        _, found = _registry(raw)
        b = _resolve(found, name_or_id)
        good = _check_name(new_name, [o for o in found if o.id != b.id])
        items = _entries(raw)
        entry = _first_entry(items, b.id)
        if entry is None:
            items.append({"id": b.id, "name": good})
        else:
            entry["name"] = good
        out["id"] = b.id
    settings_mod.update_raw(change)
    return _reload(out["id"])


def check_builtin_path(path: str) -> str:
    """The checked folder for AI Corporate (`kb_dir`): no overlap with another knowledge base,
    never the home folder or Magpie's own folders. Raises BaseError."""
    s, _ = settings_mod.load()
    found, _, _ = load(s)
    return _check_path(path, [o for o in found if not o.builtin])


def edit(name_or_id: str, about: Optional[str] = None, topics: Optional[Sequence[str]] = None,
         path: Optional[str] = None) -> KnowledgeBase:
    new_about = _check_about(about) if about is not None else None
    new_topics = make_topics(list(topics)) if topics is not None else None
    out: Dict[str, str] = {}

    def change(raw):
        _, found = _registry(raw)
        b = _resolve(found, name_or_id)
        out["id"] = b.id
        others = [o for o in found if o.id != b.id]
        if b.builtin:
            if about is not None or topics is not None:
                raise BaseError("builtin_base")
            if path is not None:
                folder = _check_path(path, others)
                try:
                    raw["kb_dir"] = settings_mod.coerce("kb_dir", folder)
                except ValueError:
                    raise BaseError("bad_path")
            return
        fields: Dict[str, Any] = {}
        if new_about is not None:
            fields["about"] = new_about
        if new_topics is not None:
            fields["topics"] = _topic_dicts(new_topics)
        if path is not None:
            folder = _check_path(path, others)
            _make_folder(folder)
            fields["path"] = folder
        entry = _first_entry(_entries(raw), b.id)
        if entry is not None:
            entry.update(fields)
    settings_mod.update_raw(change)
    return _reload(out["id"])


def remove(name_or_id: str) -> KnowledgeBase:
    """Unlist a knowledge base. Its folder, notes and index stay on disk."""
    out: Dict[str, KnowledgeBase] = {}

    def change(raw):
        _, found = _registry(raw)
        b = _resolve(found, name_or_id)
        if b.builtin:
            raise BaseError("builtin_base")
        items = _entries(raw)
        items[:] = [i for i in items if not (isinstance(i, dict) and i.get("id") == b.id)]
        if raw.get(CURRENT_KEY) == b.id:
            raw[CURRENT_KEY] = BUILTIN_ID
        out["b"] = b
    settings_mod.update_raw(change)
    return out["b"]


def use(name_or_id: str) -> KnowledgeBase:
    out: Dict[str, KnowledgeBase] = {}

    def change(raw):
        _, found = _registry(raw)
        b = _resolve(found, name_or_id)
        raw[CURRENT_KEY] = b.id
        out["b"] = b
    settings_mod.update_raw(change)
    return out["b"]


def to_json(b: KnowledgeBase, current_id: str) -> Dict[str, Any]:
    return {"id": b.id, "name": b.name, "path": b.path, "about": b.about,
            "topics": _topic_dicts(b.topics), "builtin": b.builtin,
            "current": b.id == current_id, "exists": os.path.isdir(b.path)}
