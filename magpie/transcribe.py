"""Voice to a timed transcript: ffmpeg pulls the sound, MacWhisper's `mw` writes it down.

Only a local engine is ever used. `mw` falls back to whatever model the app has
selected when `--model` is missing, and that may be a cloud engine, so every
call here names the model, and the name is checked before any sound is touched.
"""
from __future__ import annotations

import os
import re
from typing import Callable, List, NamedTuple, Optional

from magpie import media_input, tools

LOCAL_ENGINES = frozenset(["whisperkit", "parakeet", "parakeet-pro", "whispercpp"])
CLOUD_ENGINES = frozenset(["deepgram", "assemblyai", "elevenlabs", "groq", "cohere",
                           "cartesia", "corti", "aiproxy", "openai"])
AUDIO_TIMEOUT = 1800
MW_TIMEOUT = 7200


class TranscribeError(Exception):
    def __init__(self, reason: str, detail: str = ""):
        super().__init__(reason if not detail else "%s: %s" % (reason, detail))
        self.reason = reason
        self.detail = detail


class Segment(NamedTuple):
    start: float
    end: float
    text: str


def check_local_model(model_id: str) -> str:
    """Return the model id when it names a local engine, else refuse."""
    model = (model_id or "").strip()
    engine, sep, rest = model.partition(":")
    engine = engine.strip().lower()
    if not sep or not rest.strip() or engine not in LOCAL_ENGINES:
        if engine in CLOUD_ENGINES and sep:
            detail = "%s is an online engine" % engine
        elif not sep:
            detail = "the model has no engine: prefix"
        else:
            detail = "%s is not a known local engine" % (engine or "?")
        raise TranscribeError("transcribe_model_not_local", detail)
    return model


def audio_args(ffmpeg: str, video: str, wav: str, guard: Optional[List[str]] = None) -> List[str]:
    """guard: the input whitelist; videos by default, `media_input.audio_guard_args()` for a
    downloaded audio file."""
    guard = list(guard) if guard is not None else media_input.input_guard_args()
    return [ffmpeg, "-nostdin", "-y", "-v", "error", *guard, "-i", str(video),
            "-vn", "-ac", "1", "-ar", "16000", str(wav)]


def extract_audio(video: str, wav: str, *, ffmpeg: str, runner: Callable = tools.quiet_runner,
                  guard: Optional[List[str]] = None) -> None:
    try:
        proc = runner(audio_args(ffmpeg, video, wav, guard), timeout=AUDIO_TIMEOUT)
    except (OSError, tools.TimeoutExpired):
        raise TranscribeError("transcribe_failed", "audio extraction did not run")
    if proc.returncode != 0 or not os.path.isfile(wav):
        raise TranscribeError("transcribe_failed", "audio extraction failed")


def mw_args(mw: str, wav: str, model: str, out: str) -> List[str]:
    return [mw, "transcribe", str(wav), "--model", model, "--format", "srt",
            "--language", "auto", "-o", str(out)]


def run_mw(wav: str, model: str, out: str, *, mw: str, runner: Callable = tools.quiet_runner) -> List[Segment]:
    check_local_model(model)
    try:
        proc = runner(mw_args(mw, wav, model, out), timeout=MW_TIMEOUT)
    except (OSError, tools.TimeoutExpired):
        raise TranscribeError("transcribe_failed", "mw did not run")
    if proc.returncode != 0 or not os.path.isfile(out):
        raise TranscribeError("transcribe_failed", "mw failed")
    with open(out, encoding="utf-8", errors="replace") as fh:
        return parse_srt(fh.read())


_TS = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{1,3})\s*-->\s*(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{1,3})")


def _secs(h, m, s, ms) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000.0


def parse_srt(text: str) -> List[Segment]:
    segs: List[Segment] = []
    cur: Optional[list] = None  # [start, end, [lines]]

    def close():
        if cur is not None:
            joined = " ".join(l for l in cur[2] if l)
            joined = re.sub(r"<[^>]+>", "", joined)
            joined = re.sub(r"\s+", " ", joined).strip()
            if joined:
                segs.append(Segment(cur[0], cur[1], joined))

    for line in (text or "").replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").split("\n"):
        line = line.strip()
        m = _TS.search(line)
        if m:
            if cur is not None and cur[2] and cur[2][-1].isdigit():
                cur[2].pop()  # the next cue's index line, when no blank line separated them
            close()
            g = m.groups()
            cur = [_secs(g[0], g[1], g[2], g[3]), _secs(g[4], g[5], g[6], g[7]), []]
        elif not line:
            close()
            cur = None
        elif cur is not None:
            cur[2].append(line)
    close()
    return segs


def fmt_time(seconds: float, hours: bool = False) -> str:
    total = int(max(0, seconds))
    h, rest = divmod(total, 3600)
    m, s = divmod(rest, 60)
    if h or hours:
        return "%d:%02d:%02d" % (h, m, s)
    return "%02d:%02d" % (m, s)


def render_line(seg: Segment) -> str:
    return "[%s] %s" % (fmt_time(seg.start), seg.text)


def render_transcript(segments: List[Segment]) -> str:
    return "\n".join(render_line(s) for s in segments)


def chunk_segments(segments: List[Segment], max_chars: int) -> List[List[Segment]]:
    """Split on segment boundaries; a single segment longer than max_chars stands alone."""
    chunks: List[List[Segment]] = []
    cur: List[Segment] = []
    size = 0
    for seg in segments:
        n = len(render_line(seg)) + 1
        if cur and size + n > max_chars:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(seg)
        size += n
    if cur:
        chunks.append(cur)
    return chunks
