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
| Framework | stdlib-only Python 3.9 pipeline (`magpie/`, run as `bin/magpie`) on macOS, and the SwiftUI menu-bar app under `app/` |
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
| `magpie-integration-reviewer` | `^bin/|^scripts/|^\.github/workflows/|^magpie/(cli|ingest|progress|settings|kb|bases)\.py$|^docs/(context|pipeline-contract)\.md$|^analytics/` |
| `magpie-security-reviewer` | `^magpie/(claude|tools|analytics|settings|ask)\.py$|[Cc]ookie|[Bb]rowser|ytdlp|yt_dlp|youtube|fetch|download|Secret|Token|Keychain|\.entitlements$` |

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
  Links are scrubbed by `magpie.links.scrub_url` (secret query parameters, userinfo, credential
  fragment parameters, tracking tags) before anything is persisted: the page is fetched through the
  original link, the note's `source` and `Link:` details carry the tidied one, `kb.render_note`
  scrubs again as a backstop and `kb_db.source_key` scrubs before comparing.
  Audio on an article page (2026-12-20, direct request): `magpie.page_audio` finds the page's
  own audio (`og:audio`, else the first `<audio>`), `fetch.fetch_media` downloads it under the
  same guard (600 MB, 30 min), and the video path's `transcribe` writes it down with the local
  model (ffmpeg's input guard is `media_input.audio_guard_args()`); the transcript joins the
  text Claude reads and the source text file. Failure never fails the article
  (`audio_not_transcribed`). Contract: `docs/pipeline-contract.md`, "Audio on an article page".
- `magpie.youtube` (2026-12-19, plan
  `goals/2026-12-19-magpie-foundation/plans/05-youtube-download.md`): downloads
  one video through yt-dlp in Dark Army's scouting reader's order (2026-12-19): signed
  out first; a caption request refused with YouTube's 429 fetches the video alone
  (`captions_refused`); a bot check, sign-in wall, PO-token or 429 refusal tries again
  with `--cookies-from-browser <settings.browser>` (never a cookie file); then captions
  only. Signed-out first because macOS may refuse Magpie the browser's data folder, and
  a cookies-first run then died before YouTube was asked. Seams: `runner` (default `tools.quiet_runner`),
  `locate`, `updater`, and injectable clocks; tests use
  `tests/fakes/fake_ytdlp.py`. Concurrency is `fcntl.flock` slot files plus a
  start-gap file in `<settings folder>/locks`. yt-dlp writes into a fresh 0700
  `.work-<id>-<random>` folder per run (Magpie's own stale ones, older than a slot wait plus two runs, are swept); its raw info JSON is never kept, only an allow-listed
  `<id>.info.json`. When YouTube refuses only the captions (a subtitle 429) it fetches the
  video again without them; on any other refusal it falls back to captions + description. The
  hidden `magpie fetch-video` command exercises it.
- Video pipeline (plan `goals/2026-12-19-magpie-foundation/plans/06-video-local.md`,
  2026-12-19): `magpie.video.ingest_video` (registered for `video` through
  `ingest_source`; a link is still `not_implemented` until step 07) runs ffprobe,
  `magpie.transcribe` (ffmpeg pulls 16 kHz mono WAV; `mw transcribe --model <m>
  --format srt`, never `--persist`; only the engines in `LOCAL_ENGINES` are
  allowed and the check runs before any audio work) and `magpie.frames` (one
  ffmpeg pass: `SCENE_THRESHOLD` 0.1 with a one-second gap, `mpdecimate`, a backup
  picture every `FLOOR_SECONDS` 3, 1568 px, a cap that grows with the video
  (`frame_cap`: 20 a minute, 120 to 2,400; backup pictures thinned first),
  pictures paired with `showinfo` times, a count mismatch is `frames_failed`).
  `understand.read_slides` reads every picture on the Mac with Apple Vision
  through `magpie.slide_ocr` (a Swift helper, `magpie/ocr/ocr_frames.swift`,
  compiled on first use into `<settings folder>/tools/slide-ocr-<key>/`; plan
  `plans/2026-12-20-on-device-slide-ocr.md`), and code builds the record (chrome
  removed, column order, title, repeats collapsed); the final note call gets that
  record and may Read at most `LOOK_FRAMES` 48 diagram-like or text-poor pictures;
  code supplies times. Only when the helper is unavailable does Claude
  (`--tools Read --add-dir <frames>`) read the slides, 30 per call; when no record
  could be made at all, the final call (and the baseline call) Read at most 48
  pictures itself. The record is kept on the transcript page under `## On screen`.
  Transcripts over 60,000 characters are summarised in 40,000-character pieces
  (at most 8). Decisions: ffmpeg 9 removed `-vsync`, so the pass uses
  `-fps_mode vfr`; the work folder (`magpie-video-*` in `$TMPDIR`) is removed in a
  `finally`; every kept frame, full size (shown in the note's `## Every frame`
  timeline), and `<stem>.transcript.md` live beside the note and `kb_index.list_notes` skips the
  transcript. Reasons reuse `unsupported_input` and `not_found` for the plan's
  `unsupported_file` and `file_not_found`. Decision 2026-12-19 (`refuse-playlist-video-formats`): `magpie.media_input` is the one list of demuxers ffmpeg and ffprobe may open (`mov`, `matroska`); every call passes it as `-format_whitelist`, and `frames.probe` refuses anything else as `unsupported_video_format` before any decode.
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
- YouTube link ingest (plan `goals/2026-12-19-magpie-foundation/plans/07-youtube-ingest.md`,
  2026-12-19): `magpie.youtube_ingest.ingest_youtube` (reached from `video.ingest_source`
  for a YouTube host) cleans the link to `watch?v=<id>`, answers a repeat id from the
  front-matter `youtube_id` before any download (`kb.find_note_by_youtube_id`; a per-id
  lock file makes two simultaneous runs file once), downloads through `magpie.youtube`
  (which already does the weekly update; a failed update is a warning), and calls
  `video.ingest_video` with the info JSON as metadata, captions as context after the
  transcript, and `extra_front_matter` (`youtube_id, channel, duration, duration_seconds,
  upload_date, video_read`). A refused video files nothing (2026-12-20): the run
  fails `download_rate_limited` (YouTube's 429) or `download_refused`, with the plain reason
  and "paste the link again later"; a description-only note read as a real one. The item's own details (title, author or channel, date, site, duration) reach Claude between `<<<ITEM_DETAILS_START>>>`/`<<<ITEM_DETAILS_END>>>` through `understand.details_block`, explained as untrusted, in all three prompt builders; chapters and tags never enter a note prompt. Work happens in a `magpie-yt-*` folder removed in a `finally`. A
  repeat is reported, never re-filed (no `--refresh`). Tests fake the seams through
  `youtube_ingest.SEAMS`.
- Baseline role (plan `goals/2026-12-19-magpie-foundation/plans/08-baseline.md`,
  2026-12-19): `magpie.baseline.run_baseline` (reached from `ingest.run_ingest` for
  `--role baseline`, local video files only) reuses `video.ingest_video` through its
  `on_prepared` hook (one transcription), asks Claude once with
  `prompts/baseline.md` for strict JSON, validates every claim's evidence in code, and
  writes `<kb_dir>/baseline.md`. An existing page is refused unless `--force`, which
  keeps a dated copy in `<kb_dir>/.backups/` first.
- Richer notes (plan `goals/2026-12-19-kb-upscale/plans/11-richer-notes.md`, 2026-12-19):
  the one Claude call that already reads an item also returns `summary_line`, `vendors`,
  `models`, `tools`, `tags` and, when `<kb>/baseline.md` exists, `baseline_relation` +
  `baseline_note`. `magpie.entities` (pure helpers) cleans and canonicalises them against the
  spellings already in the knowledge base; `understand._validate` repairs them and never fails
  on them. Notes emit the keys only when non-empty (a note without them renders as before),
  gain the optional `## Against where we are today` section, and an article keeps its full text
  in `notes/<stem>.source.md` (written first, so a note never links to a missing file;
  `kb_index.list_notes` skips it like the transcript). Notes filed earlier keep their shape and
  are not backfilled.
- Search index (plan `goals/2026-12-19-kb-upscale/plans/12-kb-index.md`, 2026-12-19):
  `magpie.kb_db` keeps a derived SQLite FTS5 index outside the knowledge base
  (`~/Library/Application Support/Magpie/index/<sha1 of kb path>.sqlite`, `MAGPIE_INDEX_DIR`
  overrides, tests always set it), refreshed from file sizes and times before each query;
  `magpie.textfold` is the one folding rule (`ł` is folded in code, FTS5 does not); search is
  strict then loose (prefix) and falls back to the step 04 scan (`search.find`, `backend`
  `fts|scan`, `MAGPIE_FORCE_SCAN=1`). `magpie.related` scores shared facts; `kb_index.rebuild`
  writes `entities/` pages, `entities.md` and a `magpie:related` block per note, and warns
  `search_index_not_updated` when the index is unusable. Commands: `search` (filters), `related`,
  `list`, `facets`, `reindex --full`. Schema 2 carries each note's channel and duration; an
  index of another version is replaced and rebuilt from the notes.
- Ask and digest (plan `goals/2026-12-19-kb-upscale/plans/13-ask.md`, 2026-12-19): `magpie ask`
  and `magpie digest` (`magpie.ask`) pick notes and passages with step 12's index (plain code, the scan
  as fallback), number them, and send one prompt to the Mac's Claude with no tools, no folder and an
  empty working folder; the reply is strict JSON whose source numbers are checked against the numbers
  issued, then code writes the links. `--save` files a page under `answers/`, which is never a source.
  Stopwords (English and Polish) are in `magpie.stopwords`.
- `magpie.analytics`: local-only `track()` to a JSON Lines file.
- `magpie/prompts/mission.md`: the charter's mission and the five topics (AI Corporate's).
- Knowledge bases (plan `plans/2026-12-19-topic-knowledge-bases.md`, 2026-12-19): `magpie.bases`
  is the one owner of the settings keys `knowledge_bases` and `current_kb` (outside `DEFAULTS`, so
  an older build keeps them and `settings set` refuses them); writes go through
  `settings.update_raw`, reads never write. "AI Corporate" (id `ai-corporate`) is virtual: its
  folder is always `kb_dir`, its purpose `prompts/mission.md`, its topics `topics.TOPICS`; an entry
  with its id only renames it. `magpie.topics.Profile` (id, name, mission, topics, about) is what a
  knowledge base reads with; `topics.use()` sets the active one once per command (`cli._resolve`,
  restored when `cli.main` returns), and every reader (`kb.Note`, `kb_index`, `kb_db`, `understand`,
  `baseline`, `youtube_ingest`, `ask`, `terminal`, facets) asks `topics.active()`. An added base's
  mission is built by `topics.build_mission`; AI Corporate's prompts are pinned byte for byte by
  `tests/fixtures/prompts/ai-corporate-*.txt`, and the AI-stack-only phrases sit behind
  `@@WHY_FOCUS@@` / `@@COUNT@@`. `--base NAME_OR_ID` on the ten knowledge-base commands, `--kb DIR`
  still a raw folder; `magpie kb list|add|rename|edit|remove|use`; `remove` only unlists. The
  search index and the terminal workspace are per knowledge base. In the app, `KnowledgeBaseList`
  (from `kb list --json`) lives on `JobsStore.bases`; a queued `Job` carries `kbId` (passed as
  `--base`); the popover header's menu, Settings' "Knowledge bases" section
  (`KnowledgeBaseSheet`) and the Library toolbar picker all switch the one current base through
  `magpie kb use`, and `LibraryStore.configure(base:)` names it on every command.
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
  `build/Magpie.app` (`LSUIElement`, no Dock icon). `--install` also puts it in `/Applications` through
  `scripts/install-app.sh`. Right-clicking the menu-bar icon opens a menu with
  "Rebuild & Restart" (`RebuildController`, plan `RebuildPlan` in `MagpieCore`): it runs
  `build-app.sh` from the bundle's `MagpieRepoPath` (log `~/Library/Logs/Magpie/rebuild.log`),
  and on success starts `install-app.sh --wait-pid` and quits; the helper swaps the bundle in
  and reopens it. A failed build leaves the running copy and shows an alert.
  Step 10 (`menubar-progress`): `JobQueue` (pure scheduler: `max_parallel` from the
  pipeline's settings, oldest waiting job starts first, effects `start/terminate/notify/openNote`)
  is driven by `JobsStore`, which also owns the `Notifier` (the real one,
  `UserNotificationNotifier`, only when the app has a bundle id) and the note opener. Cancel
  and quit call `ProcessTree` (`kill(-pid)`; `magpie ingest --json` leads its own process
  group, set in `magpie/__main__.py`, and turns SIGTERM into the `cancelled` result).
  `PipelineCommand` runs `settings get --json`, `settings set` and `doctor` off the main
  actor; the app never opens the settings file. Settings and Doctor are `Window` scenes.
  "Ask in Terminal" (⌘T in the popover) runs `magpie terminal` (`magpie.terminal`, 2026-12-19):
  it rewrites a small workspace at `<settings folder>/terminal` (a `CLAUDE.md` and the
  `magpie-kb` skill, which searches through `bin/magpie search --json` and reads `index.md`,
  topic pages, notes and transcripts, and `.claude/settings.json` naming the knowledge base in
  `permissions.additionalDirectories`), writes `open-claude.command` and opens it with
  `open -a Terminal`. The script starts `claude --permission-mode auto` with
  `ANTHROPIC_API_KEY` unset. Never `--add-dir <kb>`: Claude Code asks whether to trust an
  `--add-dir` folder on every launch, while the workspace's trust, which covers the folders its
  settings add, is remembered after the first Yes. Nothing is written into the knowledge base except the index a
  first run builds.
  Liquid Glass popover (2026-12-19, design C of the Dark Army canvas "Magpie — Liquid
  Glass proposals"): on macOS 26+ the panel is `glassEffect(.regular.tint(accent))`
  through `magpieGlass` in `Signal.swift`; older systems keep the opaque Signal canvas.
  Nothing inside is glass of its own (no glass on glass): a dashed drop area (links and
  video files can be dropped, `input_dropped`), a running job drawn as `StageCard` with
  the steps from `MagpieCore.stageSteps` (video: Fetch, Transcribe, Frames, Understand,
  File; article: Fetch, Read, Understand, File), and a footer of capsule buttons.
  Library window (plan `goals/2026-12-19-kb-upscale/plans/14-library-window.md`, 2026-12-19,
  slug `library-window`): `Window("Magpie Library", id: "library")`, opened from the popover's
  "Library..." chip (⌘L; the old Library chip is now "Folder", ⌘K). `LibraryStore` (MagpieCore, no
  AppKit) drives three columns (filters, notes, note + related) and an Ask tab entirely through
  `bin/magpie search|list|facets|related|ask|digest --json`, run by `ProcessLibraryRunner` in
  its own process group (`posix_spawn`, cancelling the task stops the child and Claude with it;
  15 s for quick commands, 330 s for ask and digest). Search runs 250 ms after typing stops and
  only the latest generation lands; a question runs only on Return, one at a time. No web view:
  `NoteDocument` turns a note's text into blocks drawn as native text; `LinkRouter` lets only
  http(s) out to the browser and relative links that stay inside the knowledge base. The window
  reads note files itself (at most 2 MB). Models decode tolerantly. Thirteen `library_*` events,
  local only, never a query, question, title, channel, path or address. Rows show a video or article
  icon, a video's length and channel (an article's site) and a stand-in line when there is no
  summary; each filter section shows its 8 most common values with a "Show N more" button; several
  values of one filter can be ticked (any matches, filters narrow together; saved as a plain string
  when one, an array when several); a sort menu (newest, oldest, longest, title) is remembered in
  `librarySort` (plan `library-richer-list-rows-shorter-filters`). Reading aids (plan `library-reading-conveniences`): ⌘F focuses search, `SearchHighlight` marks the listing's words in rows and the reader, `NoteImages` + `FrameViewer` enlarge a frame with previous/next, `LinkRouter.transcriptPath` gates the Transcript button.
  The window is always dark on Signal
  (the panel's colours and type, `DarkWindowAppearance` for the title bar); a note opens under a header
  card (`NoteHeader`, derived from its text: title, kind, channel, duration, topic chips, summary) with an
  "Open source" button, and the source opens through `LibraryStore.openSource`.
  Ask history (plan `library-ask-clear-and-history`, 2026-12-19): answered questions and digests are kept, newest first, at most 200, in `~/Library/Application Support/Magpie/ask-history.json` (`MAGPIE_ASK_HISTORY`), shape `{"schema":1,"entries":[...]}`, 0600, decoded per entry with unknown keys kept on save; `AskHistory` in MagpieCore.
  Inbox (plan `dark-army:plans/2026-12-19-magpie-on-the-phone.md`, 2026-12-19): links from
  outside the popover (Dark Army's phone) arrive through `magpie enqueue` (`magpie.inbox`), which
  writes one `0600` JSON file per link into `<settings folder>/inbox` (`MAGPIE_INBOX`). The app's
  `InboxWatcher` (started in `AppDelegate`, a 2 s `Timer`) reads it through `InboxIntake`
  (MagpieCore, pure) and feeds each link to `JobsStore.enqueueExternal`, the popover's own path
  minus the draft, then deletes the file. Decision: a folder owned by Magpie rather than a URL
  scheme, so a link sent while the app is closed is kept, and the caller never writes Magpie's
  files itself. Contract: `docs/pipeline-contract.md`, "Inbox (links from outside)".

- Archive (plan `library-archive-duplicate-note`, 2026-12-19): `magpie.archive` moves one note and its family
  (`kb.note_family`: transcript, source page, any `<stem>.<x>` sidecar, the `-frames` folder) into
  `<kb>/archive/<stem>/`, a per-note folder so the relative links keep working. `os.rename` only, never a copy or a
  delete; a failed move is put back; the manifest `.magpie-archive.json` is written last. Every reader reads flat
  `notes/*.md`, so the archive is excluded from list, search, related and ask without a filter (`ask._allowed`
  also refuses `archive`). `magpie archive` reindexes afterwards; the Library's duplicate row asks first.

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
- Every `claude -p` child gets `--setting-sources "" --restricted` from the one `ISOLATION_FLAGS`
  constant in `magpie/claude.py` and always starts in an empty temporary folder (made there when the
  caller gave none), so the person's user, project and local settings, allow rules and hooks never
  reach a child reading untrusted text, and Read stays inside that folder and the `--add-dir`
  folders (plans `claude-child-setting-isolation`, `plans/2026-12-19-lock-down-claude-call.md`).
  Not `--bare`: it skips the keychain sign-in. Residual: plugins are still listed, but no hook
  runs. Ask in Terminal is unchanged on purpose.
- The iOS build, test and guard gates, the iOS guard scripts and their tests
  (`scripts/check-*.py`, `scripts/tests/`), the `ios.yml` and `testflight.yml`
  workflows, the iOS preflight profile and the `/app-audit` and `/release-ios`
  skills are retired (plan `plans/2026-12-19-retire-ios-guard-scripts.md`). Dark
  Army renders magpie from its own profile `magpie-mac`, kept in
  `docs/dark-army-profile/` and installed as `~/.dark-army/profiles/magpie-mac/`;
  under the old `ios` profile every sync put those files back.
- The iOS preflight profile was replaced on 2026-12-19 by
  `.claude/skills/buildidea/PREFLIGHT-mac-python.md` (checks M1-M13; BLOCK only
  where `tests/test_hermetic.py` would fail), plan
  `plans/2026-12-19-mac-python-preflight-profile.md`.
- Slide text is read on the Mac (2026-12-20, `on-device-slide-ocr`): ~60 Opus
  slide-reading calls for two talks used up the five-hour Claude limit; on 24 frames of
  that talk Vision OCR recalled 98% of the tokens Claude wrote. The Claude batch reader
  stays only as the fallback.

## Conventions

The project's own non-negotiables. Each is enforced by a preflight check, a
verifier grep or a domain reviewer; a plan that breaks one is a plan that will
not pass. The planner reads these before writing, the implementer before
coding.

1. **Stdlib-only Python 3.9 pipeline.** Every module in `magpie/` starts with
   `from __future__ import annotations`, imports only the standard library and
   `magpie.*`, and parses with `ast.parse(..., feature_version=(3, 9))`.
   *(tests/test_hermetic.py, preflight M2/M3, verifier)*
2. **Tools are faked subprocess seams.** Only `magpie/tools.py` imports
   `subprocess`; claude, yt-dlp, ffmpeg, mw, the extractor and curl run through
   it; no test runs a real tool, the network, the real `~/Magpie` folder or the
   real claude CLI. *(tests/test_hermetic.py, preflight M4, verifier grep)*
3. **Nothing leaves the Mac.** No module in `magpie/` except `magpie/fetch.py`
   (the single guarded page fetch) imports `urllib.request`, `http.client`,
   `socket`, `ssl` or `smtplib`; other network happens only inside the
   named local tools; nothing is uploaded or posted; MacWhisper cloud engines
   are never selected; Claude runs only as the Mac's CLI, never with an API key
   or the SDK. *(test_hermetic, preflight M5/M6/M8, security reviewer)*
4. **Cookies are never stored.** yt-dlp reads the session with
   `--cookies-from-browser <browser>` only; never a cookie file, and never a
   cookie in a file, note, log, analytics event or test fixture. *(preflight M7, security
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
- The Library window on a real screen (it comes forward, lays out readably, feels responsive).
- The menu-bar icon on a real screen, and the bare `PATH` a Finder-launched app
  gets (`swift test` and `swift run` inherit the terminal's).

## Interview branches

`/buildidea` asks at most three questions from `.claude/skills/buildidea/templates/questions.md`.
Branches that the architecture above already settles should be answered from
this file rather than asked.
