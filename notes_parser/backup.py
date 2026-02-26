"""Backup handling for Apple Notes parser."""

from __future__ import annotations

import logging
import plistlib
import shutil
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes

from .crypto import AppleDecrypter
from .versions import AppleNoteStoreVersion


@dataclass
class AppleStoredFileResult:
    original_filepath: str | None = None
    original_filename: str | None = None
    storage_filepath: Path | None = None

    def has_paths(self) -> bool:
        return bool(self.original_filepath and self.original_filename and self.storage_filepath)

    def exists(self) -> bool:
        return bool(self.storage_filepath and self.storage_filepath.exists())

    def backup_location(self) -> Path | None:
        return self.storage_filepath

    def filepath(self) -> str | None:
        return self.original_filepath

    def filename(self) -> str | None:
        return self.original_filename


class AppleBackup:
    HASHED_BACKUP_TYPE = 1
    LOGICAL_BACKUP_TYPE = 2
    SINGLE_FILE_BACKUP_TYPE = 3
    PHYSICAL_BACKUP_TYPE = 4
    MAC_BACKUP_TYPE = 5

    def __init__(
        self,
        root_folder: Path,
        backup_type: int,
        output_folder: Path,
        decrypter: AppleDecrypter | None = None,
    ) -> None:
        self.root_folder = root_folder
        self.type = backup_type
        self.output_folder = output_folder
        self.logger = logging.getLogger("notes_parser")
        self.note_stores: list[Any] = []
        self.note_store_modern_location = self.output_folder / "NoteStore.sqlite"
        self.note_store_legacy_location = self.output_folder / "notes.sqlite"
        self.note_store_temporary_location = self.output_folder / "test.sqlite"
        self.decrypter = decrypter or AppleDecrypter()
        self.decrypter.logger = self.logger
        self.range_start = 0
        self.range_end = int(time.time())
        self.retain_order = False
        self.uses_account_folder = self.check_for_accounts_folder()

    def set_range_start(self, range_start: int) -> None:
        self.range_start = range_start
        for store in self.note_stores:
            store.range_start = range_start

    def set_range_end(self, range_end: int) -> None:
        self.range_end = range_end
        for store in self.note_stores:
            store.range_end = range_end

    def create_and_add_notestore(self, location: Path, version: AppleNoteStoreVersion) -> None:
        from .notestore import AppleNoteStore

        store = AppleNoteStore(location, version)
        store.backup = self
        self.note_stores.append(store)
        self.logger.debug("Guessed Notes Version: %s", version)
        print(f"Guessed Notes Version: {version}")

    def valid(self) -> bool:
        raise NotImplementedError

    def copy_notes_database(self, filepath: Path, destination: Path) -> bool:
        try:
            shutil.copy(filepath, destination)
            wal = filepath.with_name(filepath.name + "-wal")
            shm = filepath.with_name(filepath.name + "-shm")
            if wal.exists():
                shutil.copy(wal, self.output_folder)
            if shm.exists():
                shutil.copy(shm, self.output_folder)
            return True
        except Exception as exc:
            self.logger.error("Failed to copy %s or journals: %s", filepath, exc)
            try:
                if destination.exists():
                    destination.unlink()
            except Exception:
                pass
            return False

    def strip_account_path(self, pathstring: str) -> str:
        if not isinstance(pathstring, str):
            return ""
        if not pathstring.startswith("Accounts/"):
            return pathstring
        return pathstring.replace(pathstring.split("/")[1] + "/", "", 1)

    def check_for_accounts_folder(self) -> bool:
        return True

    def find_valid_file_path(self, possibilities: list[str]) -> AppleStoredFileResult | None:
        if not isinstance(possibilities, list):
            return None
        if self.type == self.SINGLE_FILE_BACKUP_TYPE:
            return None
        for possibility in possibilities:
            if not self.uses_account_folder and possibility.startswith("Accounts/"):
                possibility = self.strip_account_path(possibility)
            pathname = self.get_real_file_path(possibility)
            if pathname and pathname.exists():
                result = AppleStoredFileResult()
                result.original_filepath = possibility
                result.original_filename = Path(possibility).name
                result.storage_filepath = pathname
                return result
        return None

    def get_real_file_path(self, filename: str) -> Path | None:
        raise NotImplementedError

    def back_up_file(
        self,
        filepath_on_phone: str,
        filename_on_phone: str,
        filepath_on_disk: Path,
        is_password_protected: bool = False,
        password: str | None = None,
        salt: bytes | None = None,
        iterations: int | None = None,
        key: bytes | None = None,
        iv: bytes | None = None,
        tag: bytes | None = None,
    ) -> Path | None:
        if not filepath_on_disk or not filename_on_phone:
            return None
        if not filepath_on_disk.exists():
            return None
        phone_filepath = Path(filepath_on_phone)
        file_output_directory = self.output_folder / "files" / phone_filepath.parent
        file_output_directory.mkdir(parents=True, exist_ok=True)
        file_relative_output_path = Path("files") / phone_filepath.parent / filename_on_phone
        target_filepath = file_output_directory / filename_on_phone
        try:
            shutil.copy(filepath_on_disk, target_filepath)
        except Exception:
            self.logger.error("Failed to copy %s", filepath_on_disk)

        if self.type == self.HASHED_BACKUP_TYPE and getattr(self, "is_encrypted", lambda: False)():
            self.decrypt_in_place(phone_filepath.as_posix(), "files/")

        if is_password_protected and password and salt and iterations and key and iv and tag:
            encrypted_data = target_filepath.read_bytes()
            decrypt_result = self.decrypter.decrypt_with_password(
                password,
                salt,
                iterations,
                key,
                iv,
                tag,
                encrypted_data,
                "Apple Backup encrypted file",
            )
            if decrypt_result:
                decrypted_path = Path(str(target_filepath).replace(".encrypted", ""))
                decrypted_path.write_bytes(decrypt_result["plaintext"])
                return Path(str(file_relative_output_path).replace(".encrypted", ""))

        return Path(str(file_relative_output_path).replace(".encrypted", ""))

    def is_sqlite(self, file: Path) -> bool:
        try:
            with open(file, "rb") as handle:
                return handle.read(15) == b"SQLite format 3"
        except Exception:
            return False

    def has_correct_columns(self, file: Path) -> bool:
        try:
            db = sqlite3.connect(file)
            results = db.execute("PRAGMA table_list;").fetchall()
            legacy_columns = {"ZACCOUNT", "ZNOTE", "ZNOTEBODY", "ZSTORE"}
            modern_columns = {"ACHANGE", "ZICCLOUDSYNCINGOBJECT", "ZICLOCATION", "ZICNOTEDATA"}
            for row in results:
                legacy_columns.discard(row[1])
                modern_columns.discard(row[1])
            db.close()
            return not legacy_columns or not modern_columns
        except Exception:
            return False

    def rip_notes(self) -> None:
        for store in self.note_stores:
            store.retain_order = self.retain_order
            store.rip_all_objects()


