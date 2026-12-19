"""The knowledge-base note writer: clean names, fixed topics, never overwrites."""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import List

TOPICS = (
    "models-and-open-source-migration",
    "costs-and-invoices",
    "automation",
    "skills-technical",
    "skills-business",
)

TOPIC_NAMES = {
    "models-and-open-source-migration": "Models and open-source migration",
    "costs-and-invoices": "Costs and invoices",
    "automation": "Automation",
    "skills-technical": "Skills (technical)",
    "skills-business": "Skills (business)",
}

KINDS = ("article", "video")
MAX_SLUG = 60


def slugify(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text or "")
    folded = folded.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")
    if len(slug) > MAX_SLUG:
        cut = slug[:MAX_SLUG + 1]
        if cut.endswith("-") or "-" not in cut:
            slug = cut[:MAX_SLUG]
        else:
            slug = cut[:cut.rfind("-")]
        slug = slug.strip("-")
    return slug or "untitled"


@dataclass
class Note:
    title: str
    source: str
    kind: str
    ingested: date
    topics: List[str]
    summary: str
    why_it_matters: str
    key_points: List[str] = field(default_factory=list)
    source_details: List[str] = field(default_factory=list)

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError("kind must be one of %s" % (KINDS,))
        seen = []
        for t in self.topics:
            if t not in TOPICS:
                raise ValueError("unknown topic: %r" % (t,))
            if t not in seen:
                seen.append(t)
        self.topics = seen


def ensure_layout(kb_dir) -> None:
    kb = Path(kb_dir)
    (kb / "notes").mkdir(parents=True, exist_ok=True)
    (kb / "topics").mkdir(parents=True, exist_ok=True)


def _q(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def render_note(note: Note) -> str:
    lines = [
        "---",
        "title: %s" % _q(note.title),
        "source: %s" % _q(note.source),
        "kind: %s" % _q(note.kind),
        "ingested: %s" % _q(note.ingested.isoformat()),
        "topics: [%s]" % ", ".join(_q(t) for t in note.topics),
        "---",
        "",
        "# %s" % note.title,
        "",
        "**Topics:** " + ", ".join(
            "[%s](../topics/%s.md)" % (TOPIC_NAMES[t], t) for t in note.topics),
        "",
        "## Summary",
        "",
        note.summary,
        "",
        "## Why it matters for our AI stack",
        "",
        note.why_it_matters,
        "",
        "## Key points",
        "",
    ]
    lines += ["- %s" % p for p in note.key_points]
    lines += ["", "## Source details", ""]
    lines += ["- %s" % d for d in note.source_details]
    return "\n".join(lines) + "\n"


def write_note(kb_dir, note: Note) -> Path:
    ensure_layout(kb_dir)
    base = "%s-%s" % (note.ingested.isoformat(), slugify(note.title))
    text = render_note(note)
    notes = Path(kb_dir) / "notes"
    for n in range(1, 100):
        name = "%s.md" % base if n == 1 else "%s-%d.md" % (base, n)
        target = notes / name
        try:
            with open(str(target), "x", encoding="utf-8") as fh:
                fh.write(text)
            return target
        except FileExistsError:
            continue
    raise FileExistsError("no free note name for %s" % base)
