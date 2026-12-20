"""The one rule for which parts of a link may be persisted.

Secret-looking query parameters, userinfo (``user:pass@``), credential fragment
parameters and advertising tracking tags are removed; everything else stays,
byte for byte and in order. Pure string work, no network.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, List
from urllib.parse import unquote_plus, urlsplit, urlunsplit

SECRET_NAMES = frozenset((
    "token", "access_token", "id_token", "refresh_token", "auth", "auth_token", "authtoken",
    "authorization", "bearer", "jwt", "key", "api_key", "apikey", "api-key", "client_secret",
    "secret", "password", "passwd", "pwd", "sig", "signature", "session", "sessionid",
    "session_id", "sid", "code", "key-pair-id"))
SECRET_PREFIXES = ("x-amz-", "x-goog-")
SECRET_SUFFIXES = ("token", "_secret", "-secret", "password", "signature", "apikey", "api_key")
TRACKING_PREFIXES = ("utm_",)
TRACKING_NAMES = frozenset((
    "fbclid", "gclid", "gclsrc", "dclid", "gbraid", "wbraid", "msclkid", "yclid", "twclid",
    "ttclid", "igshid", "mc_cid", "mc_eid", "_hsenc", "_hsmi", "mkt_tok", "li_fat_id", "s_cid",
    "oly_anon_id", "oly_enc_id", "vero_id", "rb_clickid", "_ga", "_gl"))


@dataclass(frozen=True)
class Scrubbed:
    url: str
    secrets_removed: int = 0
    tracking_removed: int = 0


def _name(segment: str) -> str:
    return unquote_plus(segment.split("=", 1)[0]).strip().lower()


def _is_secret(name: str) -> bool:
    return (name in SECRET_NAMES or name.startswith(SECRET_PREFIXES)
            or name.endswith(SECRET_SUFFIXES))


def _is_tracking(name: str) -> bool:
    return name in TRACKING_NAMES or name.startswith(TRACKING_PREFIXES)


def scrub_url(url: Any) -> Scrubbed:
    """The link with secrets and tracking removed; the input itself when nothing was."""
    if not isinstance(url, str):
        return Scrubbed(url)
    try:
        parts = urlsplit(url)
    except ValueError:
        return Scrubbed(url)
    if parts.scheme.lower() not in ("http", "https"):
        return Scrubbed(url)
    secrets = tracking = 0
    netloc = parts.netloc
    if "@" in netloc:
        netloc = netloc.rpartition("@")[2]
        secrets += 1
    kept: List[str] = []
    for seg in parts.query.split("&"):
        if not seg:
            continue
        name = _name(seg)
        if _is_secret(name):
            secrets += 1
        elif _is_tracking(name):
            tracking += 1
        else:
            kept.append(seg)
    fragment = parts.fragment
    if "=" in fragment:
        frag_kept: List[str] = []
        for seg in fragment.split("&"):
            if seg and _is_secret(_name(seg)):
                secrets += 1
            elif seg:
                frag_kept.append(seg)
        fragment = "&".join(frag_kept)
    if not secrets and not tracking:
        return Scrubbed(url)
    return Scrubbed(urlunsplit((parts.scheme, netloc, parts.path, "&".join(kept), fragment)),
                    secrets, tracking)
