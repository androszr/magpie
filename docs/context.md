<!-- BEGIN DARK ARMY PACK — managed, edits here are overwritten -->
# Project context — magpie

Ground truth for every agent in `.claude/agents/`. Read this first, before
exploring the tree. If something here contradicts the code, the code wins —
say so in your report rather than silently working around it.

Three sections here are read by machinery, not only by people, so keep their
shape: the **Identity** table (gates), the **Reviewers** table (which domain
reviewer fires on which paths) and the **Conventions** list (what the
preflight, the verifier and the reviewers enforce).

Fill this file in. Dark Army keeps it in step with its agent pack only until
the project edits it: from the first edit on, a resync leaves the whole file
alone, whatever the marker line above says. To take a newer template later,
delete the file and resync.

## Identity

| Field | Value |
|---|---|
| `src_dir` | `ios/` |
| Framework | <one line: what this is built with and where it runs> |
| Package manager | <e.g. pnpm 11 (Node 22) / Swift Package Manager / none> |
| `ios_build_gate` | `xcodebuild build -project ios/Magpie.xcodeproj -scheme Magpie -destination 'generic/platform=iOS Simulator' -quiet` |
| `ios_test_gate` | `xcrun simctl bootstatus 'iPhone 16' -b && xcodebuild test-project ios/Magpie.xcodeproj -scheme Magpie -destination 'platform=iOS Simulator,name=iPhone 16' -quiet` |
| `entitlements_gate` | `python3 scripts/check-entitlements.py` |
| `privacy_gate` | `python3 scripts/check-privacy-strings.py` |
| `guards_test_gate` | `python3 -m unittest discover -s scripts/tests -p 'test_*.py'` |
| Plans | `plans/<YYYY-MM-DD>-<slug>.md` |
| Scout reports | `scout/<YYYY-MM-DD>-<slug>/report.md` |
| Manual checks | `manual-check/<YYYY-MM-DD>-<slug>/check.md` |
| Taste canvas | `taste/<slug>/index.html` (committed; `source.*` git-ignored) |
| Security audits | `security-audit/run-<N>/` (git-ignored) |
| Reference docs | <the docs a planner should read after this one> |

**Every gate must pass before any handoff.** Run them in the order listed —
the fast ones fail first. Agents read the commands from this table; none of
them hardcodes one.

## Reviewers

One row per domain reviewer. `/buildidea` Phase 6.8 greps the changed-file list
against each regex and spawns every reviewer that matches; `/review --deep`
hands the diff to the first one. The regex is a floor — a reviewer is also
spawned on judgment when the diff touches its domain through other files.

| Agent | Fires when a changed path matches |
|---|---|
| `magpie-app-reviewer` | `ios/Config/|\.entitlements$|Info[A-Za-z-]*\.plist$|\.xcconfig$|Keychain|Push|Notification|Background|BGTask|ExportOptions|testflight\.yml|ios\.yml` |
| `magpie-integration-reviewer` | `\.xcodeproj/|project\.yml$|Package\.(swift|resolved)$|\.github/workflows/|^scripts/|Migration|Schema|Codable|UserDefaults|SwiftData|CoreData` |
| `magpie-security-reviewer` | `Keychain|Auth|Login|Token|Secret|Credential|URLSession|WebSocket|OpenURL|onOpenURL|DeepLink|UniversalLink|WKWebView|\.entitlements$|Info[A-Za-z-]*\.plist$` |

## Architecture

<Replace this section with the real thing: the entry chain, the data layer,
auth, the external services, the background work. Cite real paths and
symbols. Record decisions with their date and the plan that made them, and
record what was tried and reverted — that is the expensive half.>

## Conventions

The project's own non-negotiables. Each is enforced by a preflight check, a
verifier grep or a domain reviewer; a plan that breaks one is a plan that will
not pass. The planner reads these before writing, the implementer before
coding.