class AppleBackupMac(AppleBackup):
    def __init__(
        self, root_folder: Path, output_folder: Path, decrypter: AppleDecrypter | None = None
    ) -> None:
        super().__init__(root_folder, AppleBackup.MAC_BACKUP_TYPE, output_folder, decrypter)
        if self.valid():
            print(f"Created a new AppleBackup from Mac backup: {self.root_folder}")
            copy_ok = self.copy_notes_database(
                self.root_folder / "NoteStore.sqlite", self.note_store_modern_location
            )
            if not copy_ok:
                raise RuntimeError(
                    "Failed to copy NoteStore.sqlite from the macOS Notes container. "
                    "Run without sudo and ensure your terminal has Full Disk Access."
                )
            if (
                not self.note_store_modern_location.exists()
                or self.note_store_modern_location.stat().st_size == 0
            ):
                raise RuntimeError(
                    f"Copied NoteStore.sqlite is missing or empty: {self.note_store_modern_location}"
                )
            if not self.has_correct_columns(self.note_store_modern_location):
                raise RuntimeError(
                    "Copied NoteStore.sqlite does not contain expected Apple Notes tables."
                )
            from .notestore import AppleNoteStore

            modern_note_version = AppleNoteStore.guess_ios_version(self.note_store_modern_location)
            modern_note_version.platform = AppleNoteStoreVersion.VERSION_PLATFORM_MAC
            self.create_and_add_notestore(self.note_store_modern_location, modern_note_version)
            self.uses_account_folder = self.check_for_accounts_folder()

    def valid(self) -> bool:
        return (
            self.root_folder.is_dir()
            and (self.root_folder / "NoteStore.sqlite").exists()
            and (self.root_folder / "NotesIndexerState-Modern").exists()
        )

    def check_for_accounts_folder(self) -> bool:
        return (self.root_folder / "Accounts").exists()

    def get_real_file_path(self, filename: str) -> Path | None:
        candidate = self.root_folder / filename
        return candidate if candidate.exists() else None


