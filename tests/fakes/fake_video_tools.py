#!/usr/bin/env python3
"""One script standing in for ffmpeg, ffprobe, mw and claude in CLI tests.

Invoked as `fake_video_tools.py <name> <args...>` through a tiny shell shim.
"""
import json
import os
import re
import sys
from pathlib import Path

FIX = Path(__file__).resolve().parent.parent / "fixtures" / "video"
JPEG = b"\xff\xd8\xff\xe0fake\xff\xd9"


def main(argv):
    name, args = argv[1], argv[2:]
    if name == "ffprobe":
        sys.stdout.write((FIX / "ffprobe.json").read_text())
    elif name == "ffmpeg":
        if "-vn" in args:
            Path(args[-1]).write_bytes(b"RIFFfake")
        elif args[-1].endswith("f_%04d.jpg"):
            text = (FIX / "showinfo.txt").read_text()
            for i in range(1, text.count("pts_time:") + 1):
                Path(args[-1] % i).write_bytes(JPEG)
            sys.stderr.write(text)
        else:
            Path(args[-1]).write_bytes(JPEG)
    elif name == "mw":
        Path(args[args.index("-o") + 1]).write_text((FIX / "sample.srt").read_text())
    elif name == "claude":
        prompt = sys.stdin.read()
        if "<<<SLIDE_TRANSCRIPT_START>>>" in prompt:
            names = list(dict.fromkeys(re.findall(r"f_\d{4,}\.jpg", prompt.split("<<<SLIDE_TRANSCRIPT_START>>>")[0])))
            slides = [{"frame": n, "title": "Slide " + n[2:-4], "text": "Words on %s" % n} for n in names]
            sys.stdout.write(json.dumps({"type": "result", "is_error": False,
                                         "result": json.dumps({"slides": slides})}))
            return 0
        obj = json.loads((FIX / "understanding.json").read_text())
        frames = list(dict.fromkeys(re.findall(r"f_\d{4,}\.jpg", prompt)))
        obj["visual_notes"] = [{"frame": f, "observation": "Slide shown in %s." % f} for f in frames[:2]]
        sys.stdout.write(json.dumps({"type": "result", "is_error": False, "result": json.dumps(obj)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
