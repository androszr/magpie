# Pipeline contract

The one-command contract between the pipeline (`magpie/`, run as `bin/magpie`)
and everything that calls it: the menu-bar app (step 09), a phone handing links
to the Mac later, and the tests. Changing a line here is a change to every
caller.

## Command

```
bin/magpie ingest SOURCE [--kb DIR | --base NAME_OR_ID] [--role {note,baseline}] [--force] [--json]
bin/magpie doctor [--json]
bin/magpie settings
bin/magpie settings get KEY
bin/magpie settings set KEY VALUE
bin/magpie kb list|add|rename|edit|remove|use ...   (see Knowledge bases)
bin/magpie enqueue [--json] [--source NAME] [--base NAME_OR_ID] [--] LINK
```

`SOURCE` is an article URL, a YouTube URL (`youtube.com`, `www.`, `m.`,
`music.`, `youtube-nocookie.com` or `youtu.be`) or a path to a local video (`.mp4 .mov .m4v .mkv
.webm`). Any other `http(s)` URL is an article. `--base` files into a listed knowledge
base and `--kb` into a raw folder (see Knowledge bases); neither means the current knowledge
base, which is AI Corporate (`kb_dir`) until another is chosen. `--role baseline` (a local video file only) writes the knowledge base's
"Where we are today" page; see Baseline role below.

## JSON Lines events

With `--json`, stdout carries nothing but one JSON object per line, flushed per
line. Diagnostics, warnings and tracebacks go to stderr, never stdout.

```
{"event": "progress", "stage": "fetching", "message": "..."}
{"event": "title", "title": "..."}
{"event": "result", "status": "ok", "note_path": "...", "title": "...", "kind": "article", "warnings": [], "error": null}
```

The `result` line is last and carries exactly the keys `event, status,
note_path, title, kind, warnings, error`.

A `title` line (optional, at most one per source, one line of at most 300
characters) names the item while it is still running, so the app can show it
beside the link; the result's `title` stays authoritative. In human mode it is
`[title] ...` on stderr. A reader ignores an event it does not know.

## Stages

`queued`, `updating_tools`, `fetching`, `extracting`, `downloading`,
`transcribing`, `cutting_frames`, `understanding`, `filing`, `done`. A stage
outside this list is a programming error.

## Result line

`status` is `ok` or `failed`. `error` is `null` exactly when `status` is `ok`,
otherwise one of the error reasons below. `kind` is `article`, `video` or
`null` when the input could not be classified.

## Error reasons

`unknown_base`: `--base` named no listed knowledge base (also a queued job whose knowledge
base was unlisted while it waited). `magpie ingest` writes the result line `status: "failed"`,
`error: "unknown_base"` and exits 1, filing nothing anywhere else.

`cancelled` (step 10): `magpie ingest` received SIGTERM. Under `--json` the result line is
`status: "failed"`, `error: "cancelled"`, exit 1, no note written, the work folder removed.
With `--json` the process leads its own process group so the app can signal the whole run.
Readers that do not know the reason treat it as a generic failure.

`not_implemented` (no ingester registered for the kind yet),
`unsupported_input`, `not_found`, `bad_url` (not a plain http(s) link, or a
link carrying a user name or password), `blocked_address` (the host resolves to
a loopback, private, link-local, multicast, reserved or unspecified address,
checked on every redirect hop), `http_error` (status 300 or above, or a
redirect without a target), `too_large` (page over 5,000,000 bytes),
`unsupported_content` (not `text/html` or `application/xhtml+xml`), `no_text`
(under 200 characters of readable text), `tool_missing`, `fetch_failed`
(timeout, DNS, connection, or more than 5 redirects), `extract_failed`,
`download_refused` (YouTube refused the video; nothing is filed), `download_rate_limited`
(YouTube said too many requests; nothing is filed, try again later), `not_a_youtube_video` (a playlist,
channel or malformed YouTube link), `nothing_to_read` (no longer sent since 2026-12-20; kept so
older job history still reads), `transcribe_failed`, `transcribe_model_not_local`,
`frames_failed`, `claude_failed`, `claude_limit` (Claude's usage or rate limit refused the call; retry after it
resets; slide reading stops at the first refusal),
`invalid_claude_output` (Claude's answer unreadable twice), `kb_write_failed`, `baseline_exists`, `baseline_invalid`, `baseline_needs_video`,
`internal` (an unexpected exception, or an ingester returning a result outside
this contract; the cause on stderr), `unknown_base` (above).

## Warnings

Result `warnings` are codes: `extractor_missing` and `extractor_failed` (the
article text came from the built-in fallback), `text_truncated`,
`claude_retried`, `topic_dropped` (a topic outside the knowledge base's own list was ignored),
`no_topics` (filed with none), `baseline_relation_dropped` (the assistant's relation to
"Where we are today" was not one of the five words, or no such page exists),
`enrichment_dropped` (the extra facts could not be read; the note is filed without
them), `source_text_not_saved` (an article's full text could not be written beside
the note; the note carries no link to it), `audio_not_transcribed` (an article page carried
its own audio but it was not transcribed; the note says why under Source details), plus the
yt-dlp ones under Tool update.

## Article reading limit

An article is read whole by Claude up to `MAX_CLAUDE_CHARS` (300,000
characters, `magpie/understand.py`). Beyond it the text is cut at the last
paragraph break before the limit, the warning `text_truncated` is added, a
progress message says so, and `## Source details` records "Read the first N of
M characters". Articles are fetched by `magpie/fetch.py` (the only module that
touches the network): verified TLS only, no cookies, no compression, 20 s
per read and 60 s for the whole page; where the system Python cannot build a certificate chain the same
request is retried hop by hop through `/usr/bin/curl`. Claude reads an article
with no tools and an empty working directory (`--tools ""`): the page is
untrusted text. Any `scheme://` link other than `http(s)` and `file` is
`bad_url`.

## Audio on an article page

A page that carries its own audio — a podcast episode on a newsletter post, an
`og:audio` tag or an `<audio>` element (`magpie/page_audio.py`, the first one found) —
is heard as well as read. After the text is extracted, still in the `extracting` stage
(progress messages say "downloading the audio" and "transcribing"), `fetch.fetch_media`
downloads the file under the page fetch's rules (http(s), every redirect hop's address
checked, verified TLS with the curl fallback, an `audio/*`, `video/*` or octet-stream
type, at most 600 MB and 30 minutes); ffmpeg opens it with `media_input.audio_guard_args()`
(local file, audio containers only) and `mw` transcribes it with the local model, exactly
as a video. The transcript follows the article text in what Claude reads, under one
heading, and is kept under `## Audio transcript` in the note's source text file; the
audio link itself is never stored. Any failure (no tools, a cloud model, a refused
download, no speech) files the article from its text alone with the warning
`audio_not_transcribed` and an `Audio:` line under Source details. A YouTube player
embedded on a page is not followed.

