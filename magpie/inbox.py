"""The inbox: links handed to Magpie from outside (`magpie enqueue`).

One small JSON file per link in `<settings folder>/inbox` (`MAGPIE_INBOX`
overrides). The menu-bar app reads the folder, puts each link in its own queue
the way a pasted link goes, and deletes the file. A link written while the app
is closed waits here until it opens. Contract: docs/pipeline-contract.md,
"Inbox (links from outside)".
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from magpie import settings as settings_mod

SCHEMA = 1
MAX_LINK_CHARS = 2048
DEFAULT_SOURCE = "dark-army"
SOURCE_RE = re.compile(r"^[a-z0-9-]{1,32}$")
TMP_PREFIX = ".tmp-"


class InboxError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def inbox_dir() -> Path:
    env = os.environ.get("MAGPIE_INBOX")
    if env:
        return Path(env).expanduser()
    return settings_mod.settings_path().parent / "inbox"


def valid_source(source: str) -> bool:
    return isinstance(source, str) and bool(SOURCE_RE.match(source))


def check_link(link: str) -> str:
    """The link as it will be queued (outer whitespace trimmed), or InboxError("bad_url").

    The same structural rule as the page fetch (`fetch.check_url` without the
    address lookup: http(s), a host, a valid port, no user-info), plus: at most
    2,048 characters and no whitespace or control character inside it.
    """
    from magpie import fetch
    if not isinstance(link, str):
        raise InboxError("bad_url")
    link = link.strip()
    if not link or len(link) > MAX_LINK_CHARS:
        raise InboxError("bad_url")
    for ch in link:
        if ch.isspace() or unicodedata.category(ch).startswith("C"):
            raise InboxError("bad_url")
    try:
        fetch.check_url(link, allow_private=True)
    except fetch.FetchError:
        raise InboxError("bad_url")
    return link


def write_link(link: str, source: str = DEFAULT_SOURCE, now: Optional[datetime] = None,
               folder: Optional[Path] = None, kb: Optional[str] = None) -> str:
    """Validate and write one link; returns the file's stem. Raises InboxError."""
    link = check_link(link)
    if not valid_source(source):
        raise InboxError("bad_source")
    when = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    folder = Path(folder) if folder is not None else inbox_dir()
    stem = "%s-%s" % (when.strftime("%Y%m%dT%H%M%S%fZ"), os.urandom(4).hex())
    record = {
        "schema": SCHEMA,
        "input": link,
        "source": source,
        "created_at": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if kb:
        record["kb"] = kb  # a listed base's id; absent means the app's current base
    body = json.dumps(record, ensure_ascii=False) + "\n"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(str(folder), 0o700)
        final = folder / (stem + ".json")
        tmp = folder / (TMP_PREFIX + stem + ".json")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            try:
                os.write(fd, body.encode("utf-8"))
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(str(tmp), str(final))
        except BaseException:
            try:
                os.unlink(str(tmp))
            except OSError:
                pass
            raise
    except OSError:
        raise InboxError("write_failed")
    return stem
