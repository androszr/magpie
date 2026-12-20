# Ship preflight — magpie profile (stdlib Python 3.9 pipeline + Swift menu-bar app)

Domain checks run by `preflight.sh` after the structural checklist. `$PLAN` is
the plan path; every finding is one `BLOCK:` or `WARN:` line starting with its
check id. The rules come from `docs/context.md` `## Conventions` and the
Decisions; a check is a BLOCK only where `tests/test_hermetic.py` would go red.

Three shared mechanics keep prose and quotations from firing, and no pattern
below matches a bare everyday word, only code-shaped tokens:

- **Build sections only** (M2–M8, M10–M12): scan `## Files to change`,
  `## New files` and `## Steps`, where a plan says what it will do. Context,
  Risks, Acceptance criteria and the Iteration log quote the forbidden thing
  in order to forbid it.
- **Quoted absence checks are not proposals:** a matched line containing
  `grep` is dropped.
- **Negated lines are not proposals:** a matched line containing `never`,
  `not `, `no `, `without`, `only` and the like is dropped.

## M1. Framework jargon in the plain-language zone — WARN

```bash
JARGON='SwiftUI|AppKit|MenuBarExtra|MagpieCore|Codable|Decodable|JSONDecoder|XCTest|unittest|subprocess|stdlib|JSONL|Info\.plist|\.entitlements|swift (build|test)|python3|bin/magpie|magpie/[a-z_]+\.py|app/(Sources|Tests|Resources)'
ZONE=$(awk '/^## What this does/{f=1} /^## Technical detail/{f=0} f' "$PLAN")
HIT=$(printf '%s\n' "$ZONE" | grep -E "$JARGON")
[ -n "$HIT" ] && echo "WARN: M1 — the plain-language zone names a framework, tool or path; relocate it below ## Technical detail"
true
```

## M2. Outside package or package manager — BLOCK

```bash
BUILD=$(awk '/^## /{h=$0; sub(/[[:space:]]+$/,"",h); t=(h=="## Files to change"||h=="## New files"||h=="## Steps"); next} t' "$PLAN")
NEG='never|not |no |without|instead of|rather than|avoid|don.t|refus|forbid|banned|trap|absent|only'
PAT='pip3? install|pipx install|requirements\.txt|pyproject\.toml|poetry add|(^|[^A-Za-z_.])(import|from) (requests|httpx|aiohttp|yaml|numpy|pandas|pydantic|bs4|lxml|openai|trafilatura|yt_dlp|whisper)([^A-Za-z_]|$)'
HIT=$(printf '%s\n' "$BUILD" | grep -E -e "$PAT" | grep -v 'grep' | grep -viE "$NEG")
[ -n "$HIT" ] && echo "BLOCK: M2 — magpie is stdlib-only (tests/test_hermetic.py); outside tools are CLIs found by magpie.toolpath.find_tool, never Python imports or installs"
true
```

## M3. Python newer than 3.9 — BLOCK

```bash
BUILD=$(awk '/^## /{h=$0; sub(/[[:space:]]+$/,"",h); t=(h=="## Files to change"||h=="## New files"||h=="## Steps"); next} t' "$PLAN")
NEG='never|not |no |without|instead of|rather than|avoid|don.t|refus|forbid|banned|trap|absent|only'
PAT='(import|from) tomllib|ExceptionGroup|except\*|TaskGroup|from typing import [A-Za-z, ]*(Self|TypeAlias|ParamSpec|LiteralString|TypeGuard)|datetime\.UTC|strict=True|(slots|kw_only)=True|^[[:space:]]*match [A-Za-z_.]+:[[:space:]]*$'
HIT=$(printf '%s\n' "$BUILD" | grep -E -e "$PAT" | grep -v 'grep' | grep -viE "$NEG")
[ -n "$HIT" ] && echo "BLOCK: M3 — 3.10+ only; the gate runs on /usr/bin/python3 3.9.6 and test_parses_as_python_39 fails"
true
```

## M4. subprocess outside magpie/tools.py — WARN

