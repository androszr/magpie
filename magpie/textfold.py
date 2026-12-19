"""One folding rule for text and queries: the index and the search must agree on it.

Accents are dropped (NFKD, combining marks removed), the Polish l-with-stroke
becomes a plain l (Unicode does not decompose it), and case is folded. Nothing
here touches a file, a tool or the network.
"""
from __future__ import annotations

import re
import unicodedata
from typing import List

_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def fold(text) -> str:
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.replace("\u0142", "l").replace("\u0141", "L").casefold()


def terms(text) -> List[str]:
    """Folded alphanumeric words, in order. Digits are kept, punctuation splits."""
    return _WORD.findall(fold(text))
