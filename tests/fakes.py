import subprocess

from magpie.claude import ClaudeError, ClaudeResult


class FakeRunner:
    """Records every call; returns scripted CompletedProcess or raises."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, argv, *, input=None, timeout=None, env=None):
        self.calls.append({"argv": list(argv), "input": input,
                           "timeout": timeout, "env": env})
        r = self.responses.pop(0) if self.responses else subprocess.CompletedProcess(argv, 0, "", "")
        if isinstance(r, BaseException):
            raise r
        return r


def completed(stdout="", returncode=0, stderr=""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class FakeClaude:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def run(self, prompt, *, add_dirs=(), timeout=900):
        self.calls.append({"prompt": prompt, "add_dirs": list(add_dirs)})
        r = self.responses.pop(0)
        if isinstance(r, ClaudeError):
            raise r
        return r if isinstance(r, ClaudeResult) else ClaudeResult(text=r, raw={})