```bash
BUILD=$(awk '/^## /{h=$0; sub(/[[:space:]]+$/,"",h); t=(h=="## Files to change"||h=="## New files"||h=="## Steps"); next} t' "$PLAN")
NEG='never|not |no |without|instead of|rather than|avoid|don.t|refus|forbid|banned|trap|absent|only'
PAT='import subprocess|subprocess\.(run|Popen|check_output|check_call|call)'
HIT=$(printf '%s\n' "$BUILD" | grep -E -e "$PAT" | grep -v 'grep' | grep -viE "$NEG" | grep -v 'tools\.py')
[ -n "$HIT" ] && echo "WARN: M4 — only magpie/tools.py imports subprocess; run the tool through magpie.tools"
true
```

## M5. Network modules outside magpie/fetch.py — BLOCK

```bash
BUILD=$(awk '/^## /{h=$0; sub(/[[:space:]]+$/,"",h); t=(h=="## Files to change"||h=="## New files"||h=="## Steps"); next} t' "$PLAN")
NEG='never|not |no |without|instead of|rather than|avoid|don.t|refus|forbid|banned|trap|absent|only'
PAT='(^|[^A-Za-z_.])import (urllib\.request|http\.client|socket|ssl|smtplib)|from (urllib\.request|http\.client|socket|ssl|smtplib) import|urlopen\(|HTTPS?Connection\(|socket\.(socket|create_connection)\('
HIT=$(printf '%s\n' "$BUILD" | grep -E -e "$PAT" | grep -v 'grep' | grep -viE "$NEG" | grep -v 'fetch\.py')
[ -n "$HIT" ] && echo "BLOCK: M5 — only magpie/fetch.py touches the network (test_no_network_modules_outside_fetch); go through magpie.fetch"
true
```

## M6. Anything that sends data off the Mac — WARN

```bash
BUILD=$(awk '/^## /{h=$0; sub(/[[:space:]]+$/,"",h); t=(h=="## Files to change"||h=="## New files"||h=="## Steps"); next} t' "$PLAN")
NEG='never|not |no |without|instead of|rather than|avoid|don.t|refus|forbid|banned|trap|absent|only'
PAT='URLSession|import posthog|posthog\.capture|PostHogSDK'
HIT=$(printf '%s\n' "$BUILD" | grep -E -e "$PAT" | grep -v 'grep' | grep -viE "$NEG")
[ -n "$HIT" ] && echo "WARN: M6 — the app makes no network requests and analytics are local; events go to the local JSONL file through track()"
true
```

## M7. A cookie file — BLOCK

```bash
BUILD=$(awk '/^## /{h=$0; sub(/[[:space:]]+$/,"",h); t=(h=="## Files to change"||h=="## New files"||h=="## Steps"); next} t' "$PLAN")
NEG='never|not |no |without|instead of|rather than|avoid|don.t|refus|forbid|banned|trap|absent|only'
PAT='--cookies[ =]|cookies\.txt|cookiefile|cookie_file|MozillaCookieJar'
HIT=$(printf '%s\n' "$BUILD" | grep -E -e "$PAT" | grep -v 'grep' | grep -viE "$NEG")
[ -n "$HIT" ] && echo "BLOCK: M7 — cookies are never stored (test_no_cookie_file_flag); only --cookies-from-browser <browser>"
true
```

## M8. Claude any way but the Mac's own CLI — BLOCK

```bash
BUILD=$(awk '/^## /{h=$0; sub(/[[:space:]]+$/,"",h); t=(h=="## Files to change"||h=="## New files"||h=="## Steps"); next} t' "$PLAN")
NEG='never|not |no |without|instead of|rather than|avoid|don.t|refus|forbid|banned|trap|absent|only'
PAT='(^|[^A-Za-z_.])(import|from) anthropic([^A-Za-z_]|$)|anthropic\.Anthropic|api\.anthropic\.com|@anthropic-ai/sdk|claude[-_]agent[-_]sdk'
HIT=$(printf '%s\n' "$BUILD" | grep -E -e "$PAT" | grep -v 'grep' | grep -viE "$NEG")
[ -n "$HIT" ] && echo "BLOCK: M8 — Claude runs only as the Mac's claude CLI through magpie.claude, never the SDK or an API key"
true
```