## Video ingest from a local file

`magpie ingest <file>` with `.mp4 .mov .m4v .mkv .webm` runs
`magpie.video.ingest_video(video_path, *, kb_dir, settings=None, metadata=None,
captions=None, description=None, role="note", progress=None, runner=None,
claude=None, locate=None, today=None) -> Result` (`kind` `video`). Stages:
`transcribing`, `cutting_frames`, `understanding`, `filing`, `done`.
Another existing file type is `unsupported_input`; a missing file is `not_found`.

- `transcribe_model_not_local`: the `transcribe_model` setting is not
  `<engine>:<model>` with a local engine (`whisperkit`, `parakeet`,
  `parakeet-pro`, `whispercpp`). Checked before any sound is extracted, so the
  voice is never handed to an online engine. `mw` always gets `--model`, and
  never `--persist`.
- `transcribe_failed`: sound extraction or `mw` failed and no captions were passed.
- `frames_failed`: ffmpeg failed, or the pictures written and the `pts_time`
  lines of `showinfo` did not match one to one.
- `unsupported_content`: ffprobe could not read the file as a video.
- `unsupported_video_format`: ffprobe reports a demuxer other than `mov` (mp4, mov,
  m4v) or `matroska` (mkv, webm), or refused one; playlists and file lists such as
  hls and concat are never opened (also an empty ffprobe answer where no allowed
  demuxer tried the file; a damaged mp4 or mkv stays `unsupported_content`). Checked before any sound or picture is read.
  Every ffmpeg and ffprobe call passes `-protocol_whitelist file -format_whitelist
  mov,matroska` (`magpie.media_input`).
- Also `tool_missing` (ffmpeg or ffprobe absent), `claude_failed`, `claude_limit`,
  `invalid_claude_output`, `kb_write_failed`.
- Warnings: `no_audio` (no sound track, frames only), `no_speech`,
  `transcript_from_captions`, `transcript_truncated` (more than 8 pieces of
  about 40,000 characters: only the first 8 are read), `visual_note_unknown_frame`,
  `no_visual_notes`, `slides_partly_read` (some pictures could not be read; their
  slides are missing from the record), `slides_truncated` (the slide record passed
  to the final call was over 200,000 characters: the last slides went by time only),
  `frames_thinned` (ffmpeg cut more pictures than the cap allows),
  `slides_read_by_claude` (the Mac could not read the slides itself, so Claude read the pictures).

Frames: ffmpeg scene detection on a small change (`gt(scene,0.1)`, at most one a
second), `mpdecimate` to drop a repeat of the same picture, and a backup picture
every 3 s, 1568 px wide. The cap grows with the video (`frame_cap`: twenty a minute,
never fewer than 120, never more than 2,400); over it the 3-second backup
pictures go first, slide changes last (first and last picture always kept). Every
kept picture is then read on the Mac by Apple's text recognition in one helper run
(`magpie/ocr/ocr_frames.swift`, compiled once with `xcrun swiftc -O` into `<settings
folder>/tools/slide-ocr-<first 16 hex of the source's sha256>/` and reused; accurate
level, Polish and English, no network, only the listed files). The helper prints one
JSON line per picture as it finishes, so a run cut short keeps what it read. It reads
the first picture alone (Vision warms up for up to minutes; requests made meanwhile
fail) and tries a failed picture once more. The pictures a run did not read (never
reached, or an error) get one more run of their own; if fewer than half of all pictures
are read after that, Claude reads the slides (below), otherwise the rest are
`missing`. The helper run's timeout is 600 s plus 2 s a picture, at most 5,400 s. Code
builds the record: lines under 0.4 confidence dropped; a line on more than 40% of the
pictures (a handle, a logo, a side menu), counting OCR variants of it (a leading `×`/`X`
dropped, then difflib ratio at least 0.85 with the same digits), is listed once at the
top and left out of every slide; the largest line in the top 30% is the title; the
other lines are read column by column, left column first; a picture with no words gets
no entry (`no text on screen`); a picture whose title and lines match the previous
entry's up to OCR slips (ratio at least 0.85 each, same line count, same digits) is not
repeated (`same as …`). No Claude call reads slides. The final note call gets that
record and may Read at most `LOOK_FRAMES` (48) pictures chosen as unread, then
diagram-like, then with little text, then with none (a run of such pictures by its
first); it names frames by file name, and code supplies each time. Only when the helper
cannot be built or run, or read fewer than half the pictures (no developer tools, a compile or run
failure, a timeout, unreadable output; `MAGPIE_SLIDE_OCR=off` turns it off) does Claude
read the slides as
before, in batches of 30 (`--tools Read --add-dir <frames>`, at most 80 batches per
video) beside the transcript lines of the same time, with the warning
`slides_read_by_claude`; when that also fails for every batch, the final call Reads at
most 48 pictures itself, backup pictures dropped first. A transcript up to 60,000 characters goes in one pass;
longer ones are summarised piece by piece first. The note gains `## What the
video shows`, front-matter `kind: video`, `duration`, `transcript`, every kept
frame full size in `notes/<stem>-frames/` (listed under `## Every frame`) and the page `notes/<stem>.transcript.md`
(never indexed as a note). That page ends with `## On screen`: one line per
picture, `[mm:ss] f_0001.jpg — <title>: <the slide's words>`; the record may start with
one `Shown on most pictures (left out below): …` line; it is written when
there is a transcript or a slide record. `captions` (SRT/VTT text or segments) is the
fallback when there is no sound or `mw` fails.

