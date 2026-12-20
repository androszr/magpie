"""Safe page fetch: the only module allowed to touch the network.

http/https only, every hop's address checked, size and time capped, verified TLS
always. If the system Python cannot build a certificate chain, the same request
is retried once through /usr/bin/curl (macOS trust store), never unverified.
"""
from __future__ import annotations

import http.client
import ipaddress
import os
import re
import socket
import time
import ssl
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple
from urllib.parse import quote, urljoin, urlparse, urlsplit, urlunsplit

from magpie.tools import TimeoutExpired, default_runner

USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
              "(KHTML, like Gecko) Version/17.0 Safari/605.1.15 Magpie/0.1")
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
    "Accept-Encoding": "identity",
}
CURL = "/usr/bin/curl"
TOTAL_SECONDS = 60  # whole-body deadline; the socket timeout is per read
CHUNK = 65536
HTML_TYPES = ("text/html", "application/xhtml+xml")


class FetchError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class Page:
    url_final: str
    status: int
    content_type: str
    charset: Optional[str]
    html: str


@dataclass
class Raw:
    status: int
    content_type: str
    location: Optional[str]
    length: Optional[int]
    body: bytes


def _resolve(host: str) -> List[str]:
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        raise FetchError("fetch_failed")
    return [i[4][0] for i in infos]


def _is_public(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None) is not None:
        ip = ip.ipv4_mapped
    return bool(ip.is_global) and not (
        ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_multicast
        or ip.is_reserved or ip.is_unspecified)


def check_url(url: str, allow_private: bool = False,
              resolver: Callable[[str], List[str]] = _resolve) -> None:
    """Raise FetchError unless url is a plain http(s) link to a public address."""
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        parsed.port  # noqa: B018 - raises ValueError on a bad port
    except ValueError:
        raise FetchError("bad_url")
    if parsed.scheme not in ("http", "https") or not host:
        raise FetchError("bad_url")
    if parsed.username is not None or parsed.password is not None:
        raise FetchError("bad_url")
    if allow_private:
        return
    addrs = resolver(host)
    if not addrs:
        raise FetchError("fetch_failed")
    if not all(_is_public(a) for a in addrs):
        raise FetchError("blocked_address")


_UNSAFE_CHAR = re.compile(r"[^\x21-\x7e]")


def wire_url(url: str) -> str:
    """Percent-encode spaces and non-ASCII outside the host, as a browser does.

    http.client refuses both in a request line, so a pasted link such as
    .../wiki/Straße would otherwise fail as a bad link.
    """
    if not _UNSAFE_CHAR.search(url):
        return url
    parts = urlsplit(url)

    def enc(s: str) -> str:
        return _UNSAFE_CHAR.sub(lambda m: quote(m.group(0), safe=""), s)

    return urlunsplit((parts.scheme, parts.netloc, enc(parts.path), enc(parts.query),
                       enc(parts.fragment)))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _urlopen(url: str, timeout: float, max_bytes: int) -> Raw:
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers=HEADERS, method="GET")
    try:
        resp = opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        resp = e
    return _from_response(resp, max_bytes)


def _read_capped(resp, max_bytes: int, clock, total: float) -> bytes:
    deadline = clock() + total
    chunks, size = [], 0
    while True:
        chunk = resp.read(min(CHUNK, max_bytes + 1 - size))
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
        if size > max_bytes:
            raise FetchError("too_large")
        if clock() > deadline:
            raise FetchError("fetch_failed")
    return b"".join(chunks)


def _from_response(resp, max_bytes: int, clock=time.monotonic, total: float = TOTAL_SECONDS) -> Raw:
    try:
        status = getattr(resp, "status", None) or resp.code
        headers = resp.headers
        length = headers.get("Content-Length")
        try:
            length = int(length) if length is not None else None
        except ValueError:
            length = None
        if length is not None and length > max_bytes:
            raise FetchError("too_large")
        ctype = headers.get("Content-Type") or ""
        location = headers.get("Location")
        body = b""
        if status < 300:
            body = _read_capped(resp, max_bytes, clock, total)
        return Raw(status, ctype, location, length, body)
    finally:
        close = getattr(resp, "close", None)
        if close:
            close()


