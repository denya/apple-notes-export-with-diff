import sqlite3
from pathlib import Path

from notes_parser.notestore import AppleNoteStore
from notes_parser.versions import AppleNoteStoreVersion


def create_db(path: Path, create_columns: bool = True) -> None:
    conn = sqlite3.connect(path)
    cur = conn.cursor()
    cur.execute("CREATE TABLE IF NOT EXISTS ZICNOTEDATA (Z_PK INTEGER)")
    if create_columns:
        cur.execute(
            "CREATE TABLE IF NOT EXISTS ZICCLOUDSYNCINGOBJECT (Z_PK INTEGER, ZGENERATION VARCHAR)"
        )
    conn.commit()
    conn.close()


def test_guess_ios_version_ios17(tmp_path: Path) -> None:
    db_path = tmp_path / "NoteStore.sqlite"
    create_db(db_path, create_columns=True)
    version = AppleNoteStore.guess_ios_version(db_path)
    assert version.version_number == AppleNoteStoreVersion.IOS_VERSION_17


def test_guess_ios_version_legacy(tmp_path: Path) -> None:
    db_path = tmp_path / "notes.sqlite"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE IF NOT EXISTS ZNOTE (Z_PK INTEGER)")
    conn.commit()
    conn.close()
    version = AppleNoteStore.guess_ios_version(db_path)
    assert version.version_number == AppleNoteStoreVersion.IOS_LEGACY_VERSION


def test_guess_ios_version_missing_database_is_unknown(tmp_path: Path) -> None:
    db_path = tmp_path / "does_not_exist.sqlite"
    version = AppleNoteStore.guess_ios_version(db_path)
    assert version.version_number == AppleNoteStoreVersion.IOS_VERSION_UNKNOWN
    assert not db_path.exists()