## YouTube link ingest (step 07)

`magpie ingest <YouTube URL>` runs `magpie.youtube_ingest.ingest_youtube`.
Stages: `queued`, `updating_tools`, `downloading`, then the local-video stages
(`transcribing`, `cutting_frames`, `understanding`, `filing`), `done`. The link is cleaned
to `https://www.youtube.com/watch?v=<id>` (share tokens, `list=`, `t=` are dropped;
`youtu.be`, `/shorts/`, `/live/`, `/embed/`, `m.`, `music.` and `youtube-nocookie.com` all
map to it) and only that address reaches yt-dlp.

- **De-duplication:** the 11-character video id is stored as front-matter `youtube_id`. A
  repeat of the same id (any share form) is answered before anything is downloaded: stages
  `queued`, `done`, `status` `ok`, the existing `note_path`, and a warning starting
  `Already in your knowledge base (filed <date>)` (plus `That note was written from
  captions only.` for a note an older build filed that way). Nothing is re-filed. A refused
  run files nothing, so pasting the link again later is a fresh attempt.
- **Front matter added (all additive, a reader treats a missing key as absent):**
  `youtube_id`, `channel`, `duration` (`M:SS` or `H:MM:SS`, else `unknown`),
  `duration_seconds` (omitted when unknown), `upload_date` (`YYYY-MM-DD`), `video_read`
  (`true` for every note filed since 2026-12-20; `false` only on captions-only notes older
  builds filed). `source` is the clean address.
  `## Source details` lists the channel, upload date, duration and the chapters.
- **Captions** reach Claude after the transcript, labelled as context only; the transcript
  stays the primary source.
- **Refused download (2026-12-20):** when the video itself does not arrive, nothing is filed,
  whatever captions or description came through: a note written from the description alone
  read as a real one. The result is `failed` / `download_rate_limited` for YouTube's 429,
  `tool_missing` when yt-dlp is absent, else `download_refused`, at stage `downloading`, and no
  Claude, `transcribing` or `cutting_frames` step runs. `warnings[0]` is the refusal's plain
  sentence followed by `Nothing was filed; paste the link again later for a full note.` (for
  `rate_limited`, `bot_check`, `po_token`, `network`, `busy`, `unknown`) or `Nothing was
  filed.` (the rest). The `captions_refused` warning, which says the voice was transcribed, is
  dropped from a refused run.
- **Hygiene:** downloads live in a `magpie-yt-*` folder in `$TMPDIR`, removed in a
  `finally` (a killed process can leave one; macOS clears `$TMPDIR`). Only the reason enum and
  its plain sentence leave `magpie.youtube`; yt-dlp's own text never reaches a note, a
  message, a warning or the log, and no sentence names a cookie.
- **Early title:** after the `updating_tools` line, one signed-out request to YouTube's
  oEmbed endpoint (`https://www.youtube.com/oembed?format=json&url=<clean address>`, through
  `magpie.fetch` with `application/json` accepted, 5 s reads, 64 KB) supplies the `title`
  line before the download. Any failure is silent; the title then comes from the download's
  info. A repeat looks nothing up. `youtube_ingest_finished` records `title_source`.
- A failed weekly yt-dlp update is the warning `Couldn't refresh the video downloader this
  week; used the installed version.` and the ingest goes on. Two runs of one link at once are
  serialised by a per-id lock in the settings folder, so the second reports the first's note.

## Baseline role (step 08)

`magpie ingest <video file> --role baseline [--force]` runs `magpie.baseline.run_baseline`:
the normal local-video pass (one transcription, key frames), the film filed as an
ordinary note (an existing note whose front-matter `source` is the same file is reused,
never duplicated), then one Claude question with `magpie/prompts/baseline.md` that
returns strict JSON. Code validates it, drops any claim without a real `at` time (inside
the video) or `frame` name (from the offered list), and writes `<kb_dir>/baseline.md`
with the fixed headings in `magpie.baseline.BASELINE_SECTIONS`, each claim followed by
`(at MM:SS; frame at MM:SS)`. Fewer than 5 claims with evidence is `baseline_invalid`
after one retry, and nothing is written. `index.md` links `baseline.md` first.

- `--force` is only meaningful with `--role baseline`. Without it an existing
  `baseline.md` ends the run `baseline_exists` before any transcription or Claude call;
  with it the old page is first copied to `<kb_dir>/.backups/baseline-<YYYY-MM-DD-HHMMSS>.md`
  and the new one replaces it atomically.
- New error reasons: `baseline_exists`, `baseline_invalid`, `baseline_needs_video` (the
  input is not a local video file; exit code 2, the result line is still printed).