def _curl(url: str, timeout: float, max_bytes: int, runner) -> Raw:
    """One hop through curl; redirects are followed by the caller, not curl."""
    fd, out = tempfile.mkstemp(prefix="magpie-fetch-")
    os.close(fd)
    argv = [CURL, "-q", "--silent", "--show-error", "--max-redirs", "0",
            "--proto", "=http,https", "--max-time", str(int(timeout) + 10),
            "--max-filesize", str(max_bytes), "-A", USER_AGENT,
            "-H", "Accept: " + HEADERS["Accept"], "-H", "Accept-Encoding: identity",
            "-o", out, "--write-out", "%{http_code}\n%{content_type}\n%{redirect_url}",
            url]
    try:
        try:
            proc = runner(argv, timeout=timeout + 15)
        except (TimeoutExpired, OSError):
            raise FetchError("fetch_failed")
        if proc.returncode == 63:
            raise FetchError("too_large")
        if proc.returncode != 0:
            raise FetchError("fetch_failed")
        parts = (proc.stdout or "").split("\n")
        try:
            status = int(parts[0])
        except (ValueError, IndexError):
            raise FetchError("fetch_failed")
        ctype = parts[1] if len(parts) > 1 else ""
        location = parts[2].strip() if len(parts) > 2 and parts[2].strip() else None
        with open(out, "rb") as fh:
            body = fh.read(max_bytes + 1)
        if len(body) > max_bytes:
            raise FetchError("too_large")
        return Raw(status, ctype, location, None, body)
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass


def _is_cert_error(exc: BaseException) -> bool:
    if isinstance(exc, ssl.SSLCertVerificationError):
        return True
    reason = getattr(exc, "reason", None)
    return isinstance(reason, ssl.SSLCertVerificationError)


def _charset_from_header(ctype: str) -> Optional[str]:
    m = re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", ctype, re.I)
    return m.group(1).lower() if m else None


def _charset_from_meta(head: bytes) -> Optional[str]:
    text = head.decode("ascii", errors="ignore")
    m = (re.search(r"<meta[^>]+charset\s*=\s*[\"']?([\w.:-]+)", text, re.I)
         or re.search(r"<meta[^>]+content\s*=\s*[\"'][^\"']*charset=([\w.:-]+)", text, re.I))
    return m.group(1).lower() if m else None


def decode(body: bytes, header_charset: Optional[str]) -> Tuple[str, Optional[str]]:
    for cs in (header_charset, _charset_from_meta(body[:4096])):
        if not cs:
            continue
        try:
            return body.decode(cs), cs
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("utf-8", errors="replace"), None


def fetch_page(url: str, *, timeout: float = 20, max_bytes: int = 5_000_000,
               max_redirects: int = 5, allow_private: bool = False,
               opener: Optional[Callable] = None, resolver: Callable = _resolve,
               runner: Callable = default_runner,
               accept: Tuple[str, ...] = HTML_TYPES) -> Page:
    get = opener if opener is not None else _urlopen
    use_curl = False
    current = url
    for _hop in range(max_redirects + 1):
        current = wire_url(current)
        check_url(current, allow_private, resolver)
        try:
            if use_curl:
                raw = _curl(current, timeout, max_bytes, runner)
            else:
                raw = get(current, timeout, max_bytes)
        except FetchError:
            raise
        except (urllib.error.URLError, ssl.SSLError, http.client.HTTPException, OSError) as e:
            if not use_curl and _is_cert_error(e):
                use_curl = True
                raw = _curl(current, timeout, max_bytes, runner)
            else:
                raise FetchError("fetch_failed")
        except ValueError:
            raise FetchError("bad_url")
        if (raw.length or 0) > max_bytes or len(raw.body) > max_bytes:
            raise FetchError("too_large")
        if 300 <= raw.status < 400 and raw.location:
            current = urljoin(current, raw.location)
            continue
        if raw.status >= 300:
            raise FetchError("http_error")
        base = raw.content_type.split(";")[0].strip().lower()
        if base not in accept:
            raise FetchError("unsupported_content")
        html, cs = decode(raw.body, _charset_from_header(raw.content_type))
        return Page(current, raw.status, base, cs, html)
    raise FetchError("fetch_failed")


# --- a page's own audio file (a podcast episode on an article page) ---------------

MEDIA_MAX_BYTES = 600_000_000   # about ten hours of 128 kbit/s MP3
MEDIA_TOTAL_SECONDS = 1800
MEDIA_TYPE_PREFIXES = ("audio/", "video/")
MEDIA_OCTET_TYPES = ("application/octet-stream", "binary/octet-stream")


def is_media_type(ctype: str) -> bool:
    base = (ctype or "").split(";")[0].strip().lower()
    return base.startswith(MEDIA_TYPE_PREFIXES) or base in MEDIA_OCTET_TYPES


