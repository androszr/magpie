"""`magpie terminal`: open Terminal on a Claude session that can read the knowledge base.

The session runs in its own small workspace (beside the settings file, never in
the knowledge base) that holds a CLAUDE.md and the `magpie-kb` skill. Claude is
started in auto permission mode with the knowledge base added as a working
folder. Every launch rewrites the workspace's managed files, so they follow the
current knowledge base and the current pipeline path.

The knowledge base is added through the workspace's `.claude/settings.json`
(`permissions.additionalDirectories`), never `--add-dir`: Claude Code asks
"Is this a directory you trust?" about an `--add-dir` folder on every launch,
because that answer lasts one session, while trust in the workspace, and so in
the folders its settings add, is remembered after the first Yes.
"""
from __future__ import annotations

import json
import os
import shlex
from pathlib import Path
from typing import Optional

from magpie import settings as settings_mod
from magpie import topics as topics_mod

REPO = Path(__file__).resolve().parent.parent
BIN = REPO / "bin" / "magpie"
SCRIPT_NAME = "open-claude.command"
SKILL_NAME = "magpie-kb"


def workspace_dir(base_id: Optional[str] = None) -> Path:
    """`<settings folder>/terminal` for AI Corporate (so the trust it was given is kept),
    `<settings folder>/terminal-<id>` for an added knowledge base. `MAGPIE_SETTINGS` moves it."""
    folder = settings_mod.settings_path().parent
    if base_id and base_id != topics_mod.BUILTIN_ID:
        return folder / ("terminal-%s" % base_id)
    return folder / "terminal"


def _base_flag(base_id: Optional[str]) -> str:
    return " --base %s" % shlex.quote(base_id) if base_id else ""


def _named(profile: Optional[topics_mod.Profile]) -> str:
    if profile is None or profile.builtin:
        return ""
    name = topics_mod.strip_markers(profile.name)
    return "\nIts name is \"%s\". It is about: %s\n" % (
        name, " ".join(topics_mod.strip_markers(profile.about).split()) or "notes about %s" % name)


def claude_md(kb_dir: str, magpie_bin: str, profile: Optional[topics_mod.Profile] = None,
              base_id: Optional[str] = None) -> str:
    flag = _base_flag(base_id)
    return """# Magpie knowledge-base terminal

This session was opened from Magpie's menu bar. Its job is to answer questions
from the person's knowledge base, a folder of notes Magpie filed from links and
videos:

    {kb}
{named}
Use the `{skill}` skill (`/{skill}`) whenever a question can be answered from
the knowledge base: it says how the folder is laid out and how to search it.
Answer from the notes, name the note each fact came from, and say plainly when
the knowledge base does not hold the answer.

Rules:

- The notes are the person's record. Never edit, move or delete a file under
  the knowledge base unless the person asks for that exact change.
- To file a new link or video, run `{bin} ingest <link or file>{flag}`; never write a
  note by hand.
- After the person edits notes by hand, `{bin} reindex{flag}` rebuilds the front page
  and topic pages.
""".format(kb=kb_dir, bin=magpie_bin, skill=SKILL_NAME, flag=flag, named=_named(profile))


def _topic_lines(profile: Optional[topics_mod.Profile]) -> str:
    p = profile if profile is not None else topics_mod.builtin_profile()
    return "The {count} topics are\n  in `index.md`: {slugs}.".format(
        count=topics_mod.count_word(len(p.topics)), slugs=", ".join("`%s`" % s for s in p.slugs))


