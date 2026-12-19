"""Article text and metadata: the local extractor CLI, else a stdlib fallback."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from magpie import toolpath
from magpie.tools import TimeoutExpired, default_runner

# trafilatura reads HTML on stdin and prints one JSON object (title, author, date, sitename, text).
EXTRACTOR_NAME = "trafilatura"
EXTRACTOR_ARGS = ["--json", "--with-metadata"]
EXTRACTOR_TIMEOUT = 60
MIN_TEXT_CHARS = 200

_DROP = {"script", "style", "noscript", "template", "svg", "nav", "header", "footer",
         "aside", "form", "iframe"}
_BLOCK = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr",
          "section", "article", "main", "blockquote", "pre", "table", "figure", "figcaption"}
_UNSET = object()


class ExtractError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class Extracted:
    text: str
    title: Optional[str]
    author: Optional[str]
    published: Optional[str]
    site: Optional[str]
    extractor: str
    warnings: List[str] = field(default_factory=list)


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta: Dict[str, str] = {}
        self.title = ""
        self.h1 = ""
        self.time_attr: Optional[str] = None
        self.jsonld: List[str] = []
        self._skip = 0
        self._in_title = False
        self._in_h1 = False
        self._ld = False
        self._art = 0
        self._main = 0
        self.all: List[str] = []
        self.article: List[str] = []
        self.main: List[str] = []

    def _emit(self, s: str) -> None:
        self.all.append(s)
        if self._art:
            self.article.append(s)
        if self._main:
            self.main.append(s)

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "meta":
            key = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if key and "content" in a and key not in self.meta:
                self.meta[key] = a["content"].strip()
            return
        if tag == "title":
            self._in_title = True
        if tag == "h1" and not self.h1:
            self._in_h1 = True
        if tag == "time" and self.time_attr is None and a.get("datetime"):
            self.time_attr = a["datetime"]
        if tag == "script" and "ld+json" in a.get("type", "").lower():
            self._ld = True
            self.jsonld.append("")
        if tag in _DROP:
            self._skip += 1
            return
        if tag == "article":
            self._art += 1
        if tag == "main":
            self._main += 1
        if tag in _BLOCK and not self._skip:
            self._emit("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag == "h1":
            self._in_h1 = False
        if tag == "script":
            self._ld = False
        if tag in _DROP:
            if self._skip:
                self._skip -= 1
            return
        if self._skip:
            return
        if tag in _BLOCK:
            self._emit("\n")
        if tag == "article" and self._art:
            self._art -= 1
        if tag == "main" and self._main:
            self._main -= 1

    def handle_data(self, data):
        if self._ld and self.jsonld:
            self.jsonld[-1] += data
        if self._in_title:
            self.title += data
        if self._in_h1:
            self.h1 += data
        if not self._skip:
            self._emit(data)


def _clean_text(chunks: List[str]) -> str:
    text = "".join(chunks)
    lines = [re.sub(r"[ \t\r\f\v\u00a0]+", " ", ln).strip() for ln in text.split("\n")]
    paras: List[str] = []
    cur: List[str] = []
    for ln in lines:
        if ln:
            cur.append(ln)
        elif cur:
            paras.append(" ".join(cur))
            cur = []
    if cur:
        paras.append(" ".join(cur))
    return "\n\n".join(paras)


def _fallback_text(page: _Page) -> str:
    for chunks in (page.article, page.main, page.all):
        text = _clean_text(chunks)
        if len(text) >= MIN_TEXT_CHARS or chunks is page.all:
            return text
    return ""


def normalize_date(value: Any) -> Optional[str]:
    if not isinstance(value, str) or not value.strip():
        return None
    v = value.strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", v)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return None
    try:
        return parsedate_to_datetime(v).date().isoformat()
    except (TypeError, ValueError, IndexError):
        return None


def _jsonld_values(page: _Page, key: str) -> List[Any]:
    out: List[Any] = []

    def walk(node):
        if isinstance(node, dict):
            if key in node:
                out.append(node[key])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for raw in page.jsonld:
        try:
            walk(json.loads(raw))
        except ValueError:
            continue
    return out


def _jsonld_author(page: _Page) -> Optional[str]:
    for v in _jsonld_values(page, "author"):
        if isinstance(v, list) and v:
            v = v[0]
        if isinstance(v, dict) and isinstance(v.get("name"), str) and v["name"].strip():
            return v["name"].strip()
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _page_title(page: _Page) -> Optional[str]:
    site = page.meta.get("og:site_name")
    t = page.meta.get("og:title") or _squash(page.title)
    if t and site and not page.meta.get("og:title"):
        for sep in (" | ", " - ", " – ", " — "):
            if t.endswith(sep + site):
                t = t[: -len(sep + site)].strip()
    return t or _squash(page.h1) or None


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def detect_metadata(page: _Page, url: str) -> Dict[str, Optional[str]]:
    published = None
    for cand in (page.meta.get("article:published_time"), page.meta.get("date"),
                 *[v for v in _jsonld_values(page, "datePublished") if isinstance(v, str)],
                 page.time_attr):
        published = normalize_date(cand)
        if published:
            break
    host = urlparse(url).hostname
    return {
        "title": _page_title(page),
        "author": (page.meta.get("author") or page.meta.get("article:author")
                   or _jsonld_author(page) or None),
        "published": published,
        "site": page.meta.get("og:site_name") or host,
    }


def _parse(html: str) -> _Page:
    page = _Page()
    try:
        page.feed(html)
        page.close()
    except Exception:  # a broken page still yields whatever was read before it
        pass
    return page


def _run_extractor(html: str, tool_path: str, run) -> Optional[Dict[str, Any]]:
    try:
        proc = run([tool_path] + EXTRACTOR_ARGS, input=html, timeout=EXTRACTOR_TIMEOUT)
    except (TimeoutExpired, OSError):
        return None
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout)
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _text_of(data: Optional[Dict[str, Any]], key: str) -> Optional[str]:
    v = data.get(key) if data else None
    return v.strip() if isinstance(v, str) and v.strip() else None


def extract(html: str, url: str, *, tool_path=_UNSET, run=default_runner) -> Extracted:
    page = _parse(html)
    meta = detect_metadata(page, url)
    if tool_path is _UNSET:
        tool_path = toolpath.find_tool(EXTRACTOR_NAME)
    warnings: List[str] = []
    data = None
    if not tool_path:
        warnings.append("extractor_missing")
    else:
        data = _run_extractor(html, tool_path, run)
    text = _text_of(data, "text") or ""
    used = EXTRACTOR_NAME
    if len(text) < MIN_TEXT_CHARS:
        if tool_path:
            warnings.append("extractor_failed")
        text = _fallback_text(page)
        used = "fallback"
        data = None
    if len(text) < MIN_TEXT_CHARS:
        raise ExtractError("no_text")
    return Extracted(
        text=text,
        title=_text_of(data, "title") or meta["title"],
        author=_text_of(data, "author") or meta["author"],
        published=normalize_date(_text_of(data, "date")) or meta["published"],
        site=_text_of(data, "sitename") or meta["site"],
        extractor=used,
        warnings=warnings,
    )
