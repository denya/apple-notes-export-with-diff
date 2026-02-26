"""Core diff logic for Apple Notes exports."""

import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

from .models import (
    DiffResult,
    DiffSummary,
    Export,
    FoldersDiff,
    ModifiedNote,
    Note,
    NotesDiff,
)

# Paths - exports stored outside this repo
PROJECT_ROOT = Path(__file__).parent.parent
REPO_ROOT = PROJECT_ROOT.parent  # ai-apple-notes-sync folder
EXPORTS_DIR = REPO_ROOT / "exports"
LATEST_DIR = EXPORTS_DIR / "latest"
DIFFS_DIR = EXPORTS_DIR / "diffs"
MD_DIR = EXPORTS_DIR / "markdown"
NOTES_DIR = Path.home() / "Library/Group Containers/group.com.apple.notes"


def load_export(json_path: Path) -> Export:
    """Load an export from a JSON file."""
    with open(json_path, encoding="utf-8") as f:
        data = json.load(f)
    return Export.from_json(data)


def parse_note_time(time_str: str) -> float | None:
    """Parse Apple Notes timestamp to Unix timestamp."""
    if not time_str:
        return None
    # Format: "2025-01-01 10:00:00 +0100"
    try:
        match = re.match(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s*([+-]\d{4})?", time_str)
        if match:
            dt_str = match.group(1)
            dt = datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
            return dt.timestamp()
    except ValueError:
        pass
    return None


def sanitize_filename(name: str) -> str:
    """Sanitize a string for use as filename."""
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    name = re.sub(r"\s+", " ", name).strip()
    if len(name) > 100:
        name = name[:100]
    return name or "Untitled"


def generate_markdown_files(export: Export, output_dir: Path | None = None) -> int:
    """Generate individual markdown files for each note with proper timestamps."""
    if output_dir is None:
        output_dir = MD_DIR

    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    count = 0
    for note in export.notes.values():
        folder_name = sanitize_filename(note.folder) if note.folder else "Uncategorized"
        folder_path = output_dir / folder_name
        folder_path.mkdir(parents=True, exist_ok=True)

        title = sanitize_filename(note.title) if note.title else "Untitled"
        short_uuid = note.uuid[:8] if note.uuid else ""
        filename = f"{title} [{short_uuid}].md"
        file_path = folder_path / filename

        # Write markdown content with YAML frontmatter
        safe_title = note.title.replace('"', '\\"')
        frontmatter = f"""---
title: "{safe_title}"
uuid: {note.uuid}
folder: "{note.folder}"
created: {note.creation_time}
modified: {note.modify_time}
---

"""
        content = f"{frontmatter}# {note.title}\n\n{note.plaintext}"
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(content)

        modify_ts = parse_note_time(note.modify_time)
        if modify_ts:
            os.utime(file_path, (modify_ts, modify_ts))

        count += 1

    return count


def find_latest_export() -> Path | None:
    """Find the most recent export JSON file."""
    notes_rip = LATEST_DIR / "notes_rip"
    if not notes_rip.exists():
        return None

    json_dir = notes_rip / "json"
    if not json_dir.exists():
        return None

    json_files = list(json_dir.glob("*.json"))
    if not json_files:
        return None

    return json_files[0]


def diff_notes(old: Export, new: Export) -> NotesDiff:
    """Compare notes between two exports."""
    old_notes = {n.uuid: n for n in old.notes.values()}
    new_notes = {n.uuid: n for n in new.notes.values()}

    old_uuids = set(old_notes.keys())
    new_uuids = set(new_notes.keys())

    added = [new_notes[uuid] for uuid in new_uuids - old_uuids]
    removed = [old_notes[uuid] for uuid in old_uuids - new_uuids]

    modified = []
    for uuid in old_uuids & new_uuids:
        old_note = old_notes[uuid]
        new_note = new_notes[uuid]

        if is_note_modified(old_note, new_note):
            modified.append(ModifiedNote(before=old_note, after=new_note))

    return NotesDiff(added=added, modified=modified, removed=removed)


def is_note_modified(old: Note, new: Note) -> bool:
    """Check if a note text content was modified."""
    if old.plaintext != new.plaintext:
        return True
    if old.title != new.title:
        return True
    return old.folder != new.folder


def diff_folders(old: Export, new: Export) -> FoldersDiff:
    """Compare folders between two exports."""
    old_folders = {f.uuid: f for f in old.folders.values()}
    new_folders = {f.uuid: f for f in new.folders.values()}

    old_uuids = set(old_folders.keys())
    new_uuids = set(new_folders.keys())

    added = [new_folders[uuid] for uuid in new_uuids - old_uuids]
    removed = [old_folders[uuid] for uuid in old_uuids - new_uuids]

    return FoldersDiff(added=added, removed=removed)


def diff_exports(old: Export, new: Export) -> DiffResult:
    """Generate a complete diff between two exports."""
    notes_diff = diff_notes(old, new)
    folders_diff = diff_folders(old, new)

    summary = DiffSummary(
        notes_added=len(notes_diff.added),
        notes_modified=len(notes_diff.modified),
        notes_removed=len(notes_diff.removed),
        folders_added=len(folders_diff.added),
        folders_removed=len(folders_diff.removed),
    )

    return DiffResult(
        timestamp=datetime.now(),
        previous_export="previous",
        current_export="current",
        summary=summary,
        notes=notes_diff,
        folders=folders_diff,
    )


def run_export() -> Path | None:
    """Run the Ruby notes parser to generate a fresh export."""
    print("Running Apple Notes export (Python)...")

    from notes_parser.backup import AppleBackup
    from notes_parser.exporter import ExportOptions, export_notes

    LATEST_DIR.mkdir(parents=True, exist_ok=True)

    options = ExportOptions(
        backup_type=AppleBackup.MAC_BACKUP_TYPE,
        target_directory=NOTES_DIR,
        output_directory=LATEST_DIR,
        one_output_folder=True,
        individual_files=True,
    )

    exported_json = export_notes(options)
    if exported_json is None:
        print("Export failed.")
        return None
    print("Export complete.")
    return exported_json


def save_diff(diff: DiffResult, old_path: str, new_path: str) -> Path:
    """Save diff result to JSON file."""
    DIFFS_DIR.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    diff_path = DIFFS_DIR / f"{timestamp}.json"

    diff.previous_export = old_path
    diff.current_export = new_path

    with open(diff_path, "w", encoding="utf-8") as f:
        f.write(diff.model_dump_json(indent=2))

    return diff_path


def print_summary(diff: DiffResult) -> None:
    """Print a human-readable summary of the diff."""
    s = diff.summary
    print("\nDiff Summary:")
    print(f"  Notes added:    {s.notes_added}")
    print(f"  Notes modified: {s.notes_modified}")
    print(f"  Notes removed:  {s.notes_removed}")
    print(f"  Folders added:  {s.folders_added}")
    print(f"  Folders removed: {s.folders_removed}")

    if diff.notes.added:
        print("\nAdded notes:")
        for note in diff.notes.added[:5]:
            print(f"  + {note.folder}/{note.title}")
        if len(diff.notes.added) > 5:
            print(f"  ... and {len(diff.notes.added) - 5} more")

    if diff.notes.modified:
        print("\nModified notes:")
        for mod in diff.notes.modified[:5]:
            print(f"  ~ {mod.after.folder}/{mod.after.title}")
        if len(diff.notes.modified) > 5:
            print(f"  ... and {len(diff.notes.modified) - 5} more")

    if diff.notes.removed:
        print("\nRemoved notes:")
        for note in diff.notes.removed[:5]:
            print(f"  - {note.folder}/{note.title}")
        if len(diff.notes.removed) > 5:
            print(f"  ... and {len(diff.notes.removed) - 5} more")


def main(markdown_output_dir: Path | None = None) -> int:
    """Main entry point for diff command."""
    markdown_dir = markdown_output_dir or MD_DIR
    prev_export_path = find_latest_export()

    if prev_export_path is None:
        print("No previous export found. Running initial export...")
        new_path = run_export()
        if new_path is None:
            return 1
        export = load_export(new_path)
        md_count = generate_markdown_files(export, output_dir=markdown_dir)
        print(f"Generated {md_count} markdown files in {markdown_dir}")
        print("Initial export complete. Run again to generate diff.")
        return 0

    print(f"Loading previous export: {prev_export_path}")
    prev_export = load_export(prev_export_path)
    prev_path_str = str(prev_export_path)

    backup_dir = EXPORTS_DIR / "backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    backup_path = backup_dir / f"export_{timestamp}.json"
    shutil.copy(prev_export_path, backup_path)

    new_export_path = run_export()
    if new_export_path is None:
        print("Export failed.")
        return 1

    print(f"Loading new export: {new_export_path}")
    new_export = load_export(new_export_path)

    md_count = generate_markdown_files(new_export, output_dir=markdown_dir)
    print(f"Generated {md_count} markdown files in {markdown_dir}")

    diff = diff_exports(prev_export, new_export)

    diff_path = save_diff(diff, prev_path_str, str(new_export_path))
    print(f"\nDiff saved to: {diff_path}")

    print_summary(diff)

    total_changes = (
        diff.summary.notes_added
        + diff.summary.notes_modified
        + diff.summary.notes_removed
        + diff.summary.folders_added
        + diff.summary.folders_removed
    )
    if total_changes == 0:
        backup_path.unlink()
        print("\nNo changes detected. Backup removed.")

    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export Apple Notes and generate diff output.")
    parser.add_argument(
        "--markdown-output-dir",
        dest="markdown_output_dir",
        help="Output directory for generated markdown files",
    )
    args = parser.parse_args()
    markdown_output_dir = Path(args.markdown_output_dir) if args.markdown_output_dir else None
    sys.exit(main(markdown_output_dir=markdown_output_dir))
