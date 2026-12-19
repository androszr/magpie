#!/usr/bin/env bash
# Redraw the README screenshots from Magpie's own SwiftUI views and a made-up sample
# knowledge base: no screen-capture permission, no real notes, no real settings.
# Draws the committed HEAD (never half-finished edits in the working tree) and writes
# docs/images/{popover,library,ask}.png. Build output stays in build/readme-shots.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WORK="$REPO/build/readme-shots"
SRC="$WORK/src"
rm -rf "$WORK" && mkdir -p "$SRC" "$WORK/pkg/Sources/Shots" "$WORK/index" "$WORK/other-kb"
git -C "$REPO" archive HEAD app bin magpie | tar -x -C "$SRC"
python3 "$REPO/scripts/readme-shots/make_kb.py" "$WORK/kb"
cat > "$WORK/settings.json" <<JSON
{"kb_dir": "$WORK/kb", "max_parallel": 2,
 "knowledge_bases": [{"id": "store-ops", "name": "Store operations", "path": "$WORK/other-kb",
   "about": "Running stores day to day.", "topics": [{"slug": "general", "name": "General"}]}]}
JSON
export MAGPIE_SETTINGS="$WORK/settings.json" MAGPIE_INDEX_DIR="$WORK/index" MAGPIE_BIN="$SRC/bin/magpie"
export MAGPIE_INBOX="$WORK/inbox" MAGPIE_APP_HISTORY="$WORK/history.json"
"$SRC/bin/magpie" reindex --full >/dev/null
# The app's views, minus its @main, plus the harness's own entry point.
ln -s "$SRC/app/Sources/MagpieCore" "$WORK/pkg/Sources/MagpieCore"
for f in "$SRC"/app/Sources/MagpieApp/*.swift; do
  [ "$(basename "$f")" = MagpieApp.swift ] || ln -s "$f" "$WORK/pkg/Sources/Shots/"
done
ln -s "$REPO/scripts/readme-shots/main.swift" "$WORK/pkg/Sources/Shots/main.swift"
cat > "$WORK/pkg/Package.swift" <<'PKG'
// swift-tools-version:5.10
import PackageDescription
let package = Package(
    name: "Shots",
    platforms: [.macOS(.v14)],
    targets: [.target(name: "MagpieCore"), .executableTarget(name: "Shots", dependencies: ["MagpieCore"])],
    swiftLanguageVersions: [.v5]
)
PKG
swift build --package-path "$WORK/pkg" --scratch-path "$WORK/swiftpm"
mkdir -p "$REPO/docs/images"
"$WORK/swiftpm/debug/Shots" "$WORK/settings.json" "$WORK/index" "$SRC" "$REPO/docs/images"
