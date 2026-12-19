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
