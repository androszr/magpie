"""Helpers for the index tests: a temp knowledge base and a temp index folder."""
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from magpie import kb


def add_note(kb_dir, title, day="2026-06-01", summary="Plain.", why="W.", source=None, topics=("automation",),
             vendors=(), models=(), tools=(), tags=(), baseline="", kind="article", points=(), extra=None):
    y, m, d = [int(x) for x in day.split("-")]
    return kb.write_note(kb_dir, kb.Note(
        title=title, source=source or "https://example.com/%s" % abs(hash(title)), kind=kind,
        ingested=date(y, m, d), topics=list(topics), summary=summary, why_it_matters=why,
        key_points=list(points), summary_line=summary, vendors=list(vendors), models=list(models),
        tools=list(tools), tags=list(tags), baseline_relation=baseline,
        extra_front_matter=extra))


class IndexCase(unittest.TestCase):
    """A temp KB (self.kb) and a temp index folder; the real Application Support is never used."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.kb = os.path.join(self.tmp.name, "kb")
        self.index_dir = os.path.join(self.tmp.name, "index")
        p = mock.patch.dict(os.environ, {"MAGPIE_INDEX_DIR": self.index_dir,
                                         "MAGPIE_SETTINGS": os.path.join(self.tmp.name, "s.json"),
                                         "MAGPIE_ANALYTICS_LOG": os.path.join(self.tmp.name, "ev.jsonl")})
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("MAGPIE_FORCE_SCAN", None)
        Path(self.kb, "notes").mkdir(parents=True)

    def note(self, title, **kw):
        return add_note(self.kb, title, **kw)
