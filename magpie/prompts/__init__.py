from __future__ import annotations

from pathlib import Path


def load(name: str) -> str:
    return (Path(__file__).parent / name).read_text(encoding="utf-8")
