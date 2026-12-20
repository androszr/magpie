"""Read slide text on this Mac: Apple Vision through a small Swift helper, then code builds the record.

The helper (`magpie/ocr/ocr_frames.swift`) is compiled once with the Mac's own developer tools into
`<settings folder>/tools/slide-ocr-<key>/magpie-ocr`, keyed by the source's sha256, and reused. One
helper run reads every picture of a video. `build_record` is pure: it turns the lines Vision found
into the slide record (chrome removed, title, column order, repeats collapsed) and picks the few
pictures the final note call may still open. Any whole-run failure is `OcrUnavailable(reason)`, and
the caller falls back to Claude reading the pictures. Plan `plans/2026-12-20-on-device-slide-ocr.md`.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import statistics
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

from magpie import frames as frames_mod
from magpie import settings as settings_mod
from magpie import tools

SOURCE = Path(__file__).parent / "ocr" / "ocr_frames.swift"
HELPER_NAME = "magpie-ocr"
FOLDER_PREFIX = "slide-ocr-"
SWITCH = "MAGPIE_SLIDE_OCR"   # "off" turns the helper off (the test suite always sets it)
XCODE_SELECT = "/usr/bin/xcode-select"
XCRUN = "/usr/bin/xcrun"
COMPILE_TIMEOUT = 300
PRUNE_AFTER_SECONDS = 7 * 24 * 3600   # an older helper's folder is removed only after a week

OCR_LANGUAGES = ("pl-PL", "en-US")
OCR_TIMEOUT_BASE = 600          # the first picture warms Vision up (68 s idle, 245 s on a loaded Mac)
OCR_TIMEOUT_PER_FRAME = 2
OCR_TIMEOUT_MAX = 5400          # 2,400 frames
OCR_MAX_LINES = 200
OCR_MAX_LINE_CHARS = 500
OCR_MIN_READ_SHARE = 0.5        # fewer pictures read than this, after the retry: Claude reads them

OCR_MIN_CONFIDENCE = 0.4        # Vision's accurate level answers mostly 1.0, 0.5 or 0.3; 0.3 is noise
OCR_MIN_HEIGHT = 0.008
OCR_MIN_CHARS = 6               # fewer letters and digits than this after chrome: no text on screen
OCR_TITLE_ZONE = 0.3
TITLE_SIZE_SHARE = 0.85
TITLE_MAX_LINES = 3
TITLE_MAX_CHARS = 300
CHROME_MIN_FRAMES = 5
CHROME_SHARE = 0.4
CHROME_LISTED_MAX = 20
CHROME_CANDIDATE_SHARE = 0.1   # a line on at least this share of pictures may absorb OCR variants
CHROME_FUZZY_RATIO = 0.85      # how alike a variant must be (difflib ratio) to fold into it
REPEAT_RATIO = 0.85            # how alike two pictures' title and lines must be to count as a repeat
DIAGRAM_MIN_LINES = 6
DIAGRAM_MAX_MEDIAN_CHARS = 25
DIAGRAM_MIN_SPREAD_X = 0.5
DIAGRAM_MIN_SPREAD_Y = 0.4
SPARSE_MAX_CHARS = 60

REASONS = ("disabled", "no_toolchain", "compile_failed", "run_failed", "timeout", "bad_output")


class OcrUnavailable(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class OcrLine(NamedTuple):
    text: str
    confidence: float
    x: float
    y: float          # top edge, 0 at the top of the picture
    w: float
    h: float


class OcrRecord(NamedTuple):
    slides: List[Tuple[str, float, str, str]]   # (frame, t, title, text)
    blank: List[str]
    missing: List[str]
    repeats: Dict[str, str]                      # frame -> the earlier frame it repeats
    chrome: List[str]
    look: List[str]


# ---- the helper: compile once, cached by the source's content ---------------------------

def cache_key(source_bytes: bytes) -> str:
    return hashlib.sha256(source_bytes).hexdigest()[:16]


def tools_dir() -> Path:
    return settings_mod.settings_path().parent / "tools"


def helper_path(source_bytes: bytes) -> Path:
    return tools_dir() / (FOLDER_PREFIX + cache_key(source_bytes)) / HELPER_NAME


def _ready(path: Path) -> bool:
    return path.is_file() and os.access(str(path), os.X_OK)


def _check_toolchain(runner) -> None:
    """xcode-select first: a bare xcrun on a Mac without developer tools pops an install dialog."""
    try:
        proc = runner([XCODE_SELECT, "-p"], timeout=30)
    except (OSError, tools.TimeoutExpired):
        raise OcrUnavailable("no_toolchain")
    folder = (proc.stdout or "").strip()
    if proc.returncode != 0 or not folder or not os.path.isdir(folder):
        raise OcrUnavailable("no_toolchain")
    try:
        proc = runner([XCRUN, "--find", "swiftc"], timeout=60)
    except (OSError, tools.TimeoutExpired):
        raise OcrUnavailable("no_toolchain")
    if proc.returncode != 0:
        raise OcrUnavailable("no_toolchain")


def _prune(keep: Path, *, now: Optional[float] = None) -> None:
    """Best effort: drop helpers built from an older source, once they are a week old and no
    other run holds their lock (a run still on the older Magpie may be compiling or reading)."""
    now = time.time() if now is None else now
    try:
        siblings = [p for p in keep.parent.iterdir()
                    if p.name.startswith(FOLDER_PREFIX) and p.name != keep.name and p.is_dir()]
    except OSError:
        return
    for p in siblings:
        try:
            stamp = p / HELPER_NAME if (p / HELPER_NAME).exists() else p
            if now - stamp.stat().st_mtime < PRUNE_AFTER_SECONDS:
                continue
            with open(str(p / ".lock"), "a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    continue
                shutil.rmtree(str(p), ignore_errors=True)
        except OSError:
            continue


def ensure_helper(*, runner=tools.default_runner) -> str:
    """The compiled helper's path, building it the first time. Raises OcrUnavailable."""
    if os.environ.get(SWITCH) == "off":
        raise OcrUnavailable("disabled")
    try:
        source = SOURCE.read_bytes()
    except OSError:
        raise OcrUnavailable("compile_failed")
    helper = helper_path(source)
    if _ready(helper):
        return str(helper)
    _check_toolchain(runner)
    folder = helper.parent
    partial = folder / (HELPER_NAME + ".partial")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(str(folder), 0o700)
        with open(str(folder / ".lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)   # two first ingests at once compile once
            if _ready(helper):
                return str(helper)
            try:
                try:
                    proc = runner([XCRUN, "swiftc", "-swift-version", "5", "-O", "-module-cache-path",
                                   str(folder / "module-cache"), str(SOURCE), "-o", str(partial)],
                                  timeout=COMPILE_TIMEOUT)
                except tools.TimeoutExpired:
                    raise OcrUnavailable("timeout")
                if proc.returncode != 0 or not partial.is_file():
                    raise OcrUnavailable("compile_failed")
                os.chmod(str(partial), 0o755)
                os.replace(str(partial), str(helper))
            finally:
                # still under the lock: another run never sees, or loses, a half-written file
                try:
                    if partial.exists():
                        partial.unlink()
                except OSError:
                    pass
    except OSError:
        raise OcrUnavailable("compile_failed")
    _prune(folder)
    return str(helper)


# ---- running the helper and bounding its answer ---------------------------------------

def ocr_timeout(frame_count: int) -> int:
    return min(OCR_TIMEOUT_MAX, OCR_TIMEOUT_BASE + OCR_TIMEOUT_PER_FRAME * frame_count)


def _unit(value) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    if not math.isfinite(v) or v < 0.0 or v > 1.0:
        return None
    return v


def _line(raw) -> Optional[OcrLine]:
    if not isinstance(raw, dict) or not isinstance(raw.get("text"), str):
        return None
    conf = _unit(raw.get("confidence"))
    box = raw.get("box")
    if conf is None or not isinstance(box, list) or len(box) != 4:
        return None
    nums = [_unit(b) for b in box]
    if any(n is None for n in nums):
        return None
    return OcrLine(raw["text"][:OCR_MAX_LINE_CHARS], conf, nums[0], nums[1], nums[2], nums[3])


def _text(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value if isinstance(value, str) else ""


def parse_output(stdout, names: Sequence[str]) -> Dict[str, Optional[List[OcrLine]]]:
    """The helper's newline-delimited answer, possibly cut short: only the frames it reported,
    only names asked for (first answer wins), None for a frame it could not read. The first line
    must be the schema header."""
    rows = [ln for ln in _text(stdout).splitlines() if ln.strip()]
    if not rows:
        return {}
    try:
        head = json.loads(rows[0])
    except ValueError:
        raise OcrUnavailable("bad_output")
    if not isinstance(head, dict) or type(head.get("schema")) is not int or head.get("schema") != 1:
        raise OcrUnavailable("bad_output")
    asked = set(names)
    got: Dict[str, Optional[List[OcrLine]]] = {}
    for row in rows[1:]:
        try:
            item = json.loads(row)
        except ValueError:
            continue   # a line cut off when the run was stopped
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not isinstance(name, str) or name not in asked or name in got:
            continue
        raw_lines = item.get("lines")
        if item.get("error") is not None or not isinstance(raw_lines, list):
            got[name] = None
            continue
        got[name] = [ln for ln in (_line(r) for r in raw_lines[:OCR_MAX_LINES]) if ln is not None]
    return got


class VisionReader:
    """Reads every listed picture in one helper run. Frames that run did not read (never reached,
    or answered with an error) get one more run of their own. When fewer than OCR_MIN_READ_SHARE
    of the frames were read after that, the whole read fails (Claude reads the slides); otherwise
    the rest count as missing."""

    def __init__(self, *, runner=tools.default_runner, ensure=ensure_helper):
        self._runner = runner
        self._ensure = ensure

    def _run(self, helper: str, frames_dir: str, names: List[str]) -> Tuple[Dict[str, Optional[List[OcrLine]]], str]:
        """(what was reported, why the run stopped short or "")."""
        payload = json.dumps({"dir": str(frames_dir), "frames": names, "languages": list(OCR_LANGUAGES)})
        try:
            proc = self._runner([helper], input=payload, timeout=ocr_timeout(len(names)))
        except tools.TimeoutExpired as e:
            return parse_output(e.stdout, names), "timeout"
        except OSError:
            return {}, "run_failed"
        got = parse_output(proc.stdout, names)
        if proc.returncode != 0:
            return got, "run_failed"
        if not _text(proc.stdout).strip():
            return got, "bad_output"
        return got, ""

    def read(self, frames_dir: str, names: Sequence[str]) -> Dict[str, Optional[List[OcrLine]]]:
        names = list(names)
        helper = self._ensure(runner=self._runner)
        got, reason = self._run(helper, frames_dir, names)
        retry = [n for n in names if got.get(n) is None]
        if retry and got:
            more, again = self._run(helper, frames_dir, retry)
            got.update({n: v for n, v in more.items() if v is not None or n not in got})
            reason = reason or again
        out = {n: got.get(n) for n in names}
        read = sum(1 for v in out.values() if v is not None)
        if out and (read == 0 or read < OCR_MIN_READ_SHARE * len(out)):
            raise OcrUnavailable(reason or "run_failed")
        return out


# ---- the record: pure, deterministic, whole video ------------------------------------

def clean(text: str) -> str:
    """Control characters out, whitespace collapsed (as understand._clean_line)."""
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", text)).strip()


def _alnum(text: str) -> int:
    return sum(1 for ch in text if ch.isalnum())


def norm(text: str) -> str:
    """The key chrome and repeats are compared by: casefolded, whitespace collapsed, a lone
    leading mark or letter before a symbol dropped (the "×"/"X" logo OCR reads in front of a
    handle), end punctuation stripped."""
    t = re.sub(r"\s+", " ", text.casefold()).strip()
    t = re.sub(r"^(?:[^\w\s]|[^\W\d_])\s+(?=[^\w\s])", "", t)
    return re.sub(r"^[\W_]+|[\W_]+$", "", t)


def _ratio(a: str, b: str) -> float:
    return 1.0 if a == b else SequenceMatcher(None, a, b).ratio()


def _fold(key: str, candidates: Sequence[str]) -> Optional[str]:
    """The candidate `key` is an OCR variant of, if any: similar length, the same digits
    ("q1 2023" never folds into "q2 2023") and a difflib ratio of at least CHROME_FUZZY_RATIO."""
    best, best_ratio = None, 0.0
    digits = re.sub(r"\D", "", key)
    for c in candidates:
        if abs(len(c) - len(key)) > 0.2 * max(len(c), len(key)) or re.sub(r"\D", "", c) != digits:
            continue
        m = SequenceMatcher(None, key, c)
        if m.real_quick_ratio() < CHROME_FUZZY_RATIO or m.quick_ratio() < CHROME_FUZZY_RATIO:
            continue
        r = m.ratio()
        if r >= CHROME_FUZZY_RATIO and r > best_ratio:
            best, best_ratio = c, r
    return best


def _same_slide(a: Tuple[str, List[str]], b: Tuple[str, List[str]]) -> bool:
    """Two pictures show the same slide when the titles and every line, in order, differ only by
    OCR slips (ratio >= REPEAT_RATIO each), the line counts match and every digit is the same: a
    build that adds a bullet, or a changed number, is a new entry."""
    if len(a[1]) != len(b[1]) or _ratio(a[0], b[0]) < REPEAT_RATIO:
        return False
    if re.sub(r"\D", "", a[0] + "".join(a[1])) != re.sub(r"\D", "", b[0] + "".join(b[1])):
        return False   # a changed number ("Q1" -> "Q2", a page count, a figure) is new content
    return all(_ratio(x, y) >= REPEAT_RATIO for x, y in zip(a[1], b[1]))


def _keep(line: OcrLine) -> Optional[OcrLine]:
    text = clean(line.text)
    if line.confidence < OCR_MIN_CONFIDENCE or line.h < OCR_MIN_HEIGHT or _alnum(text) < 2:
        return None
    return line._replace(text=text)


def _title(lines: Sequence[OcrLine]) -> Tuple[str, List[OcrLine]]:
    top = [ln for ln in lines if ln.y < OCR_TITLE_ZONE]
    if not top:
        return "", []
    biggest = max(ln.h for ln in top)
    picked = sorted((ln for ln in top if ln.h >= TITLE_SIZE_SHARE * biggest), key=lambda ln: (ln.y, ln.x))
    if len(picked) > TITLE_MAX_LINES:   # a slide set in one size: only its first line
        picked = picked[:1]
    return " ".join(ln.text for ln in picked)[:TITLE_MAX_CHARS], picked


def _columns(lines: Sequence[OcrLine]) -> List[OcrLine]:
    """Left column top to bottom, then the next: lines whose horizontal spans overlap share a column."""
    cols: List[List[OcrLine]] = []
    right = -1.0
    for ln in sorted(lines, key=lambda ln: (ln.x, ln.y)):
        if not cols or ln.x > right:
            cols.append([ln])
            right = ln.x + ln.w
        else:
            cols[-1].append(ln)
            right = max(right, ln.x + ln.w)
    return [ln for col in cols for ln in sorted(col, key=lambda ln: (ln.y, ln.x))]


def _diagram_like(lines: Sequence[OcrLine]) -> bool:
    if len(lines) < DIAGRAM_MIN_LINES:
        return False
    if statistics.median(len(ln.text) for ln in lines) > DIAGRAM_MAX_MEDIAN_CHARS:
        return False
    xs = [ln.x + ln.w / 2 for ln in lines]
    ys = [ln.y + ln.h / 2 for ln in lines]
    return max(xs) - min(xs) >= DIAGRAM_MIN_SPREAD_X and max(ys) - min(ys) >= DIAGRAM_MIN_SPREAD_Y


def build_record(frames: Sequence[Tuple[str, float]], read: Dict[str, Optional[List[OcrLine]]], *,
                 max_chars: int) -> OcrRecord:
    frames = list(frames)
    kept: Dict[str, List[OcrLine]] = {}
    missing: List[str] = []
    for name, _ in frames:
        lines = read.get(name)
        if lines is None:
            missing.append(name)
            continue
        kept[name] = [k for k in (_keep(ln) for ln in lines) if k is not None]

    # chrome: a line (or OCR variants of it) held by more than CHROME_SHARE of the read pictures
    held: Dict[str, int] = {}
    first_text: Dict[str, str] = {}
    order: List[str] = []
    keys_of: Dict[str, List[str]] = {}
    for name, _ in frames:
        if name not in kept:
            continue
        seen: List[str] = []
        for ln in sorted(kept[name], key=lambda ln: (ln.y, ln.x)):
            key = norm(ln.text)
            if not key or key in seen:
                continue
            seen.append(key)
            held[key] = held.get(key, 0) + 1
            if key not in first_text:
                first_text[key] = ln.text
                order.append(key)
        keys_of[name] = seen
    alias: Dict[str, str] = {}
    chrome_keys = set()
    if len(kept) >= CHROME_MIN_FRAMES:
        rank = {k: i for i, k in enumerate(order)}
        candidates = sorted((k for k in order if held[k] >= CHROME_CANDIDATE_SHARE * len(kept) and len(k) >= 4),
                            key=lambda k: (-held[k], rank[k]))
        canonical: List[str] = []
        for k in candidates:          # a less-held candidate may itself be a variant ("ipschroeder")
            c = _fold(k, canonical)
            if c is None:
                canonical.append(k)
            else:
                alias[k] = c
        chosen = set(candidates)
        for k in order:
            if k not in chosen:
                c = _fold(k, canonical)
                if c is not None:
                    alias[k] = c
        folded: Dict[str, int] = {}
        for name in keys_of:
            for c in {alias.get(k, k) for k in keys_of[name]}:
                folded[c] = folded.get(c, 0) + 1
        chrome_keys = {c for c, n in folded.items() if n > CHROME_SHARE * len(kept)}
    chrome = [first_text[k] for k in order if k in chrome_keys][:CHROME_LISTED_MAX]

    def is_chrome(text: str) -> bool:
        k = norm(text)
        return alias.get(k, k) in chrome_keys

    slides: List[Tuple[str, float, str, str]] = []
    blank: List[str] = []
    repeats: Dict[str, str] = {}
    body: Dict[str, List[OcrLine]] = {}
    last: Optional[Tuple[str, Tuple[str, List[str]]]] = None   # (frame, (norm title, norm lines)) of the last entry
    for name, t in frames:
        if name not in kept:
            last = None
            continue
        lines = [ln for ln in kept[name] if not is_chrome(ln.text)]
        body[name] = lines
        if sum(_alnum(ln.text) for ln in lines) < OCR_MIN_CHARS:
            blank.append(name)
            last = None
            continue
        title, title_lines = _title(lines)
        ordered = _columns([ln for ln in lines if ln not in title_lines])
        shape = (norm(title), [norm(ln.text) for ln in ordered])
        if last is not None and _same_slide(last[1], shape):
            repeats[name] = last[0]   # the first picture's words stand
            continue
        slides.append((name, t, title, " | ".join(ln.text for ln in ordered)[:max_chars]))
        last = (name, shape)

    # the pictures the final note call may still open: unread, diagram-like, little text, then
    # none (a run of pictures with no text counts once, by its first)
    blank_set = set(blank)
    tiers: Tuple[List[Tuple[str, float]], ...] = ([], [], [], [])
    previous_blank = False
    for name, t in frames:
        if name not in body:
            tiers[0].append((name, t))
            previous_blank = False
            continue
        if name in blank_set:
            if not previous_blank:
                tiers[3].append((name, t))
            previous_blank = True
            continue
        previous_blank = False
        if name in repeats:
            continue
        if _diagram_like(body[name]):
            tiers[1].append((name, t))
        elif sum(_alnum(ln.text) for ln in body[name]) < SPARSE_MAX_CHARS:
            tiers[2].append((name, t))
    picked: List[Tuple[str, float]] = []
    for tier in tiers:
        room = frames_mod.LOOK_FRAMES - len(picked)
        if room <= 0:
            break
        picked.extend(frames_mod.thin_evenly(tier, room))
    position = {name: i for i, (name, _) in enumerate(frames)}
    look = [name for name, _ in sorted(picked, key=lambda p: position[p[0]])]
    return OcrRecord(slides, blank, missing, repeats, chrome, look)