1. **No `Double` near money.** Amounts arrive as strings and go through one
   money module to `Decimal`. A `Double(` in the client is the same bug the
   web preflight greps for as `parseFloat`; the only sanctioned exception is
   chart geometry, in one named file. *(preflight BLOCK, verifier grep, CI)*
2. **Every reachable privacy gate is declared.** A camera, microphone,
   speech, photo or location API the app can reach has its
   `NS…UsageDescription` in **both** app Info.plists, with the same text.
   An undeclared gate does not deny — it terminates the process with no
   error. *(preflight BLOCK, guard script, CI)*
3. **No ATS exception in a shipping plist.** Cleartext localhost lives in the
   `-Debug` twin only. *(preflight BLOCK, CI)*
4. **Debug and Release entitlements match.** The one key allowed to differ
   is `aps-environment` (`development` / `production`), and it is optional:
   an app with no push carries it in neither file, which is consistent. Once
   either file claims it, both must, each with its own value. A capability
   added to one and not the other ships a Release build quietly missing it.
   *(preflight BLOCK, guard script, CI)*
5. **Persisted shapes decode tolerantly.** A new key on anything stored in
   UserDefaults, the keychain, a file or a shared container has a default on
   read; synthesized `Decodable` throws on a missing key even with a default.
   *(preflight WARN, app reviewer)*
6. **Background work is registered.** A new `BGTaskScheduler` identifier is in
   `BGTaskSchedulerPermittedIdentifiers`; a background mode is in
   `UIBackgroundModes`. *(preflight BLOCK)*
7. **Clock times print both digits.** `.minute(.twoDigits)`, never
   `.minute()` — "10:0" beside money is a wrong number. *(verifier grep, CI)*
8. **Never commit or push** unless explicitly asked. A run inside its card
   worktree commits to that card's own branch; that is asked for.


## What the tests cannot see

The suite is hermetic. Green proves nothing about these surfaces, which is why
the domain reviewers and the audit skill exist:

- **The distribution build.** Simulator tests run a Debug build with the
  Debug entitlements (and the development APNs entitlement, when the app
  declares push) and the Debug plist. Only the exported `.ipa`
  says which entitlements shipped — the TestFlight workflow reads them back
  from the archive for exactly this reason.
- **The device.** Push delivery, background refresh timing, the keyboard's
  dictation key, the home indicator, a real keychain group shared with an
  extension.
- **A privacy prompt.** The simulator surfaces a missing usage string as a
  crash with no message; nothing in a unit test opens the camera.
- **A file written by the previous build.** Tests decode fixtures the current
  code wrote; a user upgrades from last month's shape.
- **The extension boundary.** A widget reads the keychain through its own
  access group; a mismatch renders "sign in" beside a signed-in app with no
  error anywhere.


## Interview branches

`/buildidea` asks at most three questions from `.claude/skills/buildidea/templates/questions.md`.
Branches that the architecture above already settles should be answered from
this file rather than asked.
<!-- END DARK ARMY PACK -->

# Project context — magpie

Ground truth for every agent in `.claude/agents/`. Read this first, before
exploring the tree. If something here contradicts the code, the code wins —
say so in your report rather than silently working around it.

Three sections here are read by machinery, not only by people, so keep their
shape: the **Identity** table (gates), the **Reviewers** table (which domain
reviewer fires on which paths) and the **Conventions** list (what the
preflight, the verifier and the reviewers enforce).

This file is project-owned.

## Identity

