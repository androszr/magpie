"""The one escaping rule for outside words written into Markdown."""
from __future__ import annotations

# Outside text (spoken words, captions, article text, Claude's paraphrase) is kept
# letter for letter. `[`, `]`, `<`, `>` get a backslash in front so a viewer shows a
# picture, link, autolink or raw HTML as plain text and fetches nothing.
# Every backtick or tilde in a run of 3+ is escaped too, so no code fence can open.
# Pinned by tests: escape(escape(x)) == escape(x) (a backslash before punctuation is
# already an escape), and the rendered text of escape(x) has no link, image or HTML node.
import re
import string

SPECIAL = "[]<>"
_PUNCT = frozenset(string.punctuation)
_TIME_PREFIX = re.compile(r"^\[(\d+:)?\d{1,2}:\d{2}\] ")


def escape(text) -> str:
    if text is None:
        return ""
    s = text if isinstance(text, str) else str(text)
    out = []
    i, n = 0, len(s)
    while i < n:
        if s[i] in "`~":  # a run of 3+ could open a code fence however the line starts
            j = i
            while j < n and s[j] == s[i]:
                j += 1
            out.append(("\\" + s[i]) * (j - i) if j - i >= 3 else s[i:j])
            i = j
            continue
        c = s[i]
        if c == "\\":
            if i + 1 < n and s[i + 1] in _PUNCT:
                out.append(s[i:i + 2])
                i += 2
                continue
            if i + 1 == n:
                out.append("\\\\")
                i += 1
                continue
            out.append(c)
        elif c in SPECIAL:
            out.append("\\" + c)
        else:
            out.append(c)
        i += 1
    return "".join(out)


def escape_transcript(text) -> str:
    """Escape each line after its `[mm:ss] ` time stamp; the stamp stays as it is."""
    if text is None:
        return ""
    lines = []
    for line in str(text).split("\n"):
        m = _TIME_PREFIX.match(line)
        if m:
            lines.append(line[:m.end()] + escape(line[m.end():]))
        else:
            lines.append(escape(line))
    return "\n".join(lines)
