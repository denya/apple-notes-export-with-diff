"""Pytest fixtures for Apple Notes diff tests."""

import json
from pathlib import Path

import pytest

from scripts.models import Export

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def export_v1_path() -> Path:
    return FIXTURES_DIR / "export_v1.json"


@pytest.fixture
def export_v2_path() -> Path:
    return FIXTURES_DIR / "export_v2.json"


@pytest.fixture
def export_v1(export_v1_path: Path) -> Export:
    with open(export_v1_path) as f:
        data = json.load(f)
    return Export.from_json(data)


@pytest.fixture
def export_v2(export_v2_path: Path) -> Export:
    with open(export_v2_path) as f:
        data = json.load(f)
    return Export.from_json(data)


@pytest.fixture
def empty_export() -> Export:
    return Export.from_json({"notes": {}, "folders": {}})


@pytest.fixture
def large_export() -> Export:
    """Create a large export with 5000+ notes for performance testing."""
    notes = {}
    folders = {}

    for i in range(10):
        folders[str(i)] = {
            "uuid": f"folder-uuid-{i:04d}",
            "primary_key": i,
            "name": f"Folder {i}",
            "account": "iCloud",
            "account_id": 2,
            "parent_folder_id": None,
        }

    for i in range(5500):
        folder_idx = i % 10
        notes[str(i)] = {
            "uuid": f"note-uuid-{i:06d}",
            "title": f"Note {i}",
            "folder": f"Folder {folder_idx}",
            "plaintext": f"Content of note {i}. " * 10,
            "creation_time": "2025-01-01 10:00:00 +0100",
            "modify_time": "2025-01-01 10:00:00 +0100",
        }

    return Export.from_json({"notes": notes, "folders": folders})