class AppleBackupFile(AppleBackup):
    def __init__(
        self, root_folder: Path, output_folder: Path, decrypter: AppleDecrypter | None = None
    ) -> None:
        super().__init__(root_folder, AppleBackup.SINGLE_FILE_BACKUP_TYPE, output_folder, decrypter)
        if self.valid():
            print(f"Created a new AppleBackup from single file: {self.root_folder}")
            self.copy_notes_database(self.root_folder, self.note_store_temporary_location)
            if not self.has_correct_columns(self.note_store_temporary_location):
                self.logger.error(
                    "The alleged backup file doesn't have the right columns for a NoteStore database."
                )
                return
            from .notestore import AppleNoteStore

            note_version = AppleNoteStore.guess_ios_version(self.note_store_temporary_location)
            note_store_new_location = (
                self.note_store_modern_location
                if note_version.modern()
                else self.note_store_legacy_location
            )
            shutil.move(self.note_store_temporary_location, note_store_new_location)
            self.create_and_add_notestore(note_store_new_location, note_version)

    def valid(self) -> bool:
        return self.root_folder.is_file() and self.is_sqlite(self.root_folder)

    def get_real_file_path(self, filename: str) -> Path | None:
        return None


class AppleBackupPhysical(AppleBackup):
    def __init__(
        self, root_folder: Path, output_folder: Path, decrypter: AppleDecrypter | None = None
    ) -> None:
        super().__init__(root_folder, AppleBackup.PHYSICAL_BACKUP_TYPE, output_folder, decrypter)
        self.physical_backup_app_folder: Path | None = None
        self.physical_backup_app_uuid = self.find_physical_backup_app_uuid()
        if self.valid():
            print(f"Created a new AppleBackup from physical backup: {self.root_folder}")
            self.physical_backup_app_folder = (
                self.root_folder
                / "private"
                / "var"
                / "mobile"
                / "Containers"
                / "Shared"
                / "AppGroup"
                / self.physical_backup_app_uuid
            )
            self.copy_notes_database(
                self.physical_backup_app_folder / "NoteStore.sqlite",
                self.note_store_modern_location,
            )
            from .notestore import AppleNoteStore

            modern_note_version = AppleNoteStore.guess_ios_version(self.note_store_modern_location)
            self.copy_notes_database(
                self.root_folder
                / "private"
                / "var"
                / "mobile"
                / "Library"
                / "Notes"
                / "notes.sqlite",
                self.note_store_legacy_location,
            )
            legacy_note_version = AppleNoteStore.guess_ios_version(self.note_store_legacy_location)
            self.create_and_add_notestore(self.note_store_modern_location, modern_note_version)
            self.create_and_add_notestore(self.note_store_legacy_location, legacy_note_version)
            self.uses_account_folder = self.check_for_accounts_folder()

    def valid(self) -> bool:
        return self.physical_backup_app_uuid is not None

    def find_physical_backup_app_uuid(self) -> str | None:
        app_folder = (
            self.root_folder / "private" / "var" / "mobile" / "Containers" / "Shared" / "AppGroup"
        )
        if not app_folder.exists():
            return None
        for child in app_folder.iterdir():
            if child.is_dir() and (child / "NoteStore.sqlite").exists():
                return child.name
        return None

    def check_for_accounts_folder(self) -> bool:
        if not self.physical_backup_app_folder:
            return True
        return (self.physical_backup_app_folder / "Accounts").exists()

    def get_real_file_path(self, filename: str) -> Path | None:
        if not self.physical_backup_app_folder:
            return None
        return self.physical_backup_app_folder / filename


@dataclass
class AppleProtectionClass:
    uuid: bytes | None = None
    clas: int | None = None
    wrap: int | None = None
    ktyp: int | None = None
    wrapped_key: bytes | None = None
    unwrapped_key: bytes | None = None


