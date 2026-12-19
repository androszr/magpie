"""The one place the fixed topics are written down."""
from __future__ import annotations

from typing import NamedTuple, Tuple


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