| Field | Value |
|---|---|
| `src_dir` | `magpie/` |
| Framework | stdlib-only Python 3.9 pipeline (`magpie/`, run as `bin/magpie`) on macOS; a SwiftUI menu-bar app under `app/` arrives in step 09 |
| Package manager | none: system Python 3.9, stdlib only; free local tools via Homebrew (`scripts/bootstrap.sh`, step 02) |
| `pipeline_test_gate` | `python3 -m unittest discover -s tests -t .` |
| `app_build_gate` | `swift build --package-path app` |
| `app_test_gate` | `swift test --package-path app` |
| `analytics_gate` | `python3 .claude/skills/analytics/analytics_check.py` |
| Plans | `goals/<goal>/plans/NN-<slug>.md` for goal steps, else `plans/<YYYY-MM-DD>-<slug>.md` |
| Scout reports | `scout/<YYYY-MM-DD>-<slug>/report.md` |
| Manual checks | `manual-check/<YYYY-MM-DD>-<slug>/check.md` |
| Taste canvas | `taste/<slug>/index.html` (committed; `source.*` git-ignored) |
| Security audits | `security-audit/run-<N>/` (git-ignored) |
| Reference docs | `docs/pipeline-contract.md`, `goals/2026-12-19-magpie-foundation/charter.md`, `goals/2026-12-19-magpie-foundation/route-brief.md` |

**Every gate must pass before any handoff.** Run them in the order listed —
the fast ones fail first. Agents read the commands from this table; none of
them hardcodes one.

## Reviewers

One row per domain reviewer. `/buildidea` Phase 6.8 greps the changed-file list
against each regex and spawns every reviewer that matches; `/review --deep`
hands the diff to the first one. The regex is a floor — a reviewer is also
spawned on judgment when the diff touches its domain through other files.

| Agent | Fires when a changed path matches |
|---|---|
| `magpie-app-reviewer` | `^app/|Package\.(swift|resolved)$|\.entitlements$|Info[A-Za-z-]*\.plist$|MenuBarExtra|LaunchAgent` |
| `magpie-integration-reviewer` | `^bin/|^scripts/|^\.github/workflows/|^magpie/(cli|ingest|progress|settings|kb)\.py$|^docs/(context|pipeline-contract)\.md$|^analytics/` |
| `magpie-security-reviewer` | `^magpie/(claude|tools|analytics|settings)\.py$|[Cc]ookie|[Bb]rowser|ytdlp|yt_dlp|youtube|fetch|download|Secret|Token|Keychain|\.entitlements$` |

## Architecture

Entry chain: `bin/magpie` → `magpie/__main__.py` → `magpie.cli.main` →
`magpie.ingest.run_ingest` (an ingester registry, `register(kind, fn)`; later
steps plug in the article and video ingesters) → `magpie.progress.Emitter`
(JSON Lines on stdout in `--json` mode, human lines otherwise).

- `magpie.settings`: tolerant settings file, `MAGPIE_SETTINGS` overrides.
- `magpie.kb`: the note writer (five fixed topics, exclusive create, never
  overwrites). The default knowledge base is `~/Magpie/Knowledge`, outside the
  repo.
- `magpie.tools`: the only module that imports `subprocess`; `magpie.claude`
  (the `claude -p` seam) runs through it.
- `magpie.toolpath`: the only way to locate an external tool (`find_tool`
  looks on PATH, then the Homebrew and user folders, so it works from the menu
  bar). `scripts/bootstrap.sh` installs the tools; `magpie.doctor` checks them;
  `magpie.ytdlp_update` is the weekly yt-dlp update. Decisions of 2026-12-19
  (plan `goals/2026-12-19-magpie-foundation/plans/02-tools.md`): trafilatura via
  Homebrew, not pipx; the bgutil plugin as the release zip in
  `~/.config/yt-dlp/plugins/`, not pip (a `brew upgrade` wipes pip installs);
  the provider in script mode under Deno, cloned at the plugin's tag into
  `~/Library/Application Support/Magpie/tools/`; the pinned version
  `BGUTIL_VERSION` lives in `scripts/bootstrap.sh` and `magpie/toolpath.py`.
- Article pipeline (plan `goals/2026-12-19-magpie-foundation/plans/03-article.md`,
  2026-12-19): `magpie.article.ingest_article` (registered for `article`) runs
  `magpie.fetch` (the only module allowed to touch the network: http(s) only,
  address guard re-checked on every redirect hop, 5 MB cap, 20 s per read and 60 s for the whole page, verified
  TLS, `/usr/bin/curl` hop-by-hop fallback on a cert-chain failure, never
  unverified) then `magpie.extract` (trafilatura via `find_tool`, stdlib
  fallback), then `magpie.understand` (mission + `prompts/understand.md`, Claude
  with no tools and an empty cwd, JSON validated and repaired in code, one
  retry, `MAX_CLAUDE_CHARS` truncation) and files through `magpie.kb`.
