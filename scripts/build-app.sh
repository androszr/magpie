#!/usr/bin/env bash
# Build build/Magpie.app: a top-bar-only, ad-hoc-signed, non-sandboxed bundle.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo"

swift build --package-path app -c release --scratch-path build/swiftpm
bin_dir="$(swift build --package-path app -c release --scratch-path build/swiftpm --show-bin-path)"

bundle="build/Magpie.app"
rm -rf "$bundle"
mkdir -p "$bundle/Contents/MacOS" "$bundle/Contents/Resources"
cp "$bin_dir/Magpie" "$bundle/Contents/MacOS/Magpie"
cp app/Resources/Info.plist "$bundle/Contents/Info.plist"
plutil -replace MagpiePipelinePath -string "$repo/bin/magpie" "$bundle/Contents/Info.plist"

# Ad-hoc signature, no entitlements, no hardened runtime: the app is not sandboxed.
codesign --force --sign - "$bundle"
codesign --verify --strict "$bundle"

echo "$repo/$bundle"