def _open_stream(url: str, timeout: float):
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers=dict(HEADERS, Accept="audio/*,video/*;q=0.9,*/*;q=0.5"),
                                 method="GET")
    try:
        return opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        return e


def _stream_to(resp, dest: str, max_bytes: int, clock, total: float) -> int:
    deadline = clock() + total
    size = 0
    with open(dest, "wb") as fh:
        while True:
            chunk = resp.read(CHUNK)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                raise FetchError("too_large")
            fh.write(chunk)
            if clock() > deadline:
                raise FetchError("fetch_failed")
    return size


def _curl_media(url: str, dest: str, timeout: float, max_bytes: int, total: float,
                runner) -> Tuple[int, str, Optional[str]]:
    """One hop through curl straight into dest; the caller follows redirects."""
    argv = [CURL, "-q", "--silent", "--show-error", "--max-redirs", "0",
            "--proto", "=http,https", "--connect-timeout", str(int(timeout)),
            "--max-time", str(int(total)), "--max-filesize", str(max_bytes), "-A", USER_AGENT,
            "-H", "Accept: audio/*,video/*;q=0.9,*/*;q=0.5", "-H", "Accept-Encoding: identity",
            "-o", dest, "--write-out", "%{http_code}\n%{content_type}\n%{redirect_url}", url]
    try:
        proc = runner(argv, timeout=total + 15)
    except (TimeoutExpired, OSError):
        raise FetchError("fetch_failed")
    if proc.returncode == 63:
        raise FetchError("too_large")
    if proc.returncode != 0:
        raise FetchError("fetch_failed")
    parts = (proc.stdout or "").split("\n")
    try:
        status = int(parts[0])
    except (ValueError, IndexError):
        raise FetchError("fetch_failed")
    ctype = parts[1] if len(parts) > 1 else ""
    location = parts[2].strip() if len(parts) > 2 and parts[2].strip() else None
    return status, ctype, location


def fetch_media(url: str, dest: str, *, timeout: float = 20, max_bytes: int = MEDIA_MAX_BYTES,
                total: float = MEDIA_TOTAL_SECONDS, max_redirects: int = 5,
                allow_private: bool = False, opener: Optional[Callable] = None,
                resolver: Callable = _resolve, runner: Callable = default_runner,
                clock: Callable = time.monotonic) -> str:
    """Download one audio (or video) file into `dest` under the page fetch's rules: http(s)
    only, every hop's address checked, verified TLS (curl on a cert-chain failure, never
    unverified), a size cap and a whole-download deadline. Returns the final link.
    A partial file is removed on failure."""
    get = opener if opener is not None else _open_stream
    use_curl = False
    current = url
    try:
        for _hop in range(max_redirects + 1):
            current = wire_url(current)
            check_url(current, allow_private, resolver)
            if not use_curl:
                try:
                    resp = get(current, timeout)
                except FetchError:
                    raise
                except (urllib.error.URLError, ssl.SSLError, http.client.HTTPException, OSError) as e:
                    if not _is_cert_error(e):
                        raise FetchError("fetch_failed")
                    use_curl = True
                except ValueError:
                    raise FetchError("bad_url")
            if use_curl:
                status, ctype, location = _curl_media(current, dest, timeout, max_bytes, total, runner)
                if 300 <= status < 400 and location:
                    current = urljoin(current, location)
                    continue
                if status >= 300:
                    raise FetchError("http_error")
                if not is_media_type(ctype):
                    raise FetchError("unsupported_content")
                return current
            try:
                status = getattr(resp, "status", None) or resp.code
                headers = resp.headers
                location = headers.get("Location")
                if 300 <= status < 400 and location:
                    current = urljoin(current, location)
                    continue
                if status >= 300:
                    raise FetchError("http_error")
                if not is_media_type(headers.get("Content-Type") or ""):
                    raise FetchError("unsupported_content")
                length = headers.get("Content-Length")
                try:
                    if length is not None and int(length) > max_bytes:
                        raise FetchError("too_large")
                except ValueError:
                    pass
                try:
                    _stream_to(resp, dest, max_bytes, clock, total)
                except (OSError, http.client.HTTPException, ssl.SSLError):
                    raise FetchError("fetch_failed")
                return current
            finally:
                close = getattr(resp, "close", None)
                if close:
                    close()
        raise FetchError("fetch_failed")
    except BaseException:
        try:
            os.unlink(dest)
        except OSError:
            pass
        raise