## M9. Stored shape without a tolerant decode — WARN

```bash
SHAPE='Codable|Decodable|JSONDecoder|decodeIfPresent|json\.loads?\(|settings\.json|app-history\.json|"schema"|DEFAULTS'
SAYS='tolerant|default|decodeIfPresent|absent|missing|older build|migrat'
if grep -qE "$SHAPE" "$PLAN"; then
  grep -qiE "$SAYS" "$PLAN" \
    || echo "WARN: M9 — a stored shape is read by an older build; say what the default is when the key is absent"
fi
true
```

## M10. Build output outside a build folder — WARN

```bash
TMP='(^|[^A-Za-z0-9_$}])(/private)?/tmp(/|[^A-Za-z0-9_]|$)'
NEG='never|not |no |without|instead of|rather than|avoid|don.t|refus|forbid|banned|trap|absent|only'
BUILD=$(awk '/^## /{h=$0; sub(/[[:space:]]+$/,"",h); t=(h=="## Files to change"||h=="## New files"||h=="## Steps"); next} t' "$PLAN")
HIT=$(printf '%s\n' "$BUILD" | grep -v 'grep' | grep -viE "$NEG" | grep -E "$TMP")
OUT=$(printf '%s\n' "$BUILD" | grep -v 'grep' | grep -E -e '-derivedDataPath|--scratch-path' | grep -v 'build')
if [ -n "$HIT" ] || [ -n "$OUT" ]; then
  echo "WARN: M10 — build output goes inside a build folder (\$SCRATCH/build or the session scratch folder), never bare /tmp"
fi
true
```

## M11. A sandbox or an entitlements file for the app — WARN

```bash
ENT='\.entitlements'
SANDBOX='com\.apple\.security\.app-sandbox'
NEG='never|not |no |without|instead of|rather than|avoid|don.t|refus|forbid|banned|trap|absent|only'
ROWS=$(awk '/^## /{h=$0; sub(/[[:space:]]+$/,"",h); t=(h=="## New files"); next} t' "$PLAN" | grep '^|' | grep -E "$ENT")
BOX=$(awk '/^## /{h=$0; sub(/[[:space:]]+$/,"",h); t=(h=="## Files to change"||h=="## New files"||h=="## Steps"); next} t' "$PLAN" | grep -v 'grep' | grep -viE "$NEG" | grep -E "$SANDBOX")
if [ -n "$ROWS" ] || [ -n "$BOX" ]; then
  echo "WARN: M11 — the app is not sandboxed and has no entitlements file (decision menubar-shell): it must run python3, claude, yt-dlp and ffmpeg"
fi
true
```

## M12. A privacy-gated macOS API without its usage string — WARN

```bash
API='AVCaptureDevice|AVAudioRecorder|AVAudioEngine|SFSpeechRecognizer|CLLocationManager|PHPhotoLibrary|CNContactStore|EKEventStore|CBCentralManager'
KEY='NS[A-Za-z]+UsageDescription'
BUILD=$(awk '/^## /{h=$0; sub(/[[:space:]]+$/,"",h); t=(h=="## Files to change"||h=="## New files"||h=="## Steps"); next} t' "$PLAN")
if printf '%s\n' "$BUILD" | grep -qE "$API"; then
  { grep -qE "$KEY" "$PLAN" && grep -qF 'app/Resources/Info.plist' "$PLAN"; } \
    || echo "WARN: M12 — a privacy-gated API needs its usage string in the one bundle plist app/Resources/Info.plist, or the system ends the app"
fi
true
```

## M13. Screen plan without a named seam — WARN

```bash
SCREEN='screen|window|popover|menu[ -]bar|panel|(^|[^a-z])ui([^a-z]|$)'
SEAM='MagpieCore|[Ss]tore|pure function|reducer|swift test'
if grep -E '^- \*\*Surfaces:\*\*' "$PLAN" | grep -qiE "$SCREEN"; then
  grep -qE "$SEAM" "$PLAN" \
    || echo "WARN: M13 — a screen plan names the testable seam; logic lives in MagpieCore so its checks are not manual"
fi
true
```
