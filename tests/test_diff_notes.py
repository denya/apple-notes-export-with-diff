"""Tests for Apple Notes diff functionality."""

import time

from scripts.diff_notes import diff_exports, is_note_modified
from scripts.models import Export


class TestNoChanges:
    def test_no_changes_same_export(self, export_v1: Export) -> None:
        diff = diff_exports(export_v1, export_v1)
        assert diff.summary.notes_added == 0
        assert diff.summary.notes_modified == 0
        assert diff.summary.notes_removed == 0
        assert diff.summary.folders_added == 0
        assert diff.summary.folders_removed == 0


class TestAddedNotes:
    def test_added_notes(self, export_v1: Export, export_v2: Export) -> None:
        diff = diff_exports(export_v1, export_v2)
        assert diff.summary.notes_added == 2
        assert len(diff.notes.added) == 2
        added_uuids = {n.uuid for n in diff.notes.added}
        assert "note-uuid-006" in added_uuids
        assert "note-uuid-007" in added_uuids

    def test_added_note_has_full_content(self, export_v1: Export, export_v2: Export) -> None:
        diff = diff_exports(export_v1, export_v2)
        added_note = next(n for n in diff.notes.added if n.uuid == "note-uuid-006")
        assert "Build a diff tracker" in added_note.plaintext
        assert added_note.title == "New Project Ideas"


class TestRemovedNotes:
    def test_removed_notes(self, export_v1: Export, export_v2: Export) -> None:
        diff = diff_exports(export_v1, export_v2)
        assert diff.summary.notes_removed == 1
        assert len(diff.notes.removed) == 1
        assert diff.notes.removed[0].uuid == "note-uuid-004"

    def test_removed_note_preserves_content(self, export_v1: Export, export_v2: Export) -> None:
        diff = diff_exports(export_v1, export_v2)
        removed_note = diff.notes.removed[0]
        assert removed_note.title == "Old Note To Delete"
        assert "This note will be deleted" in removed_note.plaintext


class TestModifiedNotes:
    def test_modified_notes_content_change(self, export_v1: Export, export_v2: Export) -> None:
        diff = diff_exports(export_v1, export_v2)
        modified_uuids = {m.after.uuid for m in diff.notes.modified}
        assert "note-uuid-002" in modified_uuids

    def test_modified_includes_before_and_after(self, export_v1: Export, export_v2: Export) -> None:
        diff = diff_exports(export_v1, export_v2)
        mod = next(m for m in diff.notes.modified if m.after.uuid == "note-uuid-002")
        assert mod.before.title == "Meeting Notes"
        assert mod.after.title == "Meeting Notes - Updated"
        assert "action items" not in mod.before.plaintext
        assert "action items" in mod.after.plaintext


class TestNoteMoved:
    def test_note_moved_folder(self, export_v1: Export, export_v2: Export) -> None:
        diff = diff_exports(export_v1, export_v2)
        modified_uuids = {m.after.uuid for m in diff.notes.modified}
        assert "note-uuid-005" in modified_uuids
        mod = next(m for m in diff.notes.modified if m.after.uuid == "note-uuid-005")
        assert mod.before.folder == "Inbox"
        assert mod.after.folder == "Work"


class TestFolderChanges:
    def test_folder_added(self, export_v1: Export, export_v2: Export) -> None:
        diff = diff_exports(export_v1, export_v2)
        assert diff.summary.folders_added == 1
        assert len(diff.folders.added) == 1
        assert diff.folders.added[0].name == "Travel"

    def test_folder_removed(self, export_v1: Export, export_v2: Export) -> None:
        diff = diff_exports(export_v1, export_v2)
        assert diff.summary.folders_removed == 2
        removed_names = {f.name for f in diff.folders.removed}
        assert "Archive" in removed_names
        assert "OldFolder" in removed_names


class TestEmptyExports:
    def test_empty_to_populated(self, empty_export: Export, export_v1: Export) -> None:
        diff = diff_exports(empty_export, export_v1)
        assert diff.summary.notes_added == 5
        assert diff.summary.notes_removed == 0
        assert diff.summary.notes_modified == 0

    def test_populated_to_empty(self, export_v1: Export, empty_export: Export) -> None:
        diff = diff_exports(export_v1, empty_export)
        assert diff.summary.notes_added == 0
        assert diff.summary.notes_removed == 5
        assert diff.summary.notes_modified == 0

    def test_empty_to_empty(self, empty_export: Export) -> None:
        diff = diff_exports(empty_export, empty_export)
        assert diff.summary.notes_added == 0
        assert diff.summary.notes_removed == 0
        assert diff.summary.notes_modified == 0


