<h1 align="center">Magpie</h1>

<p align="center">
  <img src="https://img.shields.io/badge/macOS-14%2B-black" alt="macOS 14+">
  <img src="https://img.shields.io/badge/reads%20with-the%20Claude%20CLI-orange" alt="Reads with the Claude CLI">
  <img src="https://img.shields.io/badge/runs-100%25%20on%20this%20Mac-blue" alt="Runs on this Mac">
</p>

**A scouting knowledge base that lives in your menu bar.** Paste an article or
a YouTube link into Magpie and it reads the whole thing — the page's full
text, or a video's spoken words *and* the slides on screen — with your Mac's
own Claude CLI, then files one Markdown note in a local knowledge base,
linked by topic and checked against where your organisation is today.

<p align="center">
  <img src="docs/images/popover.png" alt="Magpie's menu-bar panel: a YouTube talk being transcribed with its five stages, a link waiting its turn and a finished note with an Open button, all in the AI Corporate knowledge base." width="420">
</p>

Magpie collects shiny things so you don't have to keep forty tabs open. Every
note is filed against the purpose of its knowledge base. The built-in one,
**AI Corporate**, serves one mission: **building a new AI stack for a retail
corporation** — starting on a frontier model, migrating to open-source models
for predictable invoices, and raising the skills of technical and business
staff alike, automation first and AI only where it makes sense. Add more
knowledge bases for other subjects, each with its own purpose and topics.

## Why Magpie

**Too much to watch. Too little written down.** A conference talk is forty
minutes; an article is a scroll past three newsletters. Saving the link
keeps nothing you can search, compare or quote. Magpie does the reading and
the filing, and leaves you a note worth opening:

- **What is it, in one line?** Every note opens with a summary line, then
  *Why it matters for our AI stack*, the key points, what we could try and
  the caveats.
- **What did the video actually show?** Magpie transcribes the voice locally,
  cuts a picture whenever the screen changes, and has Claude read every slide
  beside the words spoken at that moment. The note keeps the slide record,
  the transcript and a timeline of every frame.
- **Who and what does it mention?** Vendors, models and tools are pulled out
  and spelled the way your knowledge base already spells them, so *Llama 3*
  and *llama-3* become one page.
- **Does it change anything for us?** Once a baseline page exists, each new
  note says how it relates to *where we are today*.
- **What do we already know about X?** Search, filters, related notes and
  questions answered from your own notes, with every paragraph citing the
  notes it came from.

<img src="docs/images/library.png" alt="The Library window: filters by topic, kind, vendor and model on the left, the notes in the middle, and one note open on the right with its summary, why it matters, where it stands against today and its key points." width="880">

A knowledge base is a folder of plain Markdown. Open it in Finder, in
Obsidian, in any editor; nothing about it needs Magpie to read.

## Quick start

