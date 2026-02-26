"""Export orchestration for Notes parser."""

from __future__ import annotations

import csv
import json
import logging
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .backup import (
    AppleBackup,
    AppleBackupFile,
    AppleBackupHashed,
    AppleBackupMac,
    AppleBackupPhysical,
)
from .crypto import AppleDecrypter
from .utils import ensure_dir


@dataclass
class ExportOptions:
    backup_type: int
    target_directory: Path
    output_directory: Path
    one_output_folder: bool = False
    password_file: Path | None = None
    manual_password: str | None = None
    show_password_successes: bool = False
    retain_order: bool = False
    range_start: int | None = None
    range_end: int | None = None
    individual_files: bool = False
    use_uuid: bool = False


def create_backup(options: ExportOptions, logger: logging.Logger) -> AppleBackup | None:
    decrypter = AppleDecrypter()
    decrypter.logger = logger
    if options.password_file:
        decrypter.add_passwords_from_file(str(options.password_file))
    if options.manual_password:
        decrypter.add_password(options.manual_password)

    if options.backup_type == AppleBackup.HASHED_BACKUP_TYPE:
        return AppleBackupHashed(options.target_directory, options.output_directory, decrypter)
    if options.backup_type == AppleBackup.PHYSICAL_BACKUP_TYPE:
        return AppleBackupPhysical(options.target_directory, options.output_directory, decrypter)
    if options.backup_type == AppleBackup.SINGLE_FILE_BACKUP_TYPE:
        return AppleBackupFile(options.target_directory, options.output_directory, decrypter)
    if options.backup_type == AppleBackup.MAC_BACKUP_TYPE:
        return AppleBackupMac(options.target_directory, options.output_directory, decrypter)
    return None


def remove_output_directory(path: Path) -> None:
    try:
        shutil.rmtree(path)
    except PermissionError as exc:
        raise PermissionError(
            f"Unable to remove existing export directory: {path}. "
            "This usually means files were created by sudo. "
            "Fix ownership with: sudo chown -R \"$(id -un):$(id -gn)\" "
            f"\"{path}\" and rerun without sudo."
        ) from exc


def export_notes(options: ExportOptions, logger: logging.Logger | None = None) -> Path | None:
    logger = logger or logging.getLogger("notes_parser")
    output_directory = options.output_directory
    if options.one_output_folder:
        output_directory = output_directory / "notes_rip"
    else:
        output_directory = output_directory / datetime.now().strftime("%Y_%m_%d-%H_%M_%S")

    if options.one_output_folder and output_directory.exists():
        try:
            remove_output_directory(output_directory)
        except PermissionError as exc:
            print(str(exc))
            return None
    ensure_dir(output_directory)

    options = ExportOptions(**{**options.__dict__, "output_directory": output_directory})

    try:
        backup = create_backup(options, logger)
    except RuntimeError as exc:
        if output_directory.exists():
            shutil.rmtree(output_directory, ignore_errors=True)
        print(str(exc))
        return None
    if (
        not backup
        or not backup.valid()
        or not backup.note_stores
        or not backup.note_stores[0].valid_notes()
    ):
        if output_directory.exists():
            shutil.rmtree(output_directory)
        print(f"This is not a valid Apple Backup with Notes: {options.target_directory}")
        return None

    if options.range_start is not None:
        backup.set_range_start(options.range_start)
    if options.range_end is not None:
        backup.set_range_end(options.range_end)
    backup.retain_order = options.retain_order
    backup.rip_notes()

    for store in backup.note_stores:
        try:
            store.add_plain_text_to_database()
        except sqlite3.DatabaseError:
            logger.error("Error adding plaintext to database; continuing with output.")

    if options.show_password_successes and backup.decrypter.successful_passwords:
        print(
            "Successfully decrypted notes using passwords: "
            + ", ".join(sorted(set(backup.decrypter.successful_passwords)))
        )

    csv_directory = output_directory / "csv"
    html_directory = output_directory / "html"
    json_directory = output_directory / "json"
    ensure_dir(csv_directory)
    ensure_dir(html_directory)
    ensure_dir(json_directory)

    backup_number = 1
    json_paths: list[Path] = []
    for note_store in backup.note_stores:
        if options.individual_files:
            note_store_subdir = html_directory / f"note_store{backup_number}"
            ensure_dir(note_store_subdir)
            note_store.write_individual_html(note_store_subdir, use_uuid=options.use_uuid)
        else:
            (html_directory / f"all_notes_{backup_number}.html").write_text(
                note_store.generate_html(use_uuid=options.use_uuid), encoding="utf-8"
            )
        json_path = json_directory / f"all_notes_{backup_number}.json"
        json_path.write_text(json.dumps(note_store.prepare_json()), encoding="utf-8")
        json_paths.append(json_path)

        write_csv(
            csv_directory / f"note_store_accounts_{backup_number}.csv", note_store.get_account_csv()
        )
        write_csv(
            csv_directory / f"note_store_folders_{backup_number}.csv", note_store.get_folder_csv()
        )
        write_csv(
            csv_directory / f"note_store_notes_{backup_number}.csv", note_store.get_note_csv()
        )
        write_csv(
            csv_directory / f"note_store_embedded_objects_{backup_number}.csv",
            note_store.get_embedded_object_csv(),
        )
        write_csv(
            csv_directory / f"note_store_cloudkit_participants_{backup_number}.csv",
            note_store.get_cloudkit_participants_csv(),
        )
        note_store.close()
        backup_number += 1

    return json_paths[0] if json_paths else None


def write_csv(path: Path, rows: list[list[Any]]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, quoting=csv.QUOTE_ALL)
        for row in rows:
            writer.writerow(row)