class TestLargeExport:
    def test_large_export_performance(self, large_export: Export) -> None:
        modified_export = Export.from_json(
            {
                "notes": {
                    k: {**v.model_dump(), "plaintext": v.plaintext + " modified"}
                    if int(k) % 100 == 0
                    else v.model_dump()
                    for k, v in large_export.notes.items()
                },
                "folders": {k: v.model_dump() for k, v in large_export.folders.items()},
            }
        )
        start = time.time()
        diff = diff_exports(large_export, modified_export)
        elapsed = time.time() - start
        assert elapsed < 5.0, f"Diff took {elapsed:.2f}s, expected < 5s"
        assert diff.summary.notes_modified == 55


class TestDiffOutputFormat:
    def test_diff_output_json_schema(self, export_v1: Export, export_v2: Export) -> None:
        diff = diff_exports(export_v1, export_v2)
        assert hasattr(diff, "timestamp")
        assert hasattr(diff, "summary")
        assert hasattr(diff, "notes")
        assert hasattr(diff, "folders")

    def test_diff_serializable_to_json(self, export_v1: Export, export_v2: Export) -> None:
        diff = diff_exports(export_v1, export_v2)
        json_str = diff.model_dump_json()
        assert json_str is not None
        assert len(json_str) > 0


class TestFullContentPreserved:
    def test_full_content_in_added(self, export_v1: Export, export_v2: Export) -> None:
        diff = diff_exports(export_v1, export_v2)
        for note in diff.notes.added:
            assert note.plaintext is not None
            assert len(note.plaintext) > 0

    def test_full_content_in_modified(self, export_v1: Export, export_v2: Export) -> None:
        diff = diff_exports(export_v1, export_v2)
        for mod in diff.notes.modified:
            assert mod.before.plaintext is not None
            assert mod.after.plaintext is not None

    def test_full_content_in_removed(self, export_v1: Export, export_v2: Export) -> None:
        diff = diff_exports(export_v1, export_v2)
        for note in diff.notes.removed:
            assert note.plaintext is not None
            assert len(note.plaintext) > 0


class TestIsNoteModified:
    def test_same_note_not_modified(self, export_v1: Export) -> None:
        note = list(export_v1.notes.values())[0]
        assert not is_note_modified(note, note)

    def test_different_plaintext_is_modified(self, export_v1: Export) -> None:
        note = list(export_v1.notes.values())[0]
        modified = note.model_copy(update={"plaintext": "different content"})
        assert is_note_modified(note, modified)

    def test_different_title_is_modified(self, export_v1: Export) -> None:
        note = list(export_v1.notes.values())[0]
        modified = note.model_copy(update={"title": "Different Title"})
        assert is_note_modified(note, modified)

    def test_different_folder_is_modified(self, export_v1: Export) -> None:
        note = list(export_v1.notes.values())[0]
        modified = note.model_copy(update={"folder": "Different Folder"})
        assert is_note_modified(note, modified)


class TestNullHandling:
    """Test handling of null values in export data."""

    def test_note_with_null_plaintext(self) -> None:
        """Notes with null plaintext should load with empty string."""
        data = {
            "notes": {
                "1": {
                    "uuid": "test-uuid-001",
                    "title": "Encrypted Note",
                    "folder": "Secure",
                    "plaintext": None,
                    "creation_time": "2025-01-01 10:00:00 +0100",
                    "modify_time": "2025-01-01 10:00:00 +0100",
                }
            },
            "folders": {},
        }

        export = Export.from_json(data)
        note = export.notes["1"]

        assert note.uuid == "test-uuid-001"
        assert note.plaintext == ""

    def test_note_with_multiple_null_fields(self) -> None:
        """Notes with multiple null string fields should handle gracefully."""
        data = {
            "notes": {
                "1": {
                    "uuid": None,
                    "title": None,
                    "folder": None,
                    "plaintext": None,
                    "creation_time": None,
                    "modify_time": None,
                }
            },
            "folders": {},
        }

        export = Export.from_json(data)
        note = export.notes["1"]

        assert note.uuid == ""
        assert note.title == ""
        assert note.plaintext == ""
