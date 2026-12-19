"""Cut a side file (full article text or transcript) into passages. Pure and deterministic."""
from __future__ import annotations

import re
from typing import List, NamedTuple

MAX_CHARS = 1200
_STAMP = re.compile(r"^\s*\[(\d{1,2}:\d{2}(?::\d{2})?)\]", re.M)
_BACK = re.compile(r"^\[Back to the note\]\([^)]*\)\s*$")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


class Chunk(NamedTuple):
    seq: int
    label: str
    text: str


def _drop_header(text: str) -> str:
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and lines[i].startswith("# "):
        i += 1
    out = [l for l in lines[i:] if not _BACK.match(l.strip())]
    return "\n".join(out)


def _split_sentences(text: str, limit: int) -> List[str]:
    pieces: List[str] = []
    cur = ""
    for sentence in _SENTENCE.split(text):
        while len(sentence) > limit:
            if cur:
                pieces.append(cur)
                cur = ""
            pieces.append(sentence[:limit])
            sentence = sentence[limit:]
        if cur and len(cur) + 1 + len(sentence) > limit:
            pieces.append(cur)
            cur = sentence
        else:
            cur = (cur + " " + sentence) if cur else sentence
    if cur:
        pieces.append(cur)
    return pieces


def _units(par: str, limit: int) -> List[str]:
    """A paragraph that fits is one unit; a longer one goes line by line, then by sentence."""
    if len(par) <= limit:
        return [par]
    out: List[str] = []
    for line in par.split("\n"):
        if not line.strip():
            continue
        out += [line] if len(line) <= limit else _split_sentences(line, limit)
    return out


def cut(text: str, max_chars: int = MAX_CHARS) -> List[Chunk]:
    body = _drop_header(text or "")
    out: List[Chunk] = []
    cur = ""
    cur_label = ""
    label = ""  # the last timestamp seen so far
    for par in re.split(r"\n\s*\n", body):
        par = par.strip()
        if not par:
            continue
        for unit in _units(par, max_chars):
            first = _STAMP.match(unit)
            unit_label = first.group(1) if first else label
            stamps = _STAMP.findall(unit)
            if stamps:
                label = stamps[-1]
            if cur and len(cur) + 2 + len(unit) > max_chars:
                out.append(Chunk(len(out), cur_label, cur))
                cur = ""
            if not cur:
                cur_label, cur = unit_label, unit
            else:
                cur += "\n\n" + unit
    if cur:
        out.append(Chunk(len(out), cur_label, cur))
    return out