- The result's `note_path` is the baseline page; the optional extra field
  `source_note_path` carries the film's ordinary note. Older readers ignore it.

## Exit codes

`0` ok. `1` failed (a result line says why), and `doctor` with a failing
check. `2` usage error (`baseline_needs_video`, no subcommand, a missing source, an unknown setting or
an invalid setting value); usage goes to stderr.

## Doctor

`bin/magpie doctor [--json]` lists each outside tool as `found`, `MISSING` or
`warn` with its version, path and a one-line fix, then `All required tools
found.` or `Missing required tools: a, b.` With `--json` it prints one line:

```
{"event": "doctor", "ok": true, "tools": [{"name", "required", "status", "path", "version", "detail", "hint"}]}
```

`status` is `found`, `missing` or `warn`. Required (`missing` makes exit 1):
claude, yt-dlp, ffmpeg, ffprobe, js-runtime, mw (with a local model),
trafilatura. Recommended (`warn`, exit stays 0): pot-plugin, pot-provider,
transcribe-model, browser. Exit `0` all required found, `1` a required tool
missing, `2` bad usage.

## Tool update

Before fetching a video, an ingester emits the `updating_tools` stage and may
call `magpie.ytdlp_update.maybe_update`, which upgrades yt-dlp when the
`ytdlp_last_update` setting is more than seven days old. A failure never fails
the ingest: it adds the warning code `ytdlp_update_failed` to the result's
`warnings` and leaves the date unchanged. If the update worked but the date
could not be saved, the warning is `ytdlp_update_date_not_saved` instead.

Every yt-dlp call adds `magpie.toolpath.ytdlp_pot_args()`: the provider lives in
Magpie's tools folder, not yt-dlp's default `~/bgutil-ytdlp-pot-provider`, and a
menu-bar child has no deno or node on PATH, so without
`--extractor-args youtubepot-bgutilscript:server_home=…` and `--js-runtimes`
the fetch runs with no PO token and says nothing.

## YouTube download result

`magpie.youtube.download(url, out_dir)` returns a `DownloadResult` (never raises
for a refused download; `ValueError` only for a link that is not one YouTube
video). Fields: `status` (`video` | `captions_only` | `failed`), `video_id`,
`url` (canonical), `video_path`, `info_path`, `captions_path` (paths or `null`),
`info` (allow-listed details: id, title, channel, description, chapters,
duration, height and similar; never formats, headers or cookies), `reason`,
`warnings`, `cookies_read`, `premium_format`, `detail` (scrubbed stderr tail), `hint` (a fixed, secret-free line the person can act on, chosen by the browser used (Chrome Keychain prompt, Firefox profile, Safari Full Disk Access); set for `cookies_unreadable`, else empty).
`reason` is one of `bot_check`, `sign_in_required`, `po_token`, `rate_limited`,
`cookies_unreadable`, `network`, `unavailable`, `busy`, `tool_missing`,
`not_a_video`, `unknown`; on `captions_only` it is the refusal that forced the
fallback and the warning `video_not_downloaded` is present. Other warnings:
`ytdlp_update_failed`, `browser_setting_invalid`, `ffmpeg_missing`,
`cookies_stale`, `cookies_not_read`, `ytdlp_nonzero_exit`, `no_video_file`,
`captions_refused`: YouTube answered the subtitle request with 429 and no video came, so
the video is fetched again at once, signed in, without `--write-subs` (the caption
files and `--sleep-subtitles` are left out); only if that also yields no video does
the captions-only fallback run. The plain `rate_limited` refusal does not trigger it.
Step 07 maps `failed` reasons into the ingest `error` field. The hidden command
`magpie fetch-video <url> --out DIR [--json]` (absent from `--help`) prints it;
exit 0 for `video` and `captions_only`, 1 for `failed`, 2 for a bad link.

## Human mode

Without `--json`: progress as `[stage] message` on stderr; on success the note
path alone on stdout; on failure `error: <reason>` and any warnings on stderr.

## Settings

File: `~/Library/Application Support/Magpie/settings.json`, or
`$MAGPIE_SETTINGS`. Reading never fails and never rewrites the file; a broken
file or a bad value falls back to the default for that key, and unknown keys
survive a save.

| Key | Default | Valid |
|---|---|---|
| `kb_dir` | `~/Magpie/Knowledge` | non-empty string |
| `browser` | `chrome` | `firefox`, `chrome`, `safari` |
| `max_parallel` | `2` | integer 1 to 4 |
| `open_when_done` | `false` | `true` or `false`; absent reads as `false` (step 10) |
| `transcribe_model` | `parakeet-pro:nvidia_parakeet-v3_494MB` | non-empty, never a cloud engine (`openai:`, `deepgram:`, `elevenlabs:`, `cloud`) |
| `ytdlp_last_update` | `null` | `YYYY-MM-DD` or `null` |

`settings` (or `settings get --json`) prints the effective settings plus `"path"` as one
JSON object, exit 0. `settings get KEY` prints one value. `settings set KEY VALUE` saves
atomically, keeps every unknown key, prints the new value and exits 0; an unknown key or an
invalid value (a browser outside the three, `max_parallel` outside 1 to 4, `open_when_done`
other than `true`/`false`, a relative `kb_dir`) writes one `error:` line to stderr and exits 2,
leaving the file unchanged. A file that is not valid JSON is moved aside to `.bak` before a
`set` writes. The menu-bar app never opens the file; it only runs these commands.

Two more keys sit outside the table on purpose, `knowledge_bases` and `current_kb`: they are
owned by `magpie kb` (see Knowledge bases), `settings set` refuses them as unknown, and an
older build keeps them untouched when it saves. `settings get --json` shows them as stored.

