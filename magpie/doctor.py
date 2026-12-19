"""Base health checks; step 02 extends the list."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List

from magpie import settings as settings_mod
from magpie.tools import which


@dataclass
class Check:
    name: str
    ok: bool
    detail: str

    def to_dict(self):
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


def run_checks(settings: Dict[str, Any]) -> List[Check]:
    checks = []
    claude = which("claude")
    checks.append(Check("claude", claude is not None, claude or "not found on PATH"))
    kb = settings_mod.kb_dir(settings)
    checks.append(Check("kb_dir", True, str(kb) + (" (exists)" if kb.exists() else " (not created yet)")))
    return checks
