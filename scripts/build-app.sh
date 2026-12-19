#!/usr/bin/env bash
# Build build/Magpie.app: a top-bar-only, ad-hoc-signed, non-sandboxed bundle.
#   build-app.sh            build only
#   build-app.sh --install  build, then put it in /Applications (scripts/install-app.sh)
set -euo pipefail

install=0
for arg in "$@"; do
  case "$arg" in
    --install) install=1 ;;
    *) echo "build-app.sh: unknown argument $arg" >&2; exit 2 ;;
  esac
done

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo"
# A menu-bar launch ("Rebuild & Restart") gets a bare PATH.
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin:${PATH:-}"

swift build --package-path app -c release --scratch-path build/swiftpm
bin_dir="$(swift build --package-path app -c release --scratch-path build/swiftpm --show-bin-path)"

bundle="build/Magpie.app"
rm -rf "$bundle"
mkdir -p "$bundle/Contents/MacOS" "$bundle/Contents/Resources"
cp "$bin_dir/Magpie" "$bundle/Contents/MacOS/Magpie"
cp app/Resources/Info.plist "$bundle/Contents/Info.plist"
plutil -replace MagpiePipelinePath -string "$repo/bin/magpie" "$bundle/Contents/Info.plist"
plutil -replace MagpieRepoPath -string "$repo" "$bundle/Contents/Info.plist"

# Ad-hoc signature, no entitlements, no hardened runtime: the app is not sandboxed.
codesign --force --sign - "$bundle"
codesign --verify --strict "$bundle"

echo "$repo/$bundle"

if [ "$install" = 1 ]; then
  bash "$repo/scripts/install-app.sh" --from "$repo/$bundle"
fi