## Knowledge bases

Magpie keeps several knowledge bases side by side, each with a name, its own folder, a
sentence on what it is about and its own topics. `magpie.bases` is the one owner.

- **AI Corporate** (id `ai-corporate`) is built in and never stored: its folder is always
  `kb_dir`, its purpose is `magpie/prompts/mission.md` and its topics the five fixed ones, so
  its prompts are byte-identical to the ones before knowledge bases existed. An entry with its
  id in `knowledge_bases` may only carry a new `name`; its other fields are ignored.
- **`knowledge_bases`**: a list of `{"id", "name", "path", "about", "topics": [{"slug", "name",
  "description"}]}`. Read per entry: `id` matches `^[a-z0-9][a-z0-9-]{0,39}$`, `name` is 1 to
  60 characters with no control character, `path` is absolute after `~` expansion, `about` is
  at most 600 characters (default `""`), `topics` holds 1 to 12 unique slugs matching
  `^[a-z0-9][a-z0-9-]{0,47}$` (absent: one topic `general` / "General"). A bad entry is skipped
  with a warning naming its position; a repeated id keeps the first.
- **`current_kb`**: the id used when a command names no knowledge base. Absent means AI
  Corporate; an id that is not listed means AI Corporate with the warning `current knowledge
  base not found; using AI Corporate`.
- Reading never writes. Every change is an atomic rewrite that keeps every other key, and
  `kb_dir` is changed only by re-pointing AI Corporate. After a downgrade an older build sees
  `kb_dir` only and files everything into AI Corporate.

Commands (each `--json` prints the changed knowledge base as one object; a refusal writes
`error: <text> (<reason>)` to stderr and exits 2):

```
bin/magpie kb list [--json]
bin/magpie kb add NAME [--path DIR] [--about TEXT] [--topic NAME]... [--json]
bin/magpie kb rename NAME_OR_ID NEW_NAME [--json]
bin/magpie kb edit NAME_OR_ID [--about TEXT] [--topic NAME]... [--path DIR] [--json]
bin/magpie kb remove NAME_OR_ID [--json]
bin/magpie kb use NAME_OR_ID [--json]
```

