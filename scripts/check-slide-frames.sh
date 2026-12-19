#!/usr/bin/env bash
# Real-ffmpeg smoke check: five synthetic slides (black 10 s, white 1 s, gray 40 s,
# yellow 5 s, navy 10 s) go through magpie.frames.cut_frames; each must be caught
# once. Usage: scripts/check-slide-frames.sh <folder under a path containing /build>
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
dir="${1:?usage: check-slide-frames.sh <folder under a /build path>}"
case "$dir" in
  *"/build"*) ;;
  *) echo "refusing $dir: it must sit inside a folder named build" >&2; exit 2 ;;
esac
mkdir -p "$dir"
dir="$(cd "$dir" && pwd)"

MAGPIE_SMOKE_DIR="$dir" PYTHONPATH="$root" python3 - <<'PY'
import os
import sys

from magpie import frames, tools, toolpath

d = os.environ["MAGPIE_SMOKE_DIR"]
ffmpeg = toolpath.find_tool("ffmpeg")
if not ffmpeg:
    sys.exit("ffmpeg not found")
video = os.path.join(d, "slides.mp4")
parts = [("black", 10), ("white", 1), ("gray", 40), ("yellow", 5), ("navy", 10)]
argv = [ffmpeg, "-nostdin", "-y", "-v", "error"]
for color, secs in parts:
    argv += ["-f", "lavfi", "-i", "color=c=%s:s=1920x1080:r=25:d=%d" % (color, secs)]
argv += ["-filter_complex", "".join("[%d:v]" % i for i in range(len(parts))) + "concat=n=%d:v=1:a=0[v]" % len(parts),
         "-map", "[v]", "-pix_fmt", "yuv420p", video]
proc = tools.quiet_runner(argv, timeout=300)
if proc.returncode != 0:
    sys.exit("could not build the test video")
kept, cut = frames.cut_frames(video, os.path.join(d, "frames"), ffmpeg=ffmpeg,
                              runner=tools.quiet_runner, duration=66)
line = "%d %s" % (len(kept), " ".join(str(int(round(f.t))) for f in kept))
print(line)
sys.exit(0 if line == "5 0 10 11 51 56" else 1)
PY