1. **Get the tools.** Magpie needs Homebrew, the
   [Claude Code CLI](https://docs.claude.com/en/docs/claude-code) signed in on
   this Mac, and [MacWhisper](https://goodsnooze.gumroad.com/l/macwhisper) with
   its `mw` command line and a local model. Everything else is free and
   installed for you:

   ```bash
   git clone https://github.com/androszr/magpie.git && cd magpie
   scripts/bootstrap.sh     # yt-dlp, ffmpeg, deno, trafilatura and the YouTube PO-token plugin
   bin/magpie doctor        # every tool, found or missing, with a one-line fix
   ```

   **You'll see:** `All required tools found.` A missing tool names the fix.

2. **Build the menu-bar app** (Xcode or the Swift toolchain):

   ```bash
   scripts/build-app.sh --install
   ```

   **You'll see:** `/Applications/Magpie.app`, and a magpie in the menu bar
   once you open it. No Dock icon: it lives in the menu bar only.

3. **Feed it a link.** Click the icon, paste an article or YouTube link (a
   link already on the clipboard is filled in for you), or drop a link or a
   video file on the dashed area. **You'll see:** a stage card walking through
   *Fetch → Read → Understand → File* for an article, or *Fetch → Transcribe →
   Frames → Understand → File* for a video.

4. **Read the note.** When it finishes, a notification opens the note (turn
   on *Open notes when done* in Settings to open it straight away). **You'll see:**
   a new file in `~/Magpie/Knowledge/notes/`, listed on the front page and on
   each topic it touches.

The pipeline works without the app too: `bin/magpie ingest <link-or-file>`.

## A day with Magpie

1. **Morning reading.** Paste three article links and a forty-minute keynote.
   Magpie runs two at a time (Settings → *Run at once*, 1 to 4); the rest
   wait their turn, oldest first, and running jobs stay at the top of the
   popover.
2. **The keynote.** yt-dlp downloads it signed in as you — it reads your
   browser's YouTube session directly, so there is no cookie file to export,
   and the download carries no ads. MacWhisper transcribes it on the Mac.
   ffmpeg cuts a picture whenever the screen changes, with a backup every few
   seconds, and Claude reads the slides thirty at a time beside the words
   spoken over them.
3. **A refused download.** If YouTube refuses the video, Magpie still files
   a note from the captions and the description, with a banner saying it
   never saw the video. A link you already filed is reported, not filed twice.
4. **Lunchtime question.** Open the **Library** (⌘L in the popover): filters
   by topic, kind, vendor, model, tool, tag and date down the left, notes in
   the middle, the note itself with its related notes on the right. The
   **Ask** tab answers *"should we run open-weight models ourselves, and when
   does it pay off?"* from your notes alone, each paragraph citing its sources.

   <img src="docs/images/ask.png" alt="The Library's Ask tab: a question about running open-weight models, a three-paragraph answer with numbered source badges, what the notes do not cover, and the four source notes as links." width="880">

5. **Before a meeting.** `bin/magpie digest --since 2026-12-01 --baseline`
   sums up what changed against where you are today; `--disagreements` shows
   where your notes contradict each other. `--save` keeps either as a page
   under `answers/`.
6. **Digging deeper.** **Ask** in the popover's footer (⌘T) opens a Claude
   session in Terminal that can search and read the whole knowledge base, for
   the questions that need a conversation.
7. **On the go.** With [Dark Army](https://github.com/androszr/dark-army)
   paired to your phone, share a link from the phone and it lands in Magpie's
   queue on the Mac, exactly as if you had pasted it — kept even if Magpie was
   closed when it arrived.

### The baseline

The knowledge base gets more useful with a page saying where the
organisation stands today. Run one video about the current state through the
baseline role:

```bash
bin/magpie ingest ~/Downloads/where-we-are.mp4 --role baseline
```

Magpie writes `baseline.md` with every claim checked against the transcript.
From then on each note gains *Against where we are today*. An existing
baseline is never replaced without `--force`, which keeps a dated copy in
`.backups/` first.

## Knowledge bases

Magpie keeps several knowledge bases side by side, each with a name, its own
folder, a sentence on what it is about and up to twelve topics of its own.
**AI Corporate** is built in, with the five topics below; add others from
Settings → *Knowledge bases* or with `bin/magpie kb add "Store operations"
--about "Running stores day to day" --topic Staffing --topic Logistics`.

- **One is current.** The popover's header names it and switches it, and so
  does the Library's toolbar; a new link is filed into the current one, and a
  queued link remembers the base it was queued for.
- **Each reads with its own purpose.** Claude summarises an item against that
  base's purpose and files it under that base's topics; each base has its own
  search index and its own Ask in Terminal workspace.
- **Removing one only unlists it.** Its folder and notes stay on disk.

### What a knowledge base looks like

```
~/Magpie/Knowledge/
  index.md                  the front page, newest first
  baseline.md               where we are today
  topics/<topic>.md         one page per topic
  entities/                 one page per vendor, model and tool
  notes/<date>-<slug>.md    one note per item, its transcript and full text beside it
  answers/                  saved questions and digests
```

AI Corporate's five topics: **models and open-source migration**, **costs
and invoices**, **automation**, **technical skills** and **business skills**.

- **A note is never overwritten.** A clash becomes `-2`, `-3`, and so on.
- **Your edits survive.** Magpie rewrites only the parts of a page between
  its `magpie:generated` markers; everything above and below is yours. A page
  whose markers are broken is left alone with a warning.
- **The search index is derived.** It lives outside the knowledge base, in
  `~/Library/Application Support/Magpie/index/`, and rebuilds from the notes
  at any time (`bin/magpie reindex --full`). Deleting it loses nothing.

## Commands

Everything the app does, it does by running `bin/magpie`. Every
knowledge-base command takes `--base <name>` to use a knowledge base other than
the current one (or `--kb <folder>` for a bare folder), and most take `--json`.

| Command | What it does |
|---|---|
| `ingest <link-or-file>` | read an article, a YouTube link or a local video, and file a note |
| `ingest <file> --role baseline` | write the *where we are today* page from a video |
| `search <words>` | find notes; filters `--topic`, `--kind`, `--vendor`, `--model`, `--tool`, `--tag`, `--since` |
| `list` / `facets` / `related <note>` | newest notes, counts per filter, notes that share facts with one note |
| `ask <question>` | answer from your notes, with every paragraph citing its sources |
| `digest` | sum up a topic, a period, what changed against the baseline, or where notes disagree |
| `reindex [--full]` | rebuild the front page, topic and entity pages (and the search index) |
| `open` | open the knowledge base in Finder |
| `terminal` | open Terminal on a Claude session that can read the knowledge base |
| `kb list \| add \| rename \| edit \| remove \| use` | manage knowledge bases and pick the current one |
| `enqueue <link>` | hand a link to the app's queue, as if pasted (how Dark Army's phone feeds Magpie) |
| `doctor` | check every outside tool, with a fix for each one missing |
| `settings [get KEY \| set KEY VALUE]` | show or change a setting |

The full contract — events, stages, error reasons, exit codes and the note
format — is [docs/pipeline-contract.md](docs/pipeline-contract.md).

## Settings

Settings in the popover, or `bin/magpie settings set`. Stored in
`~/Library/Application Support/Magpie/settings.json`; a broken file reads as
defaults and is never rewritten on read.

| Setting | Default | |
|---|---|---|
| `kb_dir` | `~/Magpie/Knowledge` | AI Corporate's folder (other knowledge bases name their own) |
| `browser` | `chrome` | whose YouTube sign-in yt-dlp reads: `chrome`, `firefox` or `safari` |
| `max_parallel` | `2` | jobs at once, 1 to 4 |
| `open_when_done` | off | open each note as soon as it is filed |
| `transcribe_model` | Parakeet v3 | MacWhisper's model; a cloud engine is refused |

## Privacy and safety

- **Nothing leaves the Mac** except what reading needs: the page you asked
  for, the video you asked for, and Claude through your own Claude CLI. No
  API key, no SDK, no upload, no new paid service.
- **Transcription is local.** Only MacWhisper's on-device engines are
  allowed; a cloud engine is refused before any audio is touched.
- **Cookies are never stored.** yt-dlp reads your browser's YouTube session
  in place; no cookie ever reaches a file, a note, a log or an event.
- **Claude only understands.** Plain code fetches, downloads, transcribes,
  cuts frames and writes files; Claude returns JSON that code checks and
  repairs. Each Claude call runs with none of your personal Claude settings
  or hooks, in an empty folder, and a page's or video's own text is fenced
  off as untrusted, so what you read cannot steer the reader.
- **The page fetch is guarded.** http and https only, private addresses
  refused on every redirect, a 5 MB cap, verified TLS. Only `.mov` and `.mkv`-style video
  containers are opened; playlist formats are refused.
- **Analytics are local only.** Usage counts go to JSON Lines files under
  `~/Library/Application Support/Magpie/analytics/` and nowhere else; never a
  title, a link, a query or a path. The list is
  [analytics/events.md](analytics/events.md).
- **The app is not sandboxed**, on purpose: it has to run `python3`,
  `claude`, `yt-dlp` and `ffmpeg` and write your knowledge base. It is
  ad-hoc signed and built on your own Mac, never distributed.

## Troubleshooting

**A job fails at once with a missing tool.** Run `bin/magpie doctor`; each
missing tool comes with the line that fixes it. The app finds tools in the
Homebrew and `~/.local/bin` folders even when Finder starts it with a bare
`PATH`.

**YouTube refuses the download.** Make sure you are signed in to YouTube in
the browser named in Settings, then try again. If macOS refuses Magpie the
browser's data folder, Magpie tries signed out first and falls back to
captions plus the description, saying so in the note. yt-dlp updates itself
weekly; `scripts/bootstrap.sh` puts the PO-token plugin back after a
`brew upgrade`.

**Claude says it is not signed in.** Run `claude` once in Terminal and sign
in. Magpie strips `ANTHROPIC_API_KEY` from its children, so the Mac's own
sign-in is always the one used.

**A note looks out of date on the front page.** `bin/magpie reindex`
rebuilds every generated page; `--full` also rebuilds the search index.

**Rebuild after pulling.** Right-click the menu-bar icon → *Rebuild &
Restart*. It builds from the checkout, swaps the app in place and reopens
it; a failed build leaves the running copy alone. The log is
`~/Library/Logs/Magpie/rebuild.log`.

## Uninstall

Quit Magpie (right-click the menu-bar icon → *Quit Magpie*), then:

```bash
rm -rf /Applications/Magpie.app
rm -rf ~/Library/Application\ Support/Magpie   # settings, history, search index, analytics
rm -rf ~/Library/Logs/Magpie
```

Your knowledge base (`~/Magpie/Knowledge`) is yours: delete it only if you
mean to. The Homebrew tools stay until you `brew uninstall` them.

## Development

```
bin/magpie                 the command line (stdlib-only Python 3.9, system python3)
magpie/                    the pipeline: fetch, extract, transcribe, frames, understand, file
magpie/prompts/            the mission and the prompts Claude reads
app/                       the SwiftUI menu-bar app; MagpieCore holds its testable logic
scripts/                   bootstrap, build and install
scripts/readme-shots/      redraws the screenshots above from the app's own views
tests/                     the hermetic pipeline suite
docs/                      the architecture and the pipeline contract
```

```bash
python3 -m unittest discover -s tests -t .      # the pipeline, hermetic: no real tool, network or Claude
swift build --package-path app                  # the app
swift test --package-path app                   # the app's logic
python3 .claude/skills/analytics/analytics_check.py   # events in code match analytics/events.md
scripts/readme-shots/render.sh                  # redraw docs/images from HEAD's views and sample notes
```

The screenshots are drawn by Magpie's own SwiftUI views over a made-up sample
knowledge base, never your real notes, so they can be redrawn whenever the
look changes.

The pipeline is **stdlib-only** — no `pip install`, ever — and only
`magpie/tools.py` may start a process, so every tool is a seam the tests
fake. Start with [docs/context.md](docs/context.md) for the architecture and
its conventions; agents read [AGENTS.md](AGENTS.md) too.

Magpie is planned and built on [Dark Army](https://github.com/androszr/dark-army)'s
board: every change is a plan under `plans/` and a card, built by an agent
and reviewed before it is merged.
