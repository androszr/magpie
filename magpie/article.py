"""Article ingest: fetch, extract, understand, file. Every step is a seam."""
from __future__ import annotations

import time
from datetime import date
from typing import Callable, List, Optional
from urllib.parse import urldefrag

from magpie import extract as extract_mod
from magpie import fetch as fetch_mod
from magpie import kb, toolpath, understand as understand_mod
from magpie.analytics import track
from magpie.claude import SubprocessClaude
from magpie.progress import Emitter, Result

KIND = "article"


def _bucket(chars: int) -> str:
    if chars < 5_000:
        return "lt5k"
    if chars < 20_000:
        return "5k_20k"
    if chars < 100_000:
        return "20k_100k"
    if chars <= 300_000:
        return "100k_300k"
    return "gt300k"


def ingest_article(source: str, kb_dir, role: str, emitter: Emitter, settings, *,
                   fetcher: Optional[Callable] = None, extractor: Optional[Callable] = None,
                   claude=None, today: Optional[date] = None) -> Result:
    started = time.time()
    warnings: List[str] = []
    stage = "fetching"

    def fail(reason: str) -> Result:
        track("article_ingest_failed", {
            "reason": reason, "stage": stage,
            "duration_ms": int((time.time() - started) * 1000)})
        return Result("failed", kind=KIND, error=reason, warnings=warnings)

    if role == "baseline":
        return Result("failed", kind=KIND, error="not_implemented")
    fetcher = fetcher or fetch_mod.fetch_page
    extractor = extractor or extract_mod.extract
    if claude is None:
        claude = SubprocessClaude(executable=toolpath.find_tool("claude") or "claude")

    emitter.progress("fetching", "downloading the page")
    try:
        page = fetcher(source)
    except fetch_mod.FetchError as e:
        return fail(e.reason)

    stage = "extracting"
    emitter.progress("extracting", "pulling out the article text")
    try:
        got = extractor(page.html, page.url_final)
    except extract_mod.ExtractError as e:
        return fail(e.reason)
    warnings.extend(got.warnings)

    stage = "understanding"
    text, truncated, total = understand_mod.fit_text(got.text)
    if truncated:
        warnings.append("text_truncated")
        emitter.progress("understanding", "article is long: reading the first %d of %d characters"
                         % (len(text), total))
    else:
        emitter.progress("understanding", "reading the whole article (%d characters)" % total)
    meta = {"title": got.title, "author": got.author, "published": got.published,
            "site": got.site}
    try:
        u = understand_mod.understand(text, meta, kind=KIND, claude=claude)
    except understand_mod.UnderstandError as e:
        return fail(e.reason)
    warnings.extend(u.warnings)

    stage = "filing"
    emitter.progress("filing", "writing the note")
    final = urldefrag(page.url_final)[0]
    details = ["Link: %s" % final]
    requested = urldefrag(fetch_mod.wire_url(source))[0]
    if requested != final:
        details.append("Requested link: %s" % requested)
    if got.site:
        details.append("Site: %s" % got.site)
    if got.author:
        details.append("Author: %s" % got.author)
    if got.published:
        details.append("Published: %s" % got.published)
    details.append("Extractor: %s" % got.extractor)
    if truncated:
        details.append("Read the first %d of %d characters (article longer than the reading limit)"
                       % (len(text), total))
    else:
        details.append("Read all %d characters" % total)
    try:
        note = kb.Note(title=u.title, source=final, kind=KIND,
                       ingested=today or date.today(), topics=u.topics, summary=u.summary,
                       why_it_matters=u.why_it_matters, key_points=u.key_points,
                       sections=u.sections, takeaways=u.takeaways, caveats=u.caveats,
                       source_details=details)
        path = kb.write_note(kb_dir, note)
    except (OSError, ValueError):
        return fail("kb_write_failed")

    emitter.progress("done", str(path))
    track("article_ingested", {
        "duration_ms": int((time.time() - started) * 1000),
        "text_chars_bucket": _bucket(total), "extractor": got.extractor,
        "truncated": truncated, "topics_count": len(u.topics),
        "key_points_count": len(u.key_points), "sections_count": len(u.sections),
        "claude_retried": "claude_retried" in u.warnings})
    return Result("ok", note_path=str(path), title=u.title, kind=KIND, warnings=warnings)
