#!/usr/bin/env bash
# Install Magpie's free local tools. Safe to run again: anything present is skipped.
# Decision: trafilatura comes from Homebrew (bottled), not pipx, so no second package manager.
# Decision: the bgutil plugin is the release zip in the yt-dlp user plugin folder, so a brew upgrade never wipes it.
set -euo pipefail

BGUTIL_VERSION=2.0.2
BGUTIL_ZIP_SHA256=a26b980bf6d8e8400d8f21445daa4d8381bf6183d20f0be309391f86b31e27ef
BGUTIL_COMMIT=26475e9d3665b972c4aeb83b4dbaafcf64b88438
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

brew=""
if command -v brew >/dev/null 2>&1; then
  brew="$(command -v brew)"
else
  for cand in ${MAGPIE_BREW_CANDIDATES-/opt/homebrew/bin/brew /usr/local/bin/brew}; do
    if [ -x "$cand" ]; then brew="$cand"; break; fi
  done
fi
if [ -z "$brew" ]; then
  echo "Homebrew is required: see https://brew.sh"
  exit 1
fi

# idempotent: skip a formula when brew list --versions reports it
for formula in yt-dlp ffmpeg deno trafilatura; do
  if "$brew" list --versions "$formula" >/dev/null 2>&1; then
    echo "ok $formula"
  else
    "$brew" install "$formula"
  fi
done

# yt-dlp plugin: the proof-of-origin (PO token) add-on.
dest="${XDG_CONFIG_HOME:-$HOME/.config}/yt-dlp/plugins"
if [ -f "$dest/.bgutil-version" ] && [ "$(cat "$dest/.bgutil-version")" = "$BGUTIL_VERSION" ] \
   && [ -f "$dest/bgutil-ytdlp-pot-provider.zip" ]; then
  echo "ok bgutil plugin $BGUTIL_VERSION"
else
  mkdir -p "$dest"
  tmpzip="$(mktemp "${TMPDIR:-/tmp}/bgutil-zip.XXXXXX")"
  curl -fsSL -o "$tmpzip" \
    "https://github.com/Brainicism/bgutil-ytdlp-pot-provider/releases/download/$BGUTIL_VERSION/bgutil-ytdlp-pot-provider.zip"
  actual="$(shasum -a 256 "$tmpzip" | awk '{print $1}')"
  if [ "$actual" != "$BGUTIL_ZIP_SHA256" ]; then
    rm -f "$tmpzip"
    echo "bgutil plugin zip checksum mismatch; refusing to install it"
    exit 1
  fi
  mv "$tmpzip" "$dest/bgutil-ytdlp-pot-provider.zip"
  echo "$BGUTIL_VERSION" > "$dest/.bgutil-version"
fi

# Provider: cloned at the same tag as the plugin, built with deno.
home="$HOME/Library/Application Support/Magpie/tools/bgutil-ytdlp-pot-provider"
if [ "$(git -C "$home" describe --tags 2>/dev/null || true)" = "$BGUTIL_VERSION" ] \
   && [ "$(git -C "$home" rev-parse HEAD 2>/dev/null || true)" = "$BGUTIL_COMMIT" ] \
   && [ -d "$home/server/node_modules" ]; then
  echo "ok bgutil provider $BGUTIL_VERSION"
else
  rm -rf "$home"
  mkdir -p "$(dirname "$home")"
  git clone --depth 1 --single-branch --branch "$BGUTIL_VERSION" \
    https://github.com/Brainicism/bgutil-ytdlp-pot-provider.git "$home"
  if [ "$(git -C "$home" rev-parse HEAD)" != "$BGUTIL_COMMIT" ]; then
    echo "bgutil provider commit mismatch; refusing to build it"
    exit 1
  fi
  deno_bin="$(command -v deno || true)"
  if [ -z "$deno_bin" ]; then
    deno_bin="$("$brew" --prefix)/bin/deno"
  fi
  (cd "$home/server" && "$deno_bin" install --allow-scripts=npm:canvas --frozen)
fi

if [ "${MAGPIE_BOOTSTRAP_SKIP_DOCTOR:-}" = "1" ]; then
  exit 0
fi
cd "$REPO_ROOT"
exec bin/magpie doctor