`kb list --json` prints `{"current": id, "bases": [{"id", "name", "path", "about", "topics":
[{"slug", "name", "description"}], "builtin": bool, "current": bool, "exists": bool}]}`, AI
Corporate first; the human form is one line per knowledge base, `*` on the current one.
`add` derives the id from the name (Polish letters folded, then hyphens; `-2`, `-3`... on a
clash; a name with no Latin letter or digit gets `kb-<8 hex>`) and each topic's slug from its
name the same way (`topic-<8 hex>`); no `--topic` means `general`. A name may not equal
another knowledge base's name or id, ignoring case. The default folder
sits beside AI Corporate's (`<parent of kb_dir>/<NAME>`, `/` and `:` made `-`); an existing
folder is adopted as it is, otherwise it is created. `edit --topic` replaces the whole list and
never rewrites a note: notes keep their front-matter topics, topic pages follow the new list.
`edit ai-corporate --path DIR` sets `kb_dir`; its `--about` and `--topic` are refused. `remove`
only unlists: the folder, its notes and its search index stay on disk; removing the current
knowledge base makes AI Corporate current. Refusal reasons: `unknown_base`, `builtin_base`
(AI Corporate cannot be unlisted or given a purpose or topics), `name_taken` (names are unique
ignoring case, or another's id), `bad_name`, `bad_about`, `bad_path` (not absolute after `~`
expansion, a control character, a file, an `.app` or `.bundle`, a folder that cannot be made,
or the home folder, Magpie's settings folder or its index folder or a folder containing one),
`path_overlaps` (the folder is, sits inside or contains another knowledge base's folder,
symlinks resolved and case ignored), `bad_topics`. Every check runs against the file as it is
read for the write. `settings set kb_dir` gets the same folder checks. An `edit` that changes an
added base's topics or folder rebuilds its pages and index under the new topics at once.
About and topic text never carries a prompt marker (`<<<...START>>>` / `END`) into a prompt.

Every knowledge-base command (`ingest`, `reindex`, `search`, `related`, `list`, `facets`,
`ask`, `digest`, `open`, `terminal`) takes `--base NAME_OR_ID` (an id exactly, else a name
ignoring case) and reads that knowledge base with its own purpose and topics. `--kb DIR` keeps
meaning a raw folder: the profile of the listed knowledge base with that folder, else AI
Corporate's. `--kb` with `--base` exits 2. An unknown `--base` exits 2 with `error: no knowledge
base named X (unknown_base)` (ingest: the result line above, exit 1). Without either, the
current knowledge base is used, so callers that name none (Dark Army's `ask --json -- Q`)
keep working. `digest --topic` must be one of the knowledge base's topic slugs (else exit 2).
Each knowledge base has its own search index (the index is keyed by the folder) and, for
`magpie terminal`, its own workspace: `<settings folder>/terminal` for AI Corporate,
`terminal-<id>` for the others, whose skill searches with `--base <id>`.

## Knowledge base layout

Every knowledge base's folder has this layout (AI Corporate's is `kb_dir`); its topic pages
are its own topics.

```
<kb_dir>/
  notes/<YYYY-MM-DD>-<slug>.md
  topics/
  archive/<stem>/      (notes put away by `magpie archive`; never read as part of the library)
```

The folder is created only when a note is filed. `index.md` and
`topics/<topic>.md` are rebuilt by `magpie reindex` and after every filing (see
below); `baseline.md` is written by `--role baseline`. A note is never overwritten: a
name clash becomes `-2`, `-3`, up to `-99`.

## Note format

Front matter between `---` lines with `title`, `source`, `kind`, `ingested`
(ISO date) and `topics: [...]`; every string is a JSON double-quoted scalar.
Then `# <title>`, then the sections `## Summary`,
`## Why it matters for our AI stack` (`## Why it matters` in a knowledge base other than AI Corporate), `## Key points`, then — when the
understanding gave them — `## In detail` (one `### <heading>` per part of the
item, in its order), `## What we could try` and `## Caveats`, then (videos)
`## What the video shows`, then `## Source details`, in that order, and last the generated `magpie:topics` block (a `## Topics` list of
relative links to the topic pages). `source` (and the `Link:` / `Requested link:` details) is the
link with credential query parameters, userinfo, credential fragment parameters and tracking
parameters removed (`magpie.links`); the page itself is fetched through the original link.
AI Corporate's five fixed topics (another knowledge base has its own, see Knowledge bases):
`models-and-open-source-migration`, `costs-and-invoices`, `automation`,
`skills-technical`, `skills-business`.

### Richer notes (step 11)

Optional front matter keys follow `topics`, each written only when non-empty and in
this order: `summary` (one sentence, at most 200 characters), `vendors`, `models`,
`tools`, `tags` (flat flow lists of JSON-quoted strings, for example
`vendors: ["Anthropic", "Acme, Inc."]`; at most 12 names or 8 lowercase-dash tags,
names at most 60 characters) and `baseline` (`new`, `confirms`, `extends`,
`contradicts` or `unrelated`). A note with none of them renders exactly as before, and
a reader treats a missing key as empty. The same vendor, model or tool keeps one
spelling: the 50 most used per kind in the knowledge base go into the prompt and
names that differ only in capitals, spaces or punctuation take the known spelling.
When `<kb>/baseline.md` exists the assistant is also asked how the item relates to it,
and a `## Against where we are today` section (a relation word, one or two sentences
and a link to `baseline.md`) sits right after `## Why it matters for our AI stack`;
without the page it is neither asked nor written. An article's full extracted text is
kept in `notes/<stem>.source.md` (`<stem>` is the note's final file name, after any
`-2`), linked from `## Source details` as `Full text`, and never listed as a note.
The file is written before the note, so a failure leaves a filed note with no link and
the warning `source_text_not_saved`. Notes filed before this step keep their shape.

## Pages, search and open (step 04)

Generated text lives only between marker lines
(`<!-- magpie:generated:start …` / `<!-- magpie:generated:end -->` on `index.md`
and topic pages, `magpie:topics` in notes). Text above or below is the
person's and is kept byte for byte; a page with broken markers is left alone
and reported as warning `markers_broken:<path>`. The summary on a page is the
front-matter `summary` key, else the first line of `## Summary` (200
characters at most). The index lists the latest 20 notes.

`magpie reindex [--kb DIR | --base NAME_OR_ID] [--json]` rebuilds `index.md`, the knowledge base's topic pages
and every note's topics block. Human form: `Rebuilt index and 5 topic pages
from N notes (M files changed)`. `--json`: `{"notes": N, "changed": [...],
"warnings": [...]}`. Exit 0; 1 with `{"error": "lock_timeout"|"write_error"}`.
Filing an `ok` note runs the same rebuild; if it fails the result stays `ok`
and carries warning `index_not_updated`.

`magpie search <terms...> [--kb DIR] [--json] [--limit N]` is plain word
matching: every term must appear (title and body; front matter and the topics
block are not searched), best match count first, newest first on ties; notes
and `baseline.md` only. Human form per hit: title, then the indented absolute
path, then the indented first matching line. `--json`: `{"terms": [...],
"results": [{"title", "path", "hits", "line"}]}` with `path` absolute. Exit 0
with results, 1 with none (`No notes match.` on stderr), 2 with no terms.

`magpie open [--kb DIR]` rebuilds the pages if `index.md` is missing, then runs
`open <kb_dir>` (Finder). Exit 1 if `open` fails.

## Search index, filters and related notes (step 12)

A derived SQLite FTS5 index (stdlib `sqlite3`) is kept **outside** the knowledge
base: `~/Library/Application Support/Magpie/index/<first 16 hex of sha1 of the
resolved knowledge-base path>.sqlite`; `MAGPIE_INDEX_DIR` overrides the folder
(tests always set it). It is disposable: before every query Magpie compares
each file's size and time with what it stored and re-reads only the changed
ones; a missing, damaged, busy or unsupported index (no FTS5, or
`MAGPIE_FORCE_SCAN=1`) means the plain scan answers, and the reply says which
one in `"backend": "fts" | "scan"`. Text and queries go through one folding rule
(`magpie.textfold`: accents dropped, `ł` to `l`, case folded). Ranking is two
passes: strict (every term, English endings through the porter stemmer), then
loose (word minus its last two letters as a prefix, for Polish endings); strict
first, each ordered by bm25 with title 8, names 6, summary 4, body 1.

`magpie search <terms...> [--topic T] [--kind K] [--vendor V] [--model M] [--tool X]
[--tag G] [--baseline new|confirms|extends|contradicts|unrelated] [--since YYYY-MM-DD]
[--limit N] [--kb DIR] [--json]`. `--json`: `{"terms", "backend", "results":
[{"title", "path", "hits", "line", "score", "ingested", "kind", "topics", "summary",
"source", "channel", "duration_seconds"}]}` (`score` is `null` under `scan`; `channel`
is `""` and `duration_seconds` `0` when a note has none). Every filter flag may be
repeated: any of one filter's values matches, every filter given must match. Exit 0 with results, 1 none, 2 usage
(including a malformed `--since`).

`magpie related NOTE [--limit N] [--kb DIR] [--json]` (NOTE is a path or a
file name under `notes/`): up to 8 notes sharing a vendor, model, tool or tag,
rare facts counting more; the same source link is `duplicate: true` and first.
`--json`: `{"note", "results": [{"title", "path", "score", "shared",
"duplicate"}]}`. Exit 0 with results, 1 none or index unavailable
(`{"error": "index_unavailable"}`), 2 usage or unknown note.

`magpie list [filters as search] [--sort newest|oldest|longest|title] [--limit N]
[--offset N] [--kb DIR] [--json]`: newest first unless `--sort` says otherwise
(`oldest`; `longest` puts notes of unknown length last; `title` ignores case and
accents; sorting happens before `--limit`/`--offset`); `{"backend", "total",
"results": [{"title", "path", "ingested", "kind", "summary", "topics", "vendors",
"models", "tools", "tags", "baseline", "source", "channel", "duration_seconds"}]}`. `magpie facets [--kb DIR] [--json]`: `{"backend", "notes",
"topics": [{"slug", "name", "count"}], "kinds": [{"value", "count"}],
"vendors" | "models" | "tools" | "tags": [{"name", "count"}], "baseline":
[{"value", "count"}], "months": [{"month", "count"}]}`. Both work under `scan`.
`magpie reindex [--full]`: `--full` rebuilds the index from nothing; the JSON
gains `"index": {"backend", "notes", "chunks"}`.

`reindex` and every filing also write `entities/<kind>-<slug>.md` for each
vendor, model or tool named in two or more notes (never deleted), `entities.md`
listing them all (linked from `index.md`), and a `magpie:related` block in each
note after its topics block. Same marker rules as step 04. When the index
cannot be used these are left untouched and the result carries the warning
`search_index_not_updated`. `magpie doctor` gains the recommended check
`sqlite-fts5` (warn only, exit stays 0).

## Archive a note

`magpie archive NOTE [--keep NOTE] [--kb DIR] [--json]` puts one note away. `NOTE` is a path or a file
name under `notes/`. The note and every file filed with it move, whole, into their own folder
`<kb_dir>/archive/<stem>/`. The family is `<stem>.md`, every `<stem>.<x>` that is not another note
(`.transcript.md`, `.source.md`, any future sidecar) and the `<stem>-frames/` folder; a neighbour such as
`<stem>-2.md` is never taken. If `archive/<stem>/` exists, `archive/<stem>-2/` (up to `-99`) is used and
the existing folder is not touched. Moves are `os.rename` under the knowledge-base lock with SIGTERM and
SIGINT blocked; a failed move puts everything back. It never deletes, never copies, never overwrites.
The kept note (`--keep`) is not touched. The last file written is `.magpie-archive.json`:
`{"schema": 1, "archived_at", "from": "notes", "kept": "notes/<name>.md" | null, "items": [names]}`;
readers ignore unknown keys and tolerate missing ones. After a successful move the pages and the search
index are rebuilt (`kb_reindexed` with `trigger: archive`).

`--json` writes one line. Success: `{"archived": "<abs folder>", "note": "<abs path>", "kept": "<abs>"|null,
"moved": [names], "reindexed": bool, "warnings": []}` (warnings: `manifest_not_written`,
`reindex_failed`; a failed rebuild leaves exit 0, `magpie reindex` finishes the job). Failure:
`{"error": reason, "folder": "<abs>"|null, "moved": [], "left": []}`. Exit `0` archived; `1` `kb_busy`,
`move_failed` (everything put back) or `partly_moved` (every file is in exactly one of the two places,
`moved` and `left` say which); `2` `no_such_note`, `not_a_note`, `same_note`.

## Ask and digest (step 13)

`magpie ask QUESTION... [--kb DIR] [--save] [--json]` and
`magpie digest [--topic SLUG] [--since YYYY-MM-DD]
[--baseline | --disagreements] [--kb DIR] [--save] [--json]` (at least one of the four filter flags;
`--baseline` and `--disagreements` exclude each other). Ordinary code picks the notes and passages from
the search index (a digest picks by filter, newest first, up to 40 notes); at most 60,000 characters (ask)
or 80,000 (digest) are sent. They are numbered from 1 and handed to the Mac's Claude in one prompt on
stdin, with the question and sources between `<<<QUESTION_START>>>`/`<<<QUESTION_END>>>` and
`<<<SOURCES_START>>>`/`<<<SOURCES_END>>>` (those strings are stripped from the material first).
The call is tool-less and folder-less: the no-tools form in `## Claude invocation`, no `--add-dir`, an empty
temporary working folder, 300 s, through `magpie/claude.py` only. Claude replies with one JSON object
`{"paragraphs": [{"text", "sources": [n]}], "not_covered": [...]}`; code keeps only source numbers it
issued, strips links and URLs from the text, sets a paragraph with no valid source apart under `uncited`
(`--disagreements`: fewer than two), asks once more for an unreadable reply (warning `claude_retried`)
and writes every link itself. Code cannot check that a cited note truly says what the paragraph claims;
the links make that checkable by the reader.

Human mode prints the Markdown (paragraphs with `[n][m]`, `**Not covered by the notes:**`, `## Sources`) on
stdout and warnings on stderr. `--json` prints one object with every key always present: `{"event": "answer",
"status": "ok"|"failed", "mode": "ask"|"digest", "answer_markdown", "paragraphs": [{"text", "sources"}],
"sources": [{"n", "title", "path", "label"}], "not_covered", "uncited", "saved_path", "warnings",
"error"}`; `path` is absolute and `label` null for a whole note. Exit 0 ok, 1 failed, 2 usage.
Error reasons: `nothing_retrieved` (no Claude call), `claude_failed`, `claude_limit` (Claude's usage or rate limit is reached), `invalid_output`, `nothing_cited`
(the valid answer had no cited paragraph; `not_covered` and `uncited` are still carried). Warnings:
`passages_unavailable` (index unusable, note-level sources only), `claude_retried`, `citation_dropped`,
`question_cut` (over 2,000 characters), `digest_cut`, `answer_not_saved`.

`--save` writes `<kb>/answers/<YYYY-MM-DD>-<slug>.md` (exclusive create, `-2`... on a clash) with front
matter `title`, `kind: "answer"`, `asked`, `mode` and relative links (`../notes/<file>`). Pages under
`answers/` are never indexed, searched or used as sources.

## Inbox (links from outside)

`magpie enqueue [--json] [--source NAME] [--base NAME_OR_ID] [--] LINK` hands one link to the menu-bar app's
queue, exactly as if it had been pasted into the popover. It never ingests anything itself.
Callers put `--` before the link so a link starting with `-` is never read as an option.

- **The link** is trimmed, then must be an `http`/`https` URL with a host, a valid port and no
  user-info (the page fetch's own structural rule, `fetch.check_url` without the address lookup),
  at most 2,048 characters, with no whitespace or control character inside it. Anything else is
  `bad_url` and writes nothing.
- **`--source`** names the sender: 1 to 32 of `a-z`, `0-9`, `-`; default `dark-army`. Any other
  value is a usage error (exit 2).
- **`--base`** names a listed knowledge base (id or name, as everywhere else); its id is written
  into the file as `kb`. An unknown one is `unknown_base` and writes nothing. Without it the file
  carries no `kb`, and the app files the link into the base that is current when it takes the
  link (Dark Army's phone sends none).
- **The folder** is `$MAGPIE_INBOX`, else `inbox` beside the settings file
  (`~/Library/Application Support/Magpie/inbox`, following `$MAGPIE_SETTINGS`), created `0700`.
- **The file** is `<UTC YYYYMMDDTHHMMSSffffffZ>-<8 hex>.json`, mode `0600`, written as
  `.tmp-<name>` and renamed into place, holding one object:
  `{"schema": 1, "input": LINK, "source": NAME, "created_at": "YYYY-MM-DDTHH:MM:SSZ"}`, plus
  `"kb": ID` when `--base` was given.
- **Output.** `--json` prints one line `{"event": "enqueued", "status": "ok"|"failed",
  "id": <file name without .json, or null>, "error": <reason or null>}`; human mode prints one
  line (the id on stdout, or the reason on stderr). Exit 0 ok, 1 failed, 2 usage. Reasons:
  `bad_url`, `unknown_base`, `write_failed` (the folder or file could not be written).

The app (`InboxIntake` + `InboxWatcher`) looks at the folder once at launch and then every 2 s.
It reads `*.json` except names starting `.tmp-`, never follows a symbolic link or enters a folder,
discards a file over 16 KB or one without a non-empty string `input`, ignores unknown keys and
`schema`, and takes at most 50 links per look, oldest `created_at` first (then by name). Each link
goes through `JobsStore.enqueueExternal`: the popover's own check (`InputClassifier`, links only —
a file path from outside is refused), the same duplicate rule, analytics and notifications, without
touching the popover's draft. The job remembers the file's `kb`, else the current base once the
app has a real `kb list` answer, else none (the pipeline's current base when it runs). The file is deleted after it is handed over, and an unreadable one is
deleted too. A link written while the app is closed waits in the folder until it opens.

## Claude invocation

Only the Mac's own `claude` CLI, never an API key or an SDK, with the prompt on
stdin. Two exact argument lists, both starting with the same isolation flags:

- No tools, for untrusted text with no pictures (article, ask and digest,
  transcript summaries):
  `claude -p --output-format json --setting-sources "" --restricted --strict-mcp-config --permission-prompts none --tools ""`
- Read only, for video and baseline, with the frames folder:
  `claude -p --output-format json --setting-sources "" --restricted --strict-mcp-config --permission-prompts none --tools Read --add-dir <frames>`

The child always starts in an empty temporary working folder (the caller's, or
one `magpie/claude.py` makes and removes when it was given none), never the
folder Magpie was launched from. `--setting-sources ""` and `--restricted` load
no user, project or local settings, so no permission rules, extra directories,
permission mode, hooks or settings `env` from the person's Claude setup apply;
`--restricted` also confines Read to the working folder and the `--add-dir`
folders. Plugins may still be listed, but no hook runs and no tool exists to use
them; managed settings still apply. `--strict-mcp-config` with no `--mcp-config`
loads no MCP servers. `--permission-prompts none` denies anything that would
prompt. `--bare` is not used: it skips the keychain sign-in.
`scripts/claude_isolation_canary.py [--control]` is the opt-in live check.

The child environment drops `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`,
`ANTHROPIC_BASE_URL`, `CLAUDE_CODE_USE_BEDROCK` and `CLAUDE_CODE_USE_VERTEX`.
Claude returns its understanding as JSON; the code writes the files.
The mission prompt is `magpie/prompts/mission.md` for AI Corporate; an added knowledge base's
is built from its about sentence and topics (`magpie.topics.build_mission`), and the AI-stack
focus of the "why it matters" line (`@@WHY_FOCUS@@`) is left out for it.

## Changing this contract

Change this file, `magpie/progress.py` and the tests in the same commit, and
tell the app's owner: the menu-bar app parses these lines.
