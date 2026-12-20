"""Find the audio a web page carries as its own (a podcast episode on an article page).

Pure: reads the page's HTML and returns one http(s) link or None. Looked for, in order:
the Open Graph audio tags, then the first `<audio>` element's `src` or its first
`<source src>`. Nothing is fetched here; `fetch.fetch_media` downloads the file under
the page fetch's address guard.
"""
from __future__ import annotations

import html
import re
from typing import Optional
from urllib.parse import urljoin, urlparse

_OG = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
_ATTR = re.compile(r"""([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*("[^"]*"|'[^']*'|[^\s"'>]+)""")
_AUDIO = re.compile(r"<audio\b([^>]*)>(.*?)</audio\s*>", re.IGNORECASE | re.DOTALL)
_AUDIO_OPEN = re.compile(r"<audio\b([^>]*)>", re.IGNORECASE)
_SOURCE = re.compile(r"<source\b([^>]*)>", re.IGNORECASE)
OG_AUDIO_KEYS = ("og:audio:secure_url", "og:audio:url", "og:audio")
MAX_LINK_CHARS = 4096


def _attrs(tag_inside: str) -> dict:
    out = {}
    for name, value in _ATTR.findall(tag_inside or ""):
        if value[:1] in ("'", '"'):
            value = value[1:-1]
        out.setdefault(name.lower(), html.unescape(value).strip())
    return out


def _clean(link: str, base: str) -> Optional[str]:
    if not link or len(link) > MAX_LINK_CHARS or any(ch.isspace() for ch in link):
        return None
    full = urljoin(base or "", link)
    parsed = urlparse(full)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    return full


def find_audio(page_html: str, base_url: str) -> Optional[str]:
    text = page_html or ""
    og = {}
    for tag in _OG.findall(text):
        a = _attrs(tag[5:-1])
        key = (a.get("property") or a.get("name") or "").lower()
        if key in OG_AUDIO_KEYS and key not in og:
            og[key] = a.get("content", "")
    for key in OG_AUDIO_KEYS:
        got = _clean(og.get(key, ""), base_url)
        if got:
            return got
    block = _AUDIO.search(text)
    if block:
        got = _clean(_attrs(block.group(1)).get("src", ""), base_url)
        if got:
            return got
        for src in _SOURCE.findall(block.group(2)):
            got = _clean(_attrs(src).get("src", ""), base_url)
            if got:
                return got
        return None
    bare = _AUDIO_OPEN.search(text)  # an <audio src=...> never closed
    if bare:
        return _clean(_attrs(bare.group(1)).get("src", ""), base_url)
    return None
