#!/usr/bin/env bash
# Real-Vision smoke check: compiles the on-device slide reader (magpie/ocr/ocr_frames.swift) into
# <folder>/tools/ and reads two fixtures through magpie.slide_ocr: a title slide must give the title
# "Quarterly Results" and a solid grey picture must count as having no text.
# Usage: scripts/check-slide-ocr.sh <folder under a path containing /build>
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
dir="${1:?usage: check-slide-ocr.sh <folder under a /build path>}"
case "$dir" in
  *"/build"*) ;;
  *) echo "refusing $dir: it must sit inside a folder named build" >&2; exit 2 ;;
esac
mkdir -p "$dir/frames"
dir="$(cd "$dir" && pwd)"
cp "$root/tests/fixtures/ocr/slide_title.jpg" "$dir/frames/f_0001.jpg"
cp "$root/tests/fixtures/ocr/blank.jpg" "$dir/frames/f_0002.jpg"

unset MAGPIE_SLIDE_OCR
MAGPIE_SETTINGS="$dir/settings.json" MAGPIE_SMOKE_DIR="$dir" PYTHONPATH="$root" python3 - <<'PY'
import os
import sys

from magpie import slide_ocr

d = os.environ["MAGPIE_SMOKE_DIR"]
frames = [("f_0001.jpg", 0.0), ("f_0002.jpg", 3.0)]
try:
    got = slide_ocr.VisionReader().read(os.path.join(d, "frames"), [n for n, _ in frames])
except slide_ocr.OcrUnavailable as e:
    sys.exit("slide reader unavailable: %s" % e.reason)
rec = slide_ocr.build_record(frames, got, max_chars=2000)
title = rec.slides[0][2] if rec.slides else ""
line = "title=%s blank=%s" % (title, ",".join(rec.blank))
print(line)
sys.exit(0 if "Quarterly Results" in title and rec.blank == ["f_0002.jpg"] else 1)
PY
