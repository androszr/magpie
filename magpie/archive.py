"""Put one note away: the note and every file filed with it move, whole, into its own folder
under `<kb>/archive/`. Nothing is deleted, copied or overwritten. No reindex and no analytics
here: the command does both."""
from __future__ import annotations

import json
import os
import signal
from datetime import datetime
from pathlib import Path
from typing import List, NamedTuple, Optional

from magpie import kb as kb_mod
from magpie import kb_index

ARCHIVE_DIR = "archive"
MANIFEST = ".magpie-archive.json"

_rename = os.rename


class ArchiveResult(NamedTuple):
    status: str            # archived | refused | failed
    reason: str            # none | no_such_note | not_a_note | same_note | kb_busy | move_failed | partly_moved
    folder: Optional[Path]
    moved: List[str]       # names now in the archive folder
    left: List[str]        # names still, or back, in notes/
    warnings: List[str]


def _refuse(reason: str) -> ArchiveResult:
    return ArchiveResult("refused", reason, None, [], [], [])


def _check(notes: Path, given) -> Optional[str]:
    """None when `given` is a real note file directly inside notes/, else the refusal reason."""
    p = Path(str(given)).expanduser()
    if not p.exists():
        return "no_such_note"
    p = p.resolve()
    if (p.parent != notes or not p.is_file() or not p.name.endswith(".md") or p.name.startswith(".")
            or kb_mod.is_transcript(p.name) or kb_mod.is_source(p.name)):
        return "not_a_note"
    return None


def archive_note(kb_dir, note_path, keep=None) -> ArchiveResult:
    kb = Path(str(kb_dir)).expanduser()
    notes = (kb / "notes").resolve()
    bad = _check(notes, note_path)
    if bad:
        return _refuse(bad)
    note = Path(str(note_path)).expanduser().resolve()
    if keep is not None:
        bad = _check(notes, keep)
        if bad:
            return _refuse(bad)
        if Path(str(keep)).expanduser().resolve() == note:
            return _refuse("same_note")
    try:
        with kb_index._Lock(kb / kb_index.LOCK_NAME, kb_index.LOCK_SECONDS):
            return _archive_locked(kb, notes, note, keep)
    except kb_index.KbLockTimeout:
        return ArchiveResult("failed", "kb_busy", None, [], [], [])


def _archive_locked(kb: Path, notes: Path, note: Path, keep) -> ArchiveResult:
    stem = note.name[:-3]
    family = kb_mod.note_family(notes, stem)
    names = [p.name for p in family]
    root = kb / ARCHIVE_DIR
    folder = None
    try:
        root.mkdir(exist_ok=True)
        for n in range(1, 100):
            name = stem if n == 1 else "%s-%d" % (stem, n)
            try:
                os.mkdir(str(root / name))
            except FileExistsError:
                continue
            folder = root / name
            break
    except OSError:
        return ArchiveResult("failed", "move_failed", None, [], names, [])
    if folder is None:
        return ArchiveResult("failed", "move_failed", None, [], names, [])

    moved: List[Path] = []
    old_mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM, signal.SIGINT})
    try:
        try:
            for src in family:
                dest = folder / src.name
                if os.path.lexists(str(dest)):
                    raise FileExistsError(str(dest))
                _rename(str(src), str(dest))
                moved.append(src)
        except OSError:
            stuck: List[Path] = []
            for src in reversed(moved):
                try:
                    if os.path.lexists(str(src)):
                        raise FileExistsError(str(src))
                    _rename(str(folder / src.name), str(src))
                except OSError:
                    stuck.append(src)
            if stuck:
                stuck_names = {s.name for s in stuck}
                return ArchiveResult("failed", "partly_moved", folder,
                                     [n for n in names if n in stuck_names],
                                     [n for n in names if n not in stuck_names], [])
            try:
                os.rmdir(str(folder))
            except OSError:
                pass
            return ArchiveResult("failed", "move_failed", None, [], names, [])
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, old_mask)

    warnings: List[str] = []
    manifest = {"schema": 1, "archived_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "from": "notes", "kept": ("notes/%s" % Path(str(keep)).name) if keep else None,
                "items": names}
    try:
        with open(str(folder / MANIFEST), "x", encoding="utf-8") as fh:
            fh.write(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    except OSError:
        warnings.append("manifest_not_written")
    return ArchiveResult("archived", "none", folder, names, [], warnings)