class AppleBackupHashedManifestPlist:
    def __init__(
        self, manifest_path: Path, decrypter: AppleDecrypter, logger: Any | None = None
    ) -> None:
        self.manifest_plist_data = plistlib.loads(manifest_path.read_bytes())
        self.logger = logger or logging.getLogger("notes_parser")
        self.encrypted = bool(self.manifest_plist_data.get("IsEncrypted"))
        self.manifest_key = None
        self.manifest_key_class = None
        self.protection_classes: list[AppleProtectionClass] = []
        self.pbkdf2_salt = None
        self.pbkdf2_iter = None
        self.pbkdf2_double_salt = None
        self.pbkdf2_double_iter = None
        self.decrypter = decrypter
        self.unwrapped_key = None

        if self.encrypted:
            tmp_manifest_string = self.manifest_plist_data["ManifestKey"]
            self.manifest_key_class = int.from_bytes(tmp_manifest_string[0:4], "little")
            self.manifest_key = tmp_manifest_string[4:40]
            self.parse_keybag()

    def parse_keybag(self) -> None:
        keybag = self.manifest_plist_data.get("BackupKeyBag")
        if not keybag:
            return
        current = 0
        protection_class: AppleProtectionClass | None = None
        keybag_wrap = None
        keybag_uuid = None
        while current < len(keybag):
            type_code = keybag[current : current + 4].decode("utf-8", errors="ignore")
            current += 4
            length = int.from_bytes(keybag[current : current + 4], "big")
            current += 4
            value = keybag[current : current + length]
            current += length
            if type_code == "VERS" or type_code == "HMCK" or type_code == "TYPE":
                pass
            elif type_code == "SALT":
                self.pbkdf2_salt = value
            elif type_code == "ITER":
                self.pbkdf2_iter = int.from_bytes(value, "big")
            elif type_code == "DPSL":
                self.pbkdf2_double_salt = value
            elif type_code == "DPIC":
                self.pbkdf2_double_iter = int.from_bytes(value, "big")
            elif type_code == "UUID":
                if not keybag_uuid:
                    keybag_uuid = value
                else:
                    if protection_class:
                        self.protection_classes.append(protection_class)
                    protection_class = AppleProtectionClass(uuid=value)
            elif type_code == "CLAS" and protection_class:
                protection_class.clas = int.from_bytes(value, "big")
            elif type_code == "KTYP" and protection_class:
                protection_class.ktyp = int.from_bytes(value, "big")
            elif type_code == "WPKY" and protection_class:
                protection_class.wrapped_key = value
            elif type_code == "WRAP" and protection_class:
                if not keybag_wrap:
                    keybag_wrap = value
                else:
                    protection_class.wrap = int.from_bytes(value, "big")
        if protection_class:
            self.protection_classes.append(protection_class)
        if not self.key_values_present():
            return

        initial_key_size = 32
        initial_unwrapped_key = None
        for password in self.decrypter.passwords:
            if initial_unwrapped_key:
                break
            initial_unwrapped_key = self.decrypter.generate_key_encrypting_key(
                password, self.pbkdf2_double_salt, self.pbkdf2_double_iter, initial_key_size
            )
        if not initial_unwrapped_key:
            return
        self.unwrapped_key = self.decrypter.generate_key_encrypting_key(
            initial_unwrapped_key,
            self.pbkdf2_salt,
            self.pbkdf2_iter,
            32,
            hash_function=hashes.SHA1(),
        )
        if not self.unwrapped_key:
            return
        for protection in self.protection_classes:
            if protection.wrapped_key:
                protection.unwrapped_key = self.decrypter.aes_key_unwrap(
                    protection.wrapped_key, self.unwrapped_key
                )

    def key_values_present(self) -> bool:
        return bool(
            self.pbkdf2_iter
            and self.pbkdf2_salt
            and self.pbkdf2_double_iter
            and self.pbkdf2_double_salt
        )

    def encrypted_(self) -> bool:
        return self.encrypted

    def can_decrypt(self) -> bool:
        return self.unwrapped_key is not None

    def get_class_by_id(self, class_id: int) -> AppleProtectionClass | None:
        for protection in self.protection_classes:
            if protection.clas == class_id:
                return protection
        return None


