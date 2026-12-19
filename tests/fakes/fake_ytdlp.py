#!/usr/bin/env python3
"""A pretend yt-dlp for the hermetic tests. Never touches the network.

Appends its argv to $FAKE_YTDLP_ARGV_LOG (one JSON list per line) and behaves by
$FAKE_YTDLP_MODE: ok | bot_check | sign_in | po_token | rate_limited | network |
unavailable | cookies_unreadable (only a run reading the browser fails) |
needs_sign_in (a bot check unless the browser's sign-in is read) | captions_429
(a run asking for subtitles is refused with YouTube's 429) | fail_all |
partial_fail_all (writes the info JSON and captions, then refuses every attempt) |
subs_refused (like captions_429, but the info JSON is written before the refusal).
Extras: FAKE_YTDLP_INFO (a JSON file merged over the canned info), FAKE_YTDLP_VTT
(captions text file), FAKE_YTDLP_EMPTY (no description, no captions).
"""
import json
import os
import sys

SECRET = "SECRET-COOKIE-VALUE"
CANNED = {
    "bot_check": "ERROR: [youtube] abc: Sign in to confirm you're not a bot",
    "sign_in": "ERROR: [youtube] abc: Sign in to confirm your age. This video may be inappropriate",
    "po_token": "ERROR: [youtube] abc: The following formats require a GVS PO Token",
    "rate_limited": "ERROR: unable to download: HTTP Error 429: Too Many Requests",
    "network": "ERROR: [youtube] abc: Unable to download webpage: timed out",
    "unavailable": "ERROR: [youtube] abc: Video unavailable. This video has been removed",
    "cookies_unreadable": "ERROR: could not find chrome cookies database in /nowhere",
    "fail_all": "ERROR: [youtube] abc: Sign in to confirm you're not a bot",
    "partial_fail_all": "ERROR: [youtube] abc: The following formats require a GVS PO Token",
}


def main():
    argv = sys.argv[1:]
    log = os.environ.get("FAKE_YTDLP_ARGV_LOG")
    if log:
        with open(log, "a") as fh:
            fh.write(json.dumps(argv) + "\n")
    mode = os.environ.get("FAKE_YTDLP_MODE", "ok")
    if "--version" in argv:
        print("2026.12.01")
        return 0
    template = argv[argv.index("-o") + 1]
    work = os.path.dirname(template).replace("%%", "%")
    vid = argv[-1].split("v=")[-1]
    skip = "--skip-download" in argv
    cookies = "--cookies-from-browser" in argv
    if cookies and mode != "cookies_unreadable":
        sys.stderr.write("Extracted 42 cookies from chrome\n")
    if mode == "cookies_unreadable" and not cookies:
        mode = "ok"
    if mode == "needs_sign_in_unreadable":
        mode = "cookies_unreadable" if cookies else ("ok" if skip else "bot_check")
    if mode == "needs_sign_in":
        mode = "ok" if cookies else "bot_check"
    if mode == "captions_429":
        if "--write-subs" in argv:
            sys.stderr.write("ERROR: Unable to download video subtitles for 'en': "
                             "HTTP Error 429: Too Many Requests\n")
            return 1
        mode = "ok"
    if mode == "partial_fail_all" and not skip:
        with open(os.path.join(work, vid + ".info.json"), "w") as fh:
            json.dump({"id": vid, "title": "Fake title", "height": 1080}, fh)
        with open(os.path.join(work, vid + ".en.vtt"), "w") as fh:
            fh.write("WEBVTT\n\n00:00.000 --> 00:01.000\nhello\n")
    no_vtt = False
    if mode == "subs_refused":
        if "--write-subs" in argv:
            with open(os.path.join(work, vid + ".info.json"), "w") as fh:
                json.dump({"id": vid, "title": "Fake title", "height": 1080}, fh)
            sys.stderr.write("ERROR: Unable to download video subtitles for 'en': "
                             "HTTP Error 429: Too Many Requests\n")
            sys.stderr.write("Cookie: SAPISID=" + SECRET + "\n")
            return 1
        mode, no_vtt = "ok", True
    if mode != "ok" and not (skip and mode not in ("fail_all", "partial_fail_all")):
        sys.stderr.write(CANNED.get(mode, CANNED["bot_check"]) + "\n")
        sys.stderr.write("Cookie: SAPISID=" + SECRET + "\n")
        return 1
    sys.stderr.write("Cookie: SAPISID=" + SECRET + "\n")
    info = {
        "id": vid, "title": "Fake title", "channel": "Fake channel",
        "description": "Fake description", "duration": 19, "height": 1080,
        "format_note": "1080p Premium" if not skip else "",
        "webpage_url": "https://www.youtube.com/watch?v=" + vid + "&extra=1",
        "formats": [{"url": "https://example.invalid/x", "cookies": SECRET}],
        "http_headers": {"Cookie": SECRET}, "_version": {"x": 1},
    }
    rich = os.environ.get("FAKE_YTDLP_INFO")
    if rich:
        with open(rich) as fh:
            info.update(json.load(fh))
        info["id"] = vid
    if os.environ.get("FAKE_YTDLP_EMPTY"):
        info["description"] = ""
    with open(os.path.join(work, vid + ".info.json"), "w") as fh:
        json.dump(info, fh)
    vtt = os.environ.get("FAKE_YTDLP_VTT")
    text = "WEBVTT\n\n00:00.000 --> 00:01.000\nhello\n"
    if vtt:
        with open(vtt) as fh:
            text = fh.read()
    if not os.environ.get("FAKE_YTDLP_EMPTY") and not no_vtt and "--write-subs" in argv:
        with open(os.path.join(work, vid + ".en.vtt"), "w") as fh:
            fh.write(text)
    if not skip:
        with open(os.path.join(work, vid + ".mp4"), "wb") as fh:
            fh.write(b"fake video")
    return 0


if __name__ == "__main__":
    sys.exit(main())
