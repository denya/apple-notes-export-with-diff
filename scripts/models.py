"""Data models for Apple Notes export diffing."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class Note(BaseModel):
    """Represents a single Apple Note - text content focused."""

    uuid: str
    title: str
    folder: str
    plaintext: str = ""
    creation_time: str = ""
    modify_time: str = ""

    @classmethod
    def from_export(cls, data: dict[str, Any]) -> "Note":
        """Create Note from raw export JSON."""
        return cls(
            uuid=data.get("uuid") or "",
            title=data.get("title") or "",
            folder=data.get("folder") or "",
            plaintext=data.get("plaintext") or "",
            creation_time=data.get("creation_time") or "",
            modify_time=data.get("modify_time") or "",
        )


class Folder(BaseModel):
    """Represents an Apple Notes folder."""

    uuid: str
    primary_key: int
    name: str
    account: str
    account_id: int
    parent_folder_id: int | None = None

    @classmethod
    def from_export(cls, data: dict[str, Any]) -> "Folder":
        """Create Folder from raw export JSON."""
        return cls(
            uuid=data.get("uuid") or "",
            primary_key=data.get("primary_key", 0),
            name=data.get("name") or "",
            account=data.get("account") or "",
            account_id=data.get("account_id", 0),
            parent_folder_id=data.get("parent_folder_id"),
        )


class ModifiedNote(BaseModel):
    """A note that was modified between exports."""

    before: Note
    after: Note


class NotesDiff(BaseModel):
    """Diff results for notes."""

    added: list[Note] = Field(default_factory=list)
    modified: list[ModifiedNote] = Field(default_factory=list)
    removed: list[Note] = Field(default_factory=list)


class FoldersDiff(BaseModel):
    """Diff results for folders."""

    added: list[Folder] = Field(default_factory=list)
    removed: list[Folder] = Field(default_factory=list)


class DiffSummary(BaseModel):
    """Summary counts for a diff."""

    notes_added: int = 0
    notes_modified: int = 0
    notes_removed: int = 0
    folders_added: int = 0
    folders_removed: int = 0


class DiffResult(BaseModel):
    """Complete diff result between two exports."""

    timestamp: datetime
    previous_export: str
    current_export: str
    summary: DiffSummary
    notes: NotesDiff
    folders: FoldersDiff


class Export(BaseModel):
    """Represents a full Apple Notes export."""

    version: str = ""
    file_path: str = ""
    backup_type: int = 0
    notes: dict[str, Note] = Field(default_factory=dict)
    folders: dict[str, Folder] = Field(default_factory=dict)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Export":
        """Load Export from raw JSON data."""
        notes = {}
        for key, note_data in data.get("notes", {}).items():
            notes[key] = Note.from_export(note_data)

        folders = {}
        for key, folder_data in data.get("folders", {}).items():
            folders[key] = Folder.from_export(folder_data)

        return cls(
            version=data.get("version", ""),
            file_path=data.get("file_path", ""),
            backup_type=data.get("backup_type", 0),
            notes=notes,
            folders=folders,
        )