class AppleBackupHashed(AppleBackup):
    def __init__(
        self, root_folder: Path, output_folder: Path, decrypter: AppleDecrypter | None = None
    ) -> None:
        super().__init__(root_folder, AppleBackup.HASHED_BACKUP_TYPE, output_folder, decrypter)
        self.hashed_backup_manifest_database: sqlite3.Connection | None = None
        if self.valid():
            print(f"Created a new AppleBackup from iTunes backup: {self.root_folder}")
            self.manifest_plist = AppleBackupHashedManifestPlist(
                self.root_folder / "Manifest.plist", self.decrypter, self.logger
            )
            if self.manifest_plist.encrypted and not self.manifest_plist.can_decrypt():
                print("Manifest PList file cannot be decrypted, have you included any passwords?")
                return

            hashed_note_store = self.root_folder / "4f" / "4f98687d8ab0d6d1a371110e6b7300f6e465bef2"
            hashed_note_store_wal = (
                self.root_folder / "7d" / "7dc1d0fa6cd437c0ad9b9b573ea59c5e62373e92"
            )
            hashed_note_store_shm = (
                self.root_folder / "55" / "55901f4cbd89916628b4ec30bf19717aca78fb2c"
            )

            hashed_legacy_note_store = (
                self.root_folder / "ca" / "ca3bc056d4da0bbf88b5fb3be254f3b7147e639c"
            )
            hashed_legacy_note_store_wal = (
                self.root_folder / "12" / "12be33d156731173c5ec6ea09ab02f07a98179ed"
            )
            hashed_legacy_note_store_shm = (
                self.root_folder / "ef" / "efaa1bfb59fcb943689733e2ca1595db52462fb9"
            )

            manifest_db = self.root_folder / "Manifest.db"
            manifest_db_wal = self.root_folder / "Manifest.db-wal"
            manifest_db_shm = self.root_folder / "Manifest.db-shm"

            shutil.copy(hashed_note_store, self.note_store_modern_location)
            if hashed_note_store_wal.exists():
                shutil.copy(hashed_note_store_wal, self.output_folder / "NoteStore.sqlite-wal")
            if hashed_note_store_shm.exists():
                shutil.copy(hashed_note_store_shm, self.output_folder / "NoteStore.sqlite-shm")

            shutil.copy(hashed_legacy_note_store, self.note_store_legacy_location)
            if hashed_legacy_note_store_wal.exists():
                shutil.copy(hashed_legacy_note_store_wal, self.output_folder / "notes.sqlite-wal")
            if hashed_legacy_note_store_shm.exists():
                shutil.copy(hashed_legacy_note_store_shm, self.output_folder / "notes.sqlite-shm")

            shutil.copy(manifest_db, self.output_folder / "Manifest.db")
            if manifest_db_wal.exists():
                shutil.copy(manifest_db_wal, self.output_folder / "Manifest.db-wal")
            if manifest_db_shm.exists():
                shutil.copy(manifest_db_shm, self.output_folder / "manifest.db-shm")

            if self.manifest_plist.encrypted:
                encrypted_data = (self.output_folder / "Manifest.db").read_bytes()
                protection_class = self.manifest_plist.get_class_by_id(
                    self.manifest_plist.manifest_key_class
                )
                if not protection_class:
                    print("Unable to decrypt the Manifest.db file, we cannot continue.")
                    return
                manifest_key = self.decrypter.aes_key_unwrap(
                    self.manifest_plist.manifest_key, protection_class.unwrapped_key
                )
                decrypted_manifest = self.decrypter.aes_cbc_decrypt(manifest_key, encrypted_data)
                if decrypted_manifest:
                    (self.output_folder / "Manifest.db").write_bytes(decrypted_manifest)
                self.hashed_backup_manifest_database = sqlite3.connect(
                    str(self.output_folder / "Manifest.db")
                )
                self.decrypt_in_place("NoteStore.sqlite")
                self.decrypt_in_place("notes.sqlite")
            else:
                self.hashed_backup_manifest_database = sqlite3.connect(
                    str(self.output_folder / "Manifest.db")
                )

            from .notestore import AppleNoteStore

            modern_note_version = AppleNoteStore.guess_ios_version(self.note_store_modern_location)
            legacy_note_version = AppleNoteStore.guess_ios_version(self.note_store_legacy_location)
            self.create_and_add_notestore(self.note_store_modern_location, modern_note_version)
            self.create_and_add_notestore(self.note_store_legacy_location, legacy_note_version)
            self.uses_account_folder = self.check_for_accounts_folder()

    def is_encrypted(self) -> bool:
        return bool(self.manifest_plist and self.manifest_plist.encrypted)

    def valid(self) -> bool:
        return self.root_folder.is_dir() and (self.root_folder / "Manifest.db").exists()

    def check_for_accounts_folder(self) -> bool:
        if not self.hashed_backup_manifest_database:
            return True
        cursor = self.hashed_backup_manifest_database.execute(
            "SELECT fileID FROM Files WHERE relativePath LIKE 'Accounts/%' AND domain='AppDomainGroup-group.com.apple.notes' LIMIT 1"
        )
        return cursor.fetchone() is not None

    def get_real_file_path(self, filename: str) -> Path | None:
        if not self.hashed_backup_manifest_database:
            return None
        cursor = self.hashed_backup_manifest_database.execute(
            "SELECT fileID FROM Files WHERE relativePath=? AND domain='AppDomainGroup-group.com.apple.notes'",
            (filename,),
        )
        row = cursor.fetchone()
        if row:
            file_id = row[0]
            return self.root_folder / file_id[:2] / file_id
        return None

    def get_file_plist(self, filename: str) -> dict | None:
        if not self.hashed_backup_manifest_database:
            return None
        cursor = self.hashed_backup_manifest_database.execute(
            "SELECT file FROM Files WHERE (relativePath=? AND domain='AppDomainGroup-group.com.apple.notes') OR (relativePath LIKE ? AND domain='HomeDomain')",
            (filename, filename),
        )
        row = cursor.fetchone()
        if row and row[0]:
            return plistlib.loads(row[0])
        legacy_name = f"Library/Notes/{filename}"
        cursor = self.hashed_backup_manifest_database.execute(
            "SELECT file FROM Files WHERE relativePath=? AND domain='HomeDomain'", (legacy_name,)
        )
        row = cursor.fetchone()
        if row and row[0]:
            return plistlib.loads(row[0])
        return None

    def get_file_encryption_key(self, plist: dict) -> bytes | None:
        root = plist.get("$top", {}).get("root")
        if root is None:
            return None
        key_pos = plist.get("$objects", [])[root].get("EncryptionKey")
        key_data = plist.get("$objects", [])[key_pos].get("NS.data")
        if not key_data:
            return None
        return key_data[4:]

    def get_file_protection_class(self, plist: dict) -> int | None:
        root = plist.get("$top", {}).get("root")
        if root is None:
            return None
        key_pos = plist.get("$objects", [])[root].get("EncryptionKey")
        key_data = plist.get("$objects", [])[key_pos].get("NS.data")
        if not key_data:
            return None
        return int.from_bytes(key_data[0:4][::-1], "big")

    def get_file_expected_size(self, plist: dict) -> int | None:
        root = plist.get("$top", {}).get("root")
        if root is None:
            return None
        return plist.get("$objects", [])[root].get("Size")

    def decrypt_in_place(self, filename: str, folder: str = "") -> None:
        target_destination = self.output_folder / folder / filename
        if not target_destination.exists():
            return
        tmp_plist = self.get_file_plist(filename)
        if not tmp_plist:
            self.logger.error("Unable to find file plist for %s", filename)
            return
        wrapped_key = self.get_file_encryption_key(tmp_plist)
        protection_class = self.get_file_protection_class(tmp_plist)
        size = self.get_file_expected_size(tmp_plist)
        if wrapped_key is None or protection_class is None or size is None:
            return
        protection = self.manifest_plist.get_class_by_id(protection_class)
        if not protection or not protection.unwrapped_key:
            return
        unwrapped = self.decrypter.aes_key_unwrap(wrapped_key, protection.unwrapped_key)
        if not unwrapped:
            return
        decrypted = self.decrypter.aes_cbc_decrypt(unwrapped, target_destination.read_bytes())
        if not decrypted:
            return
        target_destination.write_bytes(decrypted[:size])