- `magpie.youtube` (2026-12-19, plan
  `goals/2026-12-19-magpie-foundation/plans/05-youtube-download.md`): downloads
  one video through yt-dlp with `--cookies-from-browser <settings.browser>`
  (never a cookie file). Seams: `runner` (default `tools.quiet_runner`),
  `locate`, `updater`, and injectable clocks; tests use
  `tests/fakes/fake_ytdlp.py`. Concurrency is `fcntl.flock` slot files plus a
  start-gap file in `<settings folder>/locks`. yt-dlp writes into a fresh 0700
  `.work-<id>-<random>` folder per run (Magpie's own stale ones, older than a slot wait plus two runs, are swept); its raw info JSON is never kept, only an allow-listed
  `<id>.info.json`. On a refusal it falls back to captions + description. The
  hidden `magpie fetch-video` command exercises it.
- Knowledge base shape (plan `goals/2026-12-19-magpie-foundation/plans/04-kb-shape.md`,
  2026-12-19, slug `kb-shape`): `magpie.topics` is the one list of the five
  topics; `magpie.kb_index` rebuilds `index.md`, `topics/<topic>.md` and each
  note's topics block from the notes' front matter (plain code, no AI, no
  network), under an `fcntl` lock, after every filed note (`run_ingest`) and on
  `magpie reindex`; `magpie.search` is plain word matching (`magpie search`);
  `magpie open` opens the folder in Finder. Decision: the generated part of
  every page sits between `<!-- magpie:generated:start` and
  `<!-- magpie:generated:end` marker lines (`magpie:topics` in notes); only that
  block is rewritten, text above and below is the person's, and a page with
  broken markers is left alone with a `markers_broken` warning. Summaries come
  from front-matter `summary`, else the first `## Summary` line (200 chars).
- `magpie.analytics`: local-only `track()` to a JSON Lines file.
- `magpie/prompts/mission.md`: the charter's mission and the five topics.
- Mac menu-bar app (`app/`, plan `menubar-shell`, 2026-12-19): entry chain
  `MagpieApp` (SwiftUI `MenuBarExtra`, `.window` style) → `PopoverView` →
  `JobsStore` → `ProcessPipelineRunner` → `bin/magpie ingest <input> --json`.
  The seam is the `MagpieCore` library (no AppKit): `JSONLinesParser` and
  `PipelineEvent` read the stream, `Job` is the pure reducer (the result line is
  authoritative; no result becomes `noResult`, `badUsage` or `crashed`),
  `InputClassifier` decides what the clipboard may prefill, `PipelineLocator`
  finds the command (`MAGPIE_BIN`, `pipelineCommand` default, the bundle's
  `MagpiePipelinePath`, then the repo's `bin/magpie`) and extends `PATH` with the
  Homebrew and `~/.local/bin` folders. Jobs run serially. History: the last 10
  jobs in `~/Library/Application Support/Magpie/app-history.json`
  (`MAGPIE_APP_HISTORY`), shape `{"schema":1,"jobs":[...]}`, decoded tolerantly;
  a job loaded mid-run becomes `interrupted`. Analytics: `Analytics.track` writes
  `analytics/app-events.jsonl` locally, never the network. Decision 2026-12-19
  (`menubar-shell`): the app is **not sandboxed** and has no entitlements file,
  because it must run `python3`, `claude`, `yt-dlp` and `ffmpeg`, read the
  browser's cookies through yt-dlp and write `~/Magpie/Knowledge`; it is
  ad-hoc signed and never distributed. `scripts/build-app.sh` builds
  `build/Magpie.app` (`LSUIElement`, no Dock icon).

The contract is `docs/pipeline-contract.md`.

Decisions, all 2026-12-19:

- Local-only analytics; nothing is sent anywhere (route brief).
- Stdlib-only Python plus a separate Swift package for the app (route brief,
  progress.md).
- The knowledge base lives outside the repo (route brief).
- Browser default `chrome` for the YouTube sign-in (progress.md).
- The Claude child process has `ANTHROPIC_API_KEY` stripped from its
  environment, so the CLI always uses the Mac's own sign-in (plan
  `goals/2026-12-19-magpie-foundation/plans/01-foundation.md`).
- The five iOS build, test and guard gates and the two iOS workflows were
  removed; the iOS guard scripts under `scripts/` and the iOS preflight profile
  stay on disk, dormant, and nothing runs them (same plan).

## Conventions

The project's own non-negotiables. Each is enforced by a preflight check, a
verifier grep or a domain reviewer; a plan that breaks one is a plan that will
not pass. The planner reads these before writing, the implementer before
coding.

1. **Stdlib-only Python 3.9 pipeline.** Every module in `magpie/` starts with
   `from __future__ import annotations`, imports only the standard library and
   `magpie.*`, and parses with `ast.parse(..., feature_version=(3, 9))`.
   *(tests/test_hermetic.py, verifier)*
2. **Tools are faked subprocess seams.** Only `magpie/tools.py` imports
   `subprocess`; claude, yt-dlp, ffmpeg, mw, the extractor and curl run through
   it; no test runs a real tool, the network, the real `~/Magpie` folder or the
   real claude CLI. *(tests/test_hermetic.py, verifier grep)*
3. **Nothing leaves the Mac.** No module in `magpie/` except `magpie/fetch.py`
   (the single guarded page fetch) imports `urllib.request`, `http.client`,
   `socket`, `ssl` or `smtplib`; other network happens only inside the
   named local tools; nothing is uploaded or posted; MacWhisper cloud engines
   are never selected; Claude runs only as the Mac's CLI, never with an API key
   or the SDK. *(test_hermetic, security reviewer)*
4. **Cookies are never stored.** yt-dlp reads the session with
   `--cookies-from-browser <browser>` only; never a cookie file, and never a
   cookie in a file, note, log, analytics event or test fixture. *(security
   reviewer, verifier grep)*
5. **Local analytics only.** Every event goes through `magpie/analytics.py`
   `track()` to a local JSONL file; safe props only; `analytics/events.md`
   lists every event. *(analytics_gate)*
6. **Settings and stored shapes decode tolerantly.** Every settings key has a
   default on read, unknown keys survive a save, a broken file means defaults
   and never a crash or a rewrite on read; a note in the KB is never
   overwritten. *(tests/test_settings.py, tests/test_kb.py, integration
   reviewer)*
7. **Claude only understands.** Code fetches, downloads, transcribes, cuts
   frames, writes files and links; Claude returns the understanding as JSON
   with topics from the fixed list. *(planner, verifier)*
8. **The film goes in first.** Until step 08 has run, real smoke runs use a
   `--kb` inside a `build` scratch folder, never `~/Magpie/Knowledge`.
   *(verifier)*
9. **Never commit or push** unless asked; a card worktree commits to its own
   branch. *(everyone)*

## What the tests cannot see

The suite is hermetic. Green proves nothing about these surfaces, which is why
the domain reviewers and the audit skill exist:

- The real claude CLI's JSON shape and sign-in state.
- Real tool versions (yt-dlp against YouTube) and YouTube refusing a download.
- MacWhisper's model list changing.
- The real knowledge-base folder written by an older build.
- The menu-bar icon on a real screen, and the bare `PATH` a Finder-launched app
  gets (`swift test` and `swift run` inherit the terminal's).

## Interview branches

`/buildidea` asks at most three questions from `.claude/skills/buildidea/templates/questions.md`.
Branches that the architecture above already settles should be answered from
this file rather than asked.