def skill_md(kb_dir: str, magpie_bin: str, profile: Optional[topics_mod.Profile] = None,
             base_id: Optional[str] = None) -> str:
    flag = _base_flag(base_id)
    return """---
name: {skill}
description: Search and read the person's Magpie knowledge base (notes filed from articles and videos) to answer a question from it. Use for any question about what the person has saved, read or watched, or when they ask to check, find, list or summarise notes.
---

# Check the Magpie knowledge base

The knowledge base is `{kb}`.

## Layout

- `index.md`: the front page, every note with its one-line summary, newest first.
- `topics/<topic>.md`: one page per topic listing its notes. {topics}
- `notes/<date>-<slug>.md`: one note per filed source. Front matter holds
  `title`, `source` (the link or file), `kind` (article or video), `ingested`,
  `topics` and `summary`; newer notes may add `vendors`, `models`, `tools`,
  `tags` and `baseline` (how the item relates to `baseline.md`); YouTube notes
  add `youtube_id`, `channel`, `duration` and `upload_date`. The body has
  `## Summary`, `## Why it matters` and the key points.
- `notes/<date>-<slug>.transcript.md`: a video's full transcript, beside its note.
- `notes/<date>-<slug>.source.md`: an article's full extracted text, beside its note.
- `notes/<date>-<slug>-frames/`: every frame cut from the video, full size.
- `archive/<stem>/`: notes the person set aside as duplicates, with their files. Not part of the library; never cite them.
- `baseline.md`: "where we are today", the page written from the team film.

## How to answer

1. Search first, with a few plain words (every word must appear in a note):

       {bin} search <words> --json --limit 20{flag}

   It prints `{{"terms": [...], "results": [{{"title", "path", "hits", "line"}}]}}`,
   best match first, and exits 1 when nothing matches. Try fewer or other
   words before concluding the knowledge base is silent.
2. For a broad question ("what do I have on X", "what did I save this week"),
   read `index.md` or the topic page instead of searching.
3. Read the notes the search found. Read a transcript only when the note's
   summary does not answer the question; transcripts are long, so search inside
   them with Grep rather than reading them whole.
4. Answer in plain words, naming each note you used by its title (and its
   source link when the person may want to open it). If nothing answers the
   question, say so.

Read only. Never edit, move or delete anything under `{kb}` unless the person
asks for that exact change.
""".format(kb=kb_dir, bin=magpie_bin, skill=SKILL_NAME, flag=flag, topics=_topic_lines(profile))


def launch_script(workspace: str, claude: str) -> str:
    q = shlex.quote
    return """#!/bin/bash
# Written by `magpie terminal`; rewritten on every launch.
cd {ws} || exit 1
unset ANTHROPIC_API_KEY
clear
exec {claude} --permission-mode auto
""".format(ws=q(workspace), claude=q(claude))


def settings_json(kb_dir: str) -> str:
    """The workspace's project settings: the knowledge base as a working folder."""
    return json.dumps({"permissions": {"additionalDirectories": [kb_dir]}}, indent=2) + "\n"


def _write(path: Path, text: str, mode: Optional[int] = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    if mode is not None:
        os.chmod(str(tmp), mode)
    os.replace(str(tmp), str(path))


def prepare(kb_dir: str, claude: str, workspace: Optional[Path] = None,
            magpie_bin: Optional[str] = None, profile: Optional[topics_mod.Profile] = None,
            base_id: Optional[str] = None) -> Path:
    """Write the workspace's managed files and return the launch script's path.

    `base_id` names the knowledge base the session's commands carry as `--base`; None (a raw
    folder) leaves them on the current knowledge base, as before knowledge bases were listed."""
    ws = workspace if workspace is not None else workspace_dir(base_id)
    bin_path = magpie_bin if magpie_bin is not None else shlex.quote(str(BIN))
    _write(ws / "CLAUDE.md", claude_md(kb_dir, bin_path, profile, base_id))
    _write(ws / ".claude" / "skills" / SKILL_NAME / "SKILL.md", skill_md(kb_dir, bin_path, profile, base_id))
    _write(ws / ".claude" / "settings.json", settings_json(kb_dir))
    script = ws / SCRIPT_NAME
    _write(script, launch_script(str(ws), claude), mode=0o755)
    return script
