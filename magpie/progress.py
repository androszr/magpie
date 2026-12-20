"""Stages, error reasons and the JSON Lines / human emitter."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

STAGES = (
    "queued",
    "updating_tools",
    "fetching",
    "extracting",
    "downloading",
    "transcribing",
    "cutting_frames",
    "understanding",
    "filing",
    "done",
)

ERRORS = (
    "not_implemented",
    "unsupported_input",
    "not_found",
    "bad_url",
    "blocked_address",
    "http_error",
    "too_large",
    "unsupported_content",
    "unsupported_video_format",
    "no_text",
    "tool_missing",
    "fetch_failed",
    "extract_failed",
    "download_refused",
    "download_rate_limited",
    "not_a_youtube_video",
    "nothing_to_read",
    "transcribe_failed",
    "transcribe_model_not_local",
    "frames_failed",
    "claude_failed",
    "claude_limit",
    "invalid_claude_output",
    "kb_write_failed",
    "baseline_exists",
    "baseline_invalid",
    "baseline_needs_video",
    "internal",
    "cancelled",
    "unknown_base",
)


@dataclass
class Result:
    status: str
    note_path: Optional[str] = None
    title: Optional[str] = None
    kind: Optional[str] = None
    warnings: List[str] = field(default_factory=list)
    error: Optional[str] = None
    source_note_path: Optional[str] = None  # --role baseline only: the film's ordinary note

    def to_dict(self) -> Dict[str, Any]:
        d = {
            "event": "result",
            "status": self.status,
            "note_path": self.note_path,
            "title": self.title,
            "kind": self.kind,
            "warnings": list(self.warnings),
            "error": self.error,
        }
        if self.source_note_path is not None:
            d["source_note_path"] = self.source_note_path
        return d


class Emitter:
    def __init__(self, json_mode, out, err):
        self.json_mode = json_mode
        self.out = out
        self.err = err

    def progress(self, stage: str, message: str = "") -> None:
        if stage not in STAGES:
            raise ValueError("unknown stage: %r" % (stage,))
        if self.json_mode:
            line = json.dumps(
                {"event": "progress", "stage": stage, "message": message},
                ensure_ascii=False,
            )
            self.out.write(line + "\n")
            self.out.flush()
        else:
            self.err.write("[%s] %s\n" % (stage, message))
            self.err.flush()

    def title(self, text: str) -> None:
        """The item's title, as soon as it is known and before the result line."""
        text = " ".join(str(text or "").split())
        if not text:
            return
        if self.json_mode:
            self.out.write(json.dumps({"event": "title", "title": text}, ensure_ascii=False) + "\n")
            self.out.flush()
        else:
            self.err.write("[title] %s\n" % (text,))
            self.err.flush()

    def result(self, r: Result) -> None:
        if r.status not in ("ok", "failed"):
            raise ValueError("bad status: %r" % (r.status,))
        if r.status == "ok" and r.error is not None:
            raise ValueError("an ok result carries no error")
        if r.status == "failed" and r.error not in ERRORS:
            raise ValueError("bad error reason: %r" % (r.error,))
        if self.json_mode:
            self.out.write(json.dumps(r.to_dict(), ensure_ascii=False) + "\n")
            self.out.flush()
            return
        if r.status == "ok":
            self.out.write("%s\n" % (r.note_path,))
            self.out.flush()
        else:
            self.err.write("error: %s\n" % (r.error,))
            for w in r.warnings:
                self.err.write("warning: %s\n" % (w,))
            self.err.flush()
