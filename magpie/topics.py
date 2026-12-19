"""The one place the fixed topics are written down, and the profile each knowledge base reads with."""
from __future__ import annotations

import contextlib
import re
import unicodedata
from typing import Iterator, List, NamedTuple, Optional, Sequence, Tuple

from magpie import prompts, textfold


class Topic(NamedTuple):
    slug: str
    name: str
    description: str


TOPICS: Tuple[Topic, ...] = (
    Topic("models-and-open-source-migration", "Models and migration to open source",
          "Which models we run: starting on a frontier model (Claude) and moving to "
          "open-source models for predictable invoices and shorter lead times."),
    Topic("costs-and-invoices", "Costs and invoices",
          "What the AI stack costs, how invoices behave, and how to keep them predictable."),
    Topic("automation", "Automation",
          "Automation first: where plain automation does the job, and where AI genuinely "
          "makes sense."),
    Topic("skills-technical", "Staff skills: technical",
          "Raising the capabilities of engineers and other technical roles."),
    Topic("skills-business", "Staff skills: business",
          "Raising the capabilities of business roles across the company."),
)

TOPIC_SLUGS: Tuple[str, ...] = tuple(t.slug for t in TOPICS)
BY_SLUG = {t.slug: t for t in TOPICS}


# ---------------------------------------------------------------- profiles
#
# A knowledge base reads every item against a profile: its purpose (the mission text at the
# top of every prompt) and its fixed topics. AI Corporate's profile is the mission file and the
# five topics above, unchanged; a knowledge base the person adds gets a mission built here from
# its "about" sentence and its own topics. One profile is active per command run (`use`), set
# by the command line before any work; every reader asks `active()`.

BUILTIN_ID = "ai-corporate"
BUILTIN_NAME = "AI Corporate"

_COUNT_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
                "ten", "eleven", "twelve")


class Profile(NamedTuple):
    id: str
    name: str
    mission: str
    topics: Tuple[Topic, ...]
    about: str = ""

    @property
    def slugs(self) -> Tuple[str, ...]:
        return tuple(t.slug for t in self.topics)

    @property
    def builtin(self) -> bool:
        return self.id == BUILTIN_ID

    def topic(self, slug: str) -> Optional[Topic]:
        for t in self.topics:
            if t.slug == slug:
                return t
        return None


def count_word(n: int) -> str:
    return _COUNT_WORDS[n] if 0 <= n < len(_COUNT_WORDS) else str(n)


def slugify(text: str, limit: int = 40) -> str:
    """Lower-case ASCII letters, digits and single hyphens (Polish letters folded first)."""
    folded = textfold.fold(text)
    folded = unicodedata.normalize("NFKD", folded).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")
    return slug[:limit].strip("-")


# The markers the prompts fence data with: text the person typed never carries one into a prompt.
_MARKER = re.compile(r"<{2,}[A-Za-z_]*(?:START|END)[A-Za-z_]*>{2,}")


def strip_markers(text: str) -> str:
    text = str(text or "")
    while True:
        new = _MARKER.sub("", text)
        new = re.sub(r"<{3,}", "<<", re.sub(r">{3,}", ">>", new))
        if new == text:
            return text
        text = new


def _sentence(text: str) -> str:
    text = " ".join(strip_markers(text).split()).rstrip(".")
    return text + "." if text else ""


def build_mission(name: str, about: str, topics: Sequence[Topic]) -> str:
    """An added knowledge base's purpose and topics, in mission.md's shape."""
    purpose = " ".join(strip_markers(about).split()).rstrip(".") or "notes about %s" % strip_markers(name)
    lines = ["- `%s`: %s" % (t.slug, _sentence(t.description) or _sentence(t.name)) for t in topics]
    return ("The knowledge base serves one purpose, and every ingested item is filed against it: "
            "%s.\n\nFile every item under one or more of these %s fixed topics, using the slug "
            "exactly:\n\n%s\n" % (purpose, count_word(len(topics)), "\n".join(lines)))


_MISSION: List[str] = []


def builtin_profile(name: str = BUILTIN_NAME) -> Profile:
    """AI Corporate: mission.md verbatim and the five topics above, whatever its label."""
    if not _MISSION:
        _MISSION.append(prompts.load("mission.md"))
    return Profile(BUILTIN_ID, name, _MISSION[0], TOPICS)


def added_profile(base_id: str, name: str, about: str, topics: Sequence[Topic]) -> Profile:
    tops = tuple(topics)
    return Profile(base_id, name, build_mission(name, about, tops), tops, about)


def mission_for(profile: Profile) -> str:
    return profile.mission


_ACTIVE: List[Profile] = []


def active() -> Profile:
    return _ACTIVE[-1] if _ACTIVE else builtin_profile()


def use(profile: Optional[Profile]) -> None:
    """Make `profile` the active one for the rest of this run (None: AI Corporate)."""
    del _ACTIVE[:]
    if profile is not None:
        _ACTIVE.append(profile)


@contextlib.contextmanager
def using(profile: Profile) -> Iterator[Profile]:
    saved = list(_ACTIVE)
    use(profile)
    try:
        yield profile
    finally:
        _ACTIVE[:] = saved
