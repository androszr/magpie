import json
import os
import re
import subprocess

from magpie.claude import ClaudeError, ClaudeResult


class FakeRunner:
    """Records every call; returns scripted CompletedProcess or raises."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, argv, *, input=None, timeout=None, env=None, cwd=None):
        self.calls.append({"argv": list(argv), "input": input,
                           "timeout": timeout, "env": env, "cwd": cwd})
        r = self.responses.pop(0) if self.responses else subprocess.CompletedProcess(argv, 0, "", "")
        if isinstance(r, BaseException):
            raise r
        return r


def completed(stdout="", returncode=0, stderr=""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


SLIDES_MARKER = "<<<SLIDE_TRANSCRIPT_START>>>"


def slide_reply(prompt):
    """A valid slide-reading answer: one entry for every frame the prompt lists."""
    names = list(dict.fromkeys(re.findall(r"f_\d{4,}\.jpg", prompt.split(SLIDES_MARKER)[0])))
    return json.dumps({"slides": [{"frame": n, "title": "Slide " + n[2:-4],
                                   "text": "Words on %s" % n} for n in names]})


class FakeClaude:
    """Answers `responses` in order. A slide-reading prompt (it holds SLIDES_MARKER) is answered
    from `slide_responses` when any were queued, else automatically with one entry per frame."""

    def __init__(self, *responses, slide_responses=None):
        self.responses = list(responses)
        self.slide_responses = list(slide_responses) if slide_responses is not None else None
        self.calls = []

    def run(self, prompt, *, add_dirs=(), timeout=900, cwd=None, no_tools=False):
        slides = SLIDES_MARKER in prompt
        self.calls.append({"prompt": prompt, "add_dirs": list(add_dirs), "cwd": cwd,
                           "no_tools": no_tools, "cwd_entries": os.listdir(cwd) if cwd else None,
                           "kind": "slides" if slides else "final"})
        if slides:
            r = self.slide_responses.pop(0) if self.slide_responses else slide_reply(prompt)
        else:
            r = self.responses.pop(0)
        if isinstance(r, ClaudeError):
            raise r
        return r if isinstance(r, ClaudeResult) else ClaudeResult(text=r, raw={})


class FakeOcr:
    """Stands in for slide_ocr.VisionReader: `results` (name -> lines or None), or by default one
    large title line and two text lines per picture; `error` makes every read raise OcrUnavailable."""

    def __init__(self, results=None, error=None):
        self.results = results
        self.error = error
        self.calls = []

    def read(self, frames_dir, names):
        from magpie import slide_ocr
        self.calls.append({"frames_dir": frames_dir, "names": list(names)})
        if self.error:
            raise slide_ocr.OcrUnavailable(self.error)
        if self.results is not None:
            return dict(self.results)
        L = slide_ocr.OcrLine
        return {n: [L("Title of %s" % n, 1.0, 0.1, 0.05, 0.6, 0.08),
                    L("First point on %s" % n, 1.0, 0.1, 0.4, 0.5, 0.04),
                    L("Second point on %s" % n, 1.0, 0.1, 0.5, 0.5, 0.04)] for n in names}
