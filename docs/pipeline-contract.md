# Pipeline contract

The one-command contract between the pipeline (`magpie/`, run as `bin/magpie`)
and everything that calls it: the menu-bar app (step 09), a phone handing links
to the Mac later, and the tests. Changing a line here is a change to every
caller.

## Command

```
bin/magpie ingest SOURCE [--kb DIR] [--role {note,baseline}] [--json]
bin/magpie doctor [--json]
bin/magpie settings
bin/magpie settings get KEY
bin/magpie settings set KEY VALUE
```

`SOURCE` is an article URL, a YouTube URL (`youtube.com`, `www.`, `m.`,
`music.` or `youtu.be`) or a path to a local video (`.mp4 .mov .m4v .mkv
.webm`). Any other `http(s)` URL is an article. `--kb` overrides the settings
`kb_dir`. `--role baseline` is accepted and passed to the ingester (step 08).

## JSON Lines events

With `--json`, stdout carries nothing but one JSON object per line, flushed per
line. Diagnostics, warnings and tracebacks go to stderr, never stdout.

```
{"event": "progress", "stage": "fetching", "message": "..."}
{"event": "result", "status": "ok", "note_path": "...", "title": "...", "kind": "article", "warnings": [], "error": null}
```

The `result` line is last and carries exactly the keys `event, status,
note_path, title, kind, warnings, error`.

## Stages

`queued`, `updating_tools`, `fetching`, `extracting`, `downloading`,
`transcribing`, `cutting_frames`, `understanding`, `filing`, `done`. A stage
outside this list is a programming error.

## Result line

`status` is `ok` or `failed`. `error` is `null` exactly when `status` is `ok`,
otherwise one of the error reasons below. `kind` is `article`, `video` or
`null` when the input could not be classified.

## Error reasons

`not_implemented` (no ingester registered for the kind yet),
`unsupported_input`, `not_found`, `tool_missing`, `fetch_failed`,
`extract_failed`, `download_refused`, `transcribe_failed`, `claude_failed`,
`kb_write_failed`, `internal` (an unexpected exception, or an ingester
returning a result outside this contract; the cause on stderr).

## Exit codes

`0` ok. `1` failed (a result line says why), and `doctor` with a failing
check. `2` usage error (no subcommand, a missing source, an unknown setting or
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
`cookies_stale`, `cookies_not_read`, `ytdlp_nonzero_exit`, `no_video_file`.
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
| `transcribe_model` | `parakeet-pro:nvidia_parakeet-v3_494MB` | non-empty, never a cloud engine (`openai:`, `deepgram:`, `elevenlabs:`, `cloud`) |
| `ytdlp_last_update` | `null` | `YYYY-MM-DD` or `null` |

`settings` prints the effective settings plus `"path"` as one JSON object.

## Knowledge base layout

```
<kb_dir>/
  notes/<YYYY-MM-DD>-<slug>.md
  topics/
```

The folder is created only when a note is filed. `index.md` and topic pages
arrive in step 04, `baseline.md` in step 08. A note is never overwritten: a
name clash becomes `-2`, `-3`, up to `-99`.

## Note format

Front matter between `---` lines with `title`, `source`, `kind`, `ingested`
(ISO date) and `topics: [...]`; every string is a JSON double-quoted scalar.
Then `# <title>`, a `**Topics:**` line of relative links, then the sections
`## Summary`, `## Why it matters for our AI stack`, `## Key points`,
`## Source details`, in that order. The five fixed topics:
`models-and-open-source-migration`, `costs-and-invoices`, `automation`,
`skills-technical`, `skills-business`.

## Claude invocation

Only the Mac's own `claude` CLI, never an API key or an SDK:
`claude -p --output-format json --allowed-tools Read [--add-dir DIR ...]`, the
prompt on stdin. The child environment drops `ANTHROPIC_API_KEY`,
`ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`, `CLAUDE_CODE_USE_BEDROCK` and
`CLAUDE_CODE_USE_VERTEX`.
Claude returns its understanding as JSON; the code writes the files.
The mission prompt is `magpie/prompts/mission.md`.

## Changing this contract

Change this file, `magpie/progress.py` and the tests in the same commit, and
tell the app's owner: the menu-bar app parses these lines.
