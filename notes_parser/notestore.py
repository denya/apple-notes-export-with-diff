"""NoteStore parsing and export."""

from __future__ import annotations

import logging
import sqlite3
import time
import zlib
from pathlib import Path
from typing import Any

from .cloudkit import AppleCloudKitShareParticipant
from .embedded import AppleNotesEmbeddedObject
from .html import Node
from .models import AppleNotesAccount, AppleNotesFolder, AppleNotesSmartFolder
from .note import AppleNote
from .nskeyed import extract_record_values
from .proto import notestore_pb2
from .versions import AppleNoteStoreVersion


class AppleNoteStore:
    HTML_STYLES = """
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif, "Apple Color Emoji", "Segoe UI Emoji", "Segoe UI Symbol";
      font-size: 13px;
    }
    h1, h2, h3 {
      margin: 0px;
    }
    .note-cards {
      display: grid;
      grid-template-columns: repeat(1, 1fr);
      grid-auto-rows: auto;
      grid-gap: 1rem;
    }
    .note-card {
      border: 2px solid black;
      border-radius: 3px;
      padding: .5rem;
    }
    .note-content {
      margin-top: 1rem;
    }
    pre {
      margin: 0px;
    }
    ul, ol, blockquote {
      padding: 0px 0px 0px 2rem;
      margin: 0px;
    }
    ul.none, ol.none {
      list-style-type: none;
    }
    ul.dashed {
      list-style-type: '- ';
    }
    blockquote.block-quote {
      border-left: 3px solid #bdbdbd;
      padding-left: 0.4rem;
    }
    .checklist {
      position: relative;
      list-style: none;
      margin-left: 0;
      padding-left: 1.2em;
    }
    .checklist li.checked:before {
      content: '☑';
      position: absolute;
      left: 0;
    }
    .checklist li.unchecked:before {
      content: '☐';
      position: absolute;
      left: 0;
    }
    .folder_list {
      position: relative;
      list-style: none;
      margin-left: 0;
      padding-left: 1.2em;
    }
    .folder_list li.folder:before {
      content: '📁';
      position: absolute;
      left: 0;
    }
    .folder_list li.note:before {
      content: '📄';
      position: absolute;
      left: 0;
    }
    table {
      border-collapse: collapse;
    }
    table td {
      border: 1px solid black;
      padding: 0.3em;
    }
    """

    def __init__(self, file_path: Path, version: AppleNoteStoreVersion) -> None:
        self.file_path = file_path
        self.database: sqlite3.Connection | None = None
        self.logger = logging.getLogger("notes_parser")
        self.version = version
        self.notes: dict[int, AppleNote] = {}
        self.folders: dict[int, AppleNotesFolder] = {}
        self.folder_order: dict[str, int] = {}
        self.accounts: dict[int, AppleNotesAccount] = {}
        self.cloud_kit_participants: dict[str, AppleCloudKitShareParticipant] = {}
        self.retain_order = False
        self.html_cache: dict[bool, str] = {}
        self.range_start = 0
        self.range_end = int(time.time())
        self.backup = None

    @staticmethod
    def rip_columns_from_sql(sql: str) -> list[str]:
        if not sql:
            return []
        cols = []
        inner = sql.split("(", 1)[1].rsplit(")", 1)[0]
        for part in inner.split(","):
            pieces = part.strip().split()
            if len(pieces) >= 2:
                cols.append(f"{pieces[0]}: {pieces[1]}")
        return cols

    @staticmethod
    def get_database_tables(database_to_check: Path) -> list[str]:
        if not database_to_check.exists() or database_to_check.stat().st_size == 0:
            return []
        db = sqlite3.connect(database_to_check)
        try:
            rows = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            return [row[0] for row in rows]
        except sqlite3.DatabaseError:
            return []
        finally:
            db.close()

    @classmethod
    def get_database_table_columns(cls, database_to_check: Path, table: str) -> list[str]:
        if not database_to_check.exists() or database_to_check.stat().st_size == 0:
            return []
        db = sqlite3.connect(database_to_check)
        try:
            rows = db.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=? ORDER BY name ASC",
                (table,),
            ).fetchall()
            cols: list[str] = []
            for row in rows:
                cols += sorted(cls.rip_columns_from_sql(row[0]))
            return cols
        except sqlite3.DatabaseError:
            return []
        finally:
            db.close()

    @classmethod
    def guess_ios_version(cls, database_to_check: Path) -> AppleNoteStoreVersion:
        tables = cls.get_database_tables(database_to_check)
        if not tables:
            return AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_UNKNOWN)
        zic_cols = cls.get_database_table_columns(database_to_check, "ZICCLOUDSYNCINGOBJECT")
        zic_data_cols = cls.get_database_table_columns(database_to_check, "ZICNOTEDATA")
        if not zic_data_cols:
            legacy_markers = {"ZACCOUNT", "ZNOTE", "ZNOTEBODY", "ZSTORE"}
            if legacy_markers.intersection(set(tables)):
                return AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_LEGACY_VERSION)
            return AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_UNKNOWN)
        if not zic_cols:
            return AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_UNKNOWN)
        if "ZATTRIBUTEDSNIPPET: BLOB" in zic_cols:
            return AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_26)
        if "ZUNAPPLIEDENCRYPTEDRECORDDATA: BLOB" in zic_cols:
            return AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_18)
        if "ZGENERATION: VARCHAR" in zic_cols:
            return AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_17)
        if "ZACCOUNT6: INTEGER" in zic_cols:
            return AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_16)
        if "ZACCOUNT5: INTEGER" in zic_cols:
            return AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_15)
        if "ZLASTOPENEDDATE: TIMESTAMP" in zic_cols:
            return AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_14)
        if "ZACCOUNT4: INTEGER" in zic_cols:
            return AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_13)
        if "ZSERVERRECORDDATA: BLOB" in zic_cols:
            return AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_12)
        if "Z_11NOTES" in tables:
            return AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_11)
        return AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_UNKNOWN)

    def open(self) -> None:
        if self.database:
            return
        self.database = sqlite3.connect(self.file_path)
        self.database.row_factory = sqlite3.Row

    def close(self) -> None:
        if self.database:
            self.database.close()

    def valid_notes(self) -> bool:
        if self.version.unknown():
            return False
        self.open()
        if self.database is None:
            return False
        if self.version.legacy():
            expected_tables = {"ZACCOUNT", "ZNOTE", "ZNOTEBODY", "ZSTORE"}
        else:
            expected_tables = {"ZICCLOUDSYNCINGOBJECT", "ZICNOTEDATA"}
        for row in self.database.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            expected_tables.discard(row["name"])
        return not expected_tables

    def rip_all_objects(self) -> None:
        self.open()
        self.rip_accounts()
        self.rip_folders()
        self.rip_notes()
        print(
            f"Updated AppleNoteStore object with {len(self.notes)} AppleNotes in {len(self.folders)} folders belonging to {len(self.accounts)} accounts."
        )

    def get_account_csv(self) -> list[list[Any]]:
        rows = [AppleNotesAccount.to_csv_headers()]
        for account in self.accounts.values():
            rows.append(account.to_csv())
        return rows

    def add_plain_text_to_database(self) -> None:
        if self.version < AppleNoteStoreVersion.IOS_VERSION_9:
            return
        print(
            "Adding the ZICNOTEDATA.ZPLAINTEXT and ZICNOTEDATA.ZDECOMPRESSEDDATA columns, this takes a few seconds"
        )
        try:
            self.database.execute("ALTER TABLE ZICNOTEDATA ADD COLUMN ZPLAINTEXT TEXT")
            self.database.execute("ALTER TABLE ZICNOTEDATA ADD COLUMN ZDECOMPRESSEDDATA TEXT")
        except Exception:
            pass
        for note in self.notes.values():
            if note.plaintext:
                self.database.execute(
                    "UPDATE ZICNOTEDATA SET ZPLAINTEXT=?, ZDECOMPRESSEDDATA=? WHERE Z_PK=?",
                    (note.plaintext, note.decompressed_data, note.primary_key),
                )
        self.database.commit()

    def get_embedded_object_csv(self) -> list[list[Any]]:
        rows = [AppleNotesEmbeddedObject.to_csv_headers()]
        for note in self.notes.values():
            for embedded in note.all_embedded_objects():
                rows.extend(embedded.to_csv())
        return rows

    def get_folder_csv(self) -> list[list[Any]]:
        rows = [AppleNotesFolder.to_csv_headers()]
        for _, folder in sorted(self.folders.items()):
            rows.append(folder.to_csv())
        return rows

    def get_cloudkit_participants_csv(self) -> list[list[Any]]:
        rows = [AppleCloudKitShareParticipant.to_csv_headers()]
        for participant in self.cloud_kit_participants.values():
            rows.append(participant.to_csv())
        return rows

    def get_note_csv(self) -> list[list[Any]]:
        rows = [
            [
                "Note Primary Key",
                "Note ID",
                "Pinned?",
                "Owning Account Name",
                "Owning Folder Name",
                "Modify By Device",
                "Cloudkit Creator Record ID",
                "Title",
                "Creation Time",
                "Modify Time",
                "Note Plaintext",
                "Widget Snippet",
                "Is Password protected",
                "Crypto Interations",
                "Crypto Salt (hex)",
                "Crypto Tag (hex)",
                "Crypto Key (hex)",
                "Crypto IV (hex)",
                "Encrypted Data (hex)",
                "UUID",
            ]
        ]
        for note in self.notes.values():
            rows.append(note_to_csv(note))
        return rows

    def cloud_kit_record_known(self, record_id: str | None) -> AppleCloudKitShareParticipant | None:
        if not record_id:
            return None
        return self.cloud_kit_participants.get(record_id)

    def get_account(self, account_id: int) -> AppleNotesAccount | None:
        return self.accounts.get(account_id)

    def get_account_by_user_record_name(self, user_record_name: str) -> AppleNotesAccount | None:
        for account in self.accounts.values():
            if account.user_record_name == user_record_name:
                return account
        return None

    def get_folder(self, folder_id: int) -> AppleNotesFolder | None:
        return self.folders.get(folder_id)

    def get_folder_by_uuid(self, folder_uuid: str) -> AppleNotesFolder | None:
        for folder in self.folders.values():
            if folder.uuid == folder_uuid:
                return folder
        return None

    def get_note(self, note_id: int) -> AppleNote | None:
        return self.notes.get(note_id)

    def rip_accounts(self) -> None:
        if self.version.modern():
            for row in self.database.execute(
                "SELECT Z_PK FROM ZICCLOUDSYNCINGOBJECT WHERE ZNAME IS NOT NULL"
            ):
                self.rip_account(row["Z_PK"])
        if self.version.legacy():
            for row in self.database.execute("SELECT Z_PK FROM ZACCOUNT"):
                self.rip_account(row["Z_PK"])

    def rip_account(self, account_id: int) -> None:
        server_record_column = (
            "ZSERVERRECORDDATA"
            if self.version >= AppleNoteStoreVersion.IOS_VERSION_12
            else "ZSERVERRECORD"
        )
        server_share_column = (
            "ZSERVERSHAREDATA"
            if self.version >= AppleNoteStoreVersion.IOS_VERSION_12
            else "ZSERVERSHARE"
        )
        account_data_column = (
            "ZACCOUNTDATA"
            if self.version >= AppleNoteStoreVersion.IOS_VERSION_13
            else "-1 as ZACCOUNTDATA"
        )
        if self.version.legacy():
            query = (
                "SELECT ZNAME, Z_PK, ZACCOUNTIDENTIFIER as ZIDENTIFIER FROM ZACCOUNT WHERE Z_PK=?"
            )
        else:
            query = (
                "SELECT ZNAME, Z_PK, "
                f"{server_record_column} as SERVER_RECORD, ZCRYPTOITERATIONCOUNT, ZCRYPTOVERIFIER, ZCRYPTOSALT, "
                "ZIDENTIFIER, "
                f"{server_share_column} as SERVER_SHARE, ZUSERRECORDNAME, {account_data_column}, ZACCOUNTNAMEFORACCOUNTLISTSORTING "
                "FROM ZICCLOUDSYNCINGOBJECT WHERE Z_PK=?"
            )
        for row in self.database.execute(query, (account_id,)):
            tmp_account = AppleNotesAccount(row["Z_PK"], row["ZNAME"], row["ZIDENTIFIER"])
            tmp_account.retain_order = self.retain_order
            likely_location = self.backup.root_folder / tmp_account.account_folder
            if tmp_account.identifier == "LocalAccount" and not likely_location.exists():
                tmp_account.account_folder = ""
            if "ZUSERRECORDNAME" in row.keys() and row["ZUSERRECORDNAME"]:
                tmp_account.user_record_name = row["ZUSERRECORDNAME"]
            if "SERVER_RECORD" in row.keys() and row["SERVER_RECORD"]:
                tmp_account.add_cloudkit_server_record_data(row["SERVER_RECORD"])
            if (
                "ZACCOUNTNAMEFORACCOUNTLISTSORTING" in row.keys()
                and row["ZACCOUNTNAMEFORACCOUNTLISTSORTING"]
            ):
                tmp_account.sort_order_name = row["ZACCOUNTNAMEFORACCOUNTLISTSORTING"]
            if "SERVER_SHARE" in row.keys() and row["SERVER_SHARE"]:
                tmp_account.add_cloudkit_sharing_data(row["SERVER_SHARE"])
                for participant in tmp_account.share_participants:
                    self.cloud_kit_participants[participant.record_id] = participant
            if "ZCRYPTOVERIFIER" in row.keys() and row["ZCRYPTOVERIFIER"]:
                tmp_account.add_crypto_variables(
                    row["ZCRYPTOSALT"], row["ZCRYPTOITERATIONCOUNT"], row["ZCRYPTOVERIFIER"]
                )
            if "ZACCOUNTDATA" in row.keys() and row["ZACCOUNTDATA"] and row["ZACCOUNTDATA"] > 0:
                account_data_query = "SELECT ZMERGEABLEDATA FROM ZICCLOUDSYNCINGOBJECT WHERE Z_PK=?"
                for account_row in self.database.execute(
                    account_data_query, (row["ZACCOUNTDATA"],)
                ):
                    gzipped = account_row["ZMERGEABLEDATA"]
                    if not gzipped:
                        continue
                    mergeable = zlib.decompress(gzipped, zlib.MAX_WBITS | 16)
                    proto = notestore_pb2.MergableDataProto()
                    proto.ParseFromString(mergeable)
                    for entry in proto.mergable_data_object.mergeable_data_object_data.mergeable_data_object_entry:
                        if entry.list:
                            for list_entry in entry.list.list_entry:
                                additional_index = list_entry.additional_details.id.object_index
                                additional_object = proto.mergable_data_object.mergeable_data_object_data.mergeable_data_object_entry[
                                    additional_index
                                ]
                                tmp_folder_placement = (
                                    additional_object.unknown_message.unknown_entry.unknown_int2
                                )
                                list_index = list_entry.id.object_index
                                tmp_folder_uuid_object = proto.mergable_data_object.mergeable_data_object_data.mergeable_data_object_entry[
                                    list_index
                                ]
                                tmp_folder_uuid = tmp_folder_uuid_object.custom_map.map_entry[
                                    0
                                ].value.string_value
                                self.folder_order[tmp_folder_uuid] = tmp_folder_placement
            self.accounts[account_id] = tmp_account

    def rip_folders(self) -> None:
        if self.version.modern():
            for row in self.database.execute(
                "SELECT Z_PK FROM ZICCLOUDSYNCINGOBJECT WHERE ZTITLE2 IS NOT NULL"
            ):
                self.rip_folder(row["Z_PK"])
        if self.version.legacy():
            for row in self.database.execute("SELECT Z_PK FROM ZSTORE"):
                self.rip_folder(row["Z_PK"])
        for folder in self.folders.values():
            if folder.is_orphan():
                parent = self.get_folder(folder.parent_id) if folder.parent_id else None
                if not parent and folder.parent_uuid:
                    parent = self.get_folder_by_uuid(folder.parent_uuid)
                if parent:
                    parent.add_child(folder)
        if self.retain_order:
            self.folders = dict(
                sorted(
                    self.folders.items(),
                    key=lambda item: (item[1].account.sort_order_name, item[1].sort_order),
                )
            )
            for folder in self.folders.values():
                folder.sort_children()

    def rip_folder(self, folder_id: int) -> None:
        server_record_column = (
            "ZSERVERRECORDDATA"
            if self.version >= AppleNoteStoreVersion.IOS_VERSION_12
            else "ZSERVERRECORD"
        )
        server_share_column = (
            "ZSERVERSHAREDATA"
            if self.version >= AppleNoteStoreVersion.IOS_VERSION_12
            else "ZSERVERSHARE"
        )
        smart_folder_query = (
            "ZSMARTFOLDERQUERYJSON"
            if self.version >= AppleNoteStoreVersion.IOS_VERSION_15
            else "'' as ZSMARTFOLDERQUERYJSON"
        )
        if self.version.legacy():
            query = "SELECT Z_PK, ZNAME as ZTITLE2, ZACCOUNT as ZOWNER, '' as ZIDENTIFIER FROM ZSTORE WHERE Z_PK=?"
        else:
            query = (
                "SELECT ZTITLE2, ZOWNER, "
                f"{server_record_column} as SERVER_RECORD, {server_share_column} as SERVER_SHARE, Z_PK, ZIDENTIFIER, ZPARENT, {smart_folder_query} "
                "FROM ZICCLOUDSYNCINGOBJECT WHERE Z_PK=?"
            )
        for row in self.database.execute(query, (folder_id,)):
            tmp_folder = AppleNotesFolder(
                row["Z_PK"], row["ZTITLE2"], self.get_account(row["ZOWNER"])
            )
            if "ZSMARTFOLDERQUERYJSON" in row.keys() and row["ZSMARTFOLDERQUERYJSON"]:
                tmp_folder = AppleNotesSmartFolder(
                    row["Z_PK"],
                    row["ZTITLE2"],
                    self.get_account(row["ZOWNER"]),
                    row["ZSMARTFOLDERQUERYJSON"],
                )
            if "ZIDENTIFIER" in row.keys() and row["ZIDENTIFIER"]:
                tmp_folder.uuid = row["ZIDENTIFIER"]
            tmp_folder.retain_order = self.retain_order
            if "ZIDENTIFIER" in row.keys() and row["ZIDENTIFIER"] in self.folder_order:
                tmp_folder.sort_order = self.folder_order[row["ZIDENTIFIER"]]
            if "ZPARENT" in row.keys() and row["ZPARENT"]:
                tmp_folder.parent_id = row["ZPARENT"]
            if "SERVER_RECORD" in row.keys() and row["SERVER_RECORD"]:
                tmp_folder.add_cloudkit_server_record_data(row["SERVER_RECORD"])
                if getattr(tmp_folder, "parent_uuid", None):
                    tmp_folder.parent_uuid = tmp_folder.parent_uuid
            if "SERVER_SHARE" in row.keys() and row["SERVER_SHARE"]:
                tmp_folder.add_cloudkit_sharing_data(row["SERVER_SHARE"])
                for participant in tmp_folder.share_participants:
                    self.cloud_kit_participants[participant.record_id] = participant
            self.folders[folder_id] = tmp_folder

    def rip_notes(self) -> None:
        range_start_core = self.range_start - 978307200
        range_end_core = self.range_end - 978307200
        if self.version.modern():
            query = (
                "SELECT ZICNOTEDATA.ZNOTE FROM ZICNOTEDATA, ZICCLOUDSYNCINGOBJECT "
                "WHERE ZICNOTEDATA.ZDATA NOT NULL AND ZICCLOUDSYNCINGOBJECT.Z_PK=ZICNOTEDATA.ZNOTE AND "
                "ZICCLOUDSYNCINGOBJECT.ZMODIFICATIONDATE1 >= ? AND ZICCLOUDSYNCINGOBJECT.ZMODIFICATIONDATE1 <= ?"
            )
            for row in self.database.execute(query, (range_start_core, range_end_core)):
                try:
                    self.rip_note(row["ZNOTE"])
                except Exception as exc:
                    self.logger.error("Error ripping note %s: %s", row["ZNOTE"], exc)
        if self.version.legacy():
            for row in self.database.execute("SELECT Z_PK FROM ZNOTE"):
                self.rip_note(row["Z_PK"])

    def rip_note(self, note_id: int) -> None:
        server_record_column = (
            "ZSERVERRECORDDATA"
            if self.version >= AppleNoteStoreVersion.IOS_VERSION_12
            else "ZSERVERRECORD"
        )
        server_share_column = (
            "ZSERVERSHAREDATA"
            if self.version >= AppleNoteStoreVersion.IOS_VERSION_12
            else "ZSERVERSHARE"
        )
        widget_snippet_column = (
            ", ZWIDGETSNIPPET" if self.version >= AppleNoteStoreVersion.IOS_VERSION_17 else ""
        )
        unapplied_col = (
            "ZUNAPPLIEDENCRYPTEDRECORDDATA"
            if self.version >= AppleNoteStoreVersion.IOS_VERSION_18
            else "ZUNAPPLIEDENCRYPTEDRECORD"
        )
        folder_field = "ZFOLDER"
        account_field = "ZACCOUNT7"
        note_id_field = "ZNOTE"
        creation_date_field = "ZCREATIONDATE1"
        if self.version == AppleNoteStoreVersion.IOS_VERSION_15:
            account_field = "ZACCOUNT4"
        if self.version < AppleNoteStoreVersion.IOS_VERSION_15:
            account_field = "ZACCOUNT3"
        if self.version > AppleNoteStoreVersion.IOS_VERSION_14:
            creation_date_field = "ZCREATIONDATE3"
        query = (
            "SELECT ZICNOTEDATA.Z_PK, ZICNOTEDATA.ZNOTE, ZICNOTEDATA.ZCRYPTOINITIALIZATIONVECTOR, ZICNOTEDATA.ZCRYPTOTAG, "
            "ZICNOTEDATA.ZDATA, ZICCLOUDSYNCINGOBJECT.ZCRYPTOVERIFIER, ZICCLOUDSYNCINGOBJECT.ZCRYPTOSALT, ZICCLOUDSYNCINGOBJECT.ZCRYPTOITERATIONCOUNT, "
            "ZICCLOUDSYNCINGOBJECT.ZCRYPTOWRAPPEDKEY, ZICCLOUDSYNCINGOBJECT.ZISPASSWORDPROTECTED, ZICCLOUDSYNCINGOBJECT.ZMODIFICATIONDATE1, "
            f"ZICCLOUDSYNCINGOBJECT.{creation_date_field} as CREATION_DATE, ZICCLOUDSYNCINGOBJECT.ZTITLE1, "
            f"ZICCLOUDSYNCINGOBJECT.{account_field} as ACCOUNT_FIELD, ZICCLOUDSYNCINGOBJECT.ZACCOUNT2, "
            f"ZICCLOUDSYNCINGOBJECT.{folder_field} as FOLDER_FIELD, ZICCLOUDSYNCINGOBJECT.{server_record_column} as SERVER_RECORD, "
            f"ZICCLOUDSYNCINGOBJECT.{unapplied_col} as UNAPPLIED, ZICCLOUDSYNCINGOBJECT.{server_share_column} as SERVER_SHARE, "
            f"ZICCLOUDSYNCINGOBJECT.ZISPINNED, ZICCLOUDSYNCINGOBJECT.ZIDENTIFIER {widget_snippet_column} "
            "FROM ZICNOTEDATA, ZICCLOUDSYNCINGOBJECT WHERE ZICNOTEDATA.ZNOTE=? AND ZICCLOUDSYNCINGOBJECT.Z_PK=ZICNOTEDATA.ZNOTE"
        )
        if self.version == AppleNoteStoreVersion.IOS_VERSION_12:
            account_field = "ZACCOUNT2"
        if self.version == AppleNoteStoreVersion.IOS_VERSION_11:
            query = (
                "SELECT ZICNOTEDATA.Z_PK, ZICNOTEDATA.ZNOTE, ZICNOTEDATA.ZCRYPTOINITIALIZATIONVECTOR, ZICNOTEDATA.ZCRYPTOTAG, "
                "ZICNOTEDATA.ZDATA, ZICCLOUDSYNCINGOBJECT.ZCRYPTOVERIFIER, ZICCLOUDSYNCINGOBJECT.ZCRYPTOSALT, ZICCLOUDSYNCINGOBJECT.ZCRYPTOITERATIONCOUNT, "
                "ZICCLOUDSYNCINGOBJECT.ZCRYPTOWRAPPEDKEY, ZICCLOUDSYNCINGOBJECT.ZISPASSWORDPROTECTED, ZICCLOUDSYNCINGOBJECT.ZMODIFICATIONDATE1, "
                "ZICCLOUDSYNCINGOBJECT.ZCREATIONDATE1 as CREATION_DATE, ZICCLOUDSYNCINGOBJECT.ZTITLE1, ZICCLOUDSYNCINGOBJECT.ZACCOUNT2 as ACCOUNT_FIELD, "
                "Z_11NOTES.Z_11FOLDERS as FOLDER_FIELD, ZICCLOUDSYNCINGOBJECT.{server_record_column} as SERVER_RECORD, "
                f"ZICCLOUDSYNCINGOBJECT.{unapplied_col} as UNAPPLIED, ZICCLOUDSYNCINGOBJECT.{server_share_column} as SERVER_SHARE, "
                "ZICCLOUDSYNCINGOBJECT.ZISPINNED, ZICCLOUDSYNCINGOBJECT.ZIDENTIFIER "
                "FROM ZICNOTEDATA, ZICCLOUDSYNCINGOBJECT, Z_11NOTES WHERE ZICNOTEDATA.ZNOTE=? AND ZICCLOUDSYNCINGOBJECT.Z_PK=ZICNOTEDATA.ZNOTE AND Z_11NOTES.Z_8NOTES=ZICNOTEDATA.ZNOTE"
            )
            account_field = "ZACCOUNT2"
            folder_field = "Z_11FOLDERS"
        if self.version.legacy():
            query = (
                "SELECT ZNOTE.Z_PK, ZNOTE.ZCREATIONDATE as CREATION_DATE, ZNOTE.ZMODIFICATIONDATE as ZMODIFICATIONDATE1, ZNOTE.ZTITLE as ZTITLE1, "
                "ZNOTEBODY.ZCONTENT as ZDATA, ZSTORE.Z_PK as ZFOLDER, ZSTORE.ZACCOUNT, 0 as ZISPINNED "
                "FROM ZNOTE, ZNOTEBODY, ZSTORE WHERE ZNOTE.Z_PK=? AND ZNOTEBODY.Z_PK=ZNOTE.ZBODY AND ZSTORE.Z_PK=ZNOTE.ZSTORE"
            )
            account_field = "ZACCOUNT"
            folder_field = "ZFOLDER"
            note_id_field = "Z_PK"
        for row in self.database.execute(query, (note_id,)):
            tmp_account_id = (
                row["ACCOUNT_FIELD"] if "ACCOUNT_FIELD" in row.keys() else row[account_field]
            )
            tmp_folder_id = (
                row["FOLDER_FIELD"] if "FOLDER_FIELD" in row.keys() else row[folder_field]
            )
            tmp_account = self.get_account(tmp_account_id)
            tmp_folder = self.get_folder(tmp_folder_id)
            if not tmp_account or not tmp_folder:
                return
            tmp_note = AppleNote(
                row["Z_PK"],
                row[note_id_field],
                row["ZTITLE1"],
                row["ZDATA"],
                row["CREATION_DATE"],
                row["ZMODIFICATIONDATE1"],
                tmp_account,
                tmp_folder,
            )
            tmp_note.version = self.version
            tmp_note.set_notestore(self)
            if "ZISPINNED" in row.keys() and row["ZISPINNED"] == 1:
                tmp_note.is_pinned = True
            if "ZIDENTIFIER" in row.keys() and row["ZIDENTIFIER"]:
                tmp_note.uuid = row["ZIDENTIFIER"]
            if "ZWIDGETSNIPPET" in row.keys() and row["ZWIDGETSNIPPET"]:
                tmp_note.widget_snippet = row["ZWIDGETSNIPPET"]
            tmp_account.add_note(tmp_note)
            tmp_folder.add_note(tmp_note)
            if "SERVER_RECORD" in row.keys() and row["SERVER_RECORD"]:
                tmp_note.add_cloudkit_server_record_data(row["SERVER_RECORD"])
            if "SERVER_SHARE" in row.keys() and row["SERVER_SHARE"]:
                tmp_note.add_cloudkit_sharing_data(row["SERVER_SHARE"])
                for participant in tmp_note.share_participants:
                    self.cloud_kit_participants[participant.record_id] = participant
            if "ZISPASSWORDPROTECTED" in row.keys() and row["ZISPASSWORDPROTECTED"] == 1:
                crypto_iv = row["ZCRYPTOINITIALIZATIONVECTOR"]
                crypto_tag = row["ZCRYPTOTAG"]
                crypto_salt = row["ZCRYPTOSALT"]
                crypto_iterations = row["ZCRYPTOITERATIONCOUNT"]
                crypto_verifier = row["ZCRYPTOVERIFIER"]
                crypto_wrapped_key = row["ZCRYPTOWRAPPEDKEY"]
                tmp_note.add_cryptographic_settings(
                    crypto_iv,
                    crypto_tag,
                    crypto_salt,
                    crypto_iterations,
                    crypto_verifier,
                    crypto_wrapped_key,
                )
                found_password = tmp_note.decrypt()
                if "UNAPPLIED" in row.keys() and row["UNAPPLIED"] and not found_password:
                    values = extract_record_values(row["UNAPPLIED"])
                    if values:
                        crypto_iv = values.get("CryptoInitializationVector")
                        crypto_tag = values.get("CryptoTag")
                        crypto_salt = values.get("CryptoSalt")
                        crypto_iterations = values.get("CryptoIterationCount")
                        crypto_wrapped_key = values.get("CryptoWrappedKey")
                        tmp_note.add_cryptographic_settings(
                            crypto_iv,
                            crypto_tag,
                            crypto_salt,
                            crypto_iterations,
                            crypto_verifier,
                            crypto_wrapped_key,
                        )
                        tmp_note.decrypt()
            self.notes[tmp_note.note_id] = tmp_note
            tmp_note.process_note()

    def generate_html(self, use_uuid: bool = False) -> str:
        if use_uuid in self.html_cache:
            return self.html_cache[use_uuid]
        html = Node(tag="html")
        head = Node(tag="head")
        head.add_child(Node(tag="meta", attrs={"charset": "utf-8"}))
        style = Node(tag="style")
        style.add_child(self.HTML_STYLES)
        head.add_child(style)
        html.add_child(head)
        body = Node(tag="body")
        for account in self.accounts.values():
            body.add_child(account.generate_html(use_uuid=use_uuid))
        for folder in self.folders.values():
            if not folder.is_child():
                body.add_child(folder.generate_html(use_uuid=use_uuid))
        note_cards = Node(tag="div", attrs={"class": "note-cards"})
        for note in self.notes.values():
            card = Node(tag="div", attrs={"class": "note-card"})
            try:
                card.add_child(note.generate_html(use_uuid=use_uuid))
            except Exception:
                card.add_child("{Error rendering note}")
            note_cards.add_child(card)
        body.add_child(note_cards)
        html.add_child(body)
        doc = f"<!DOCTYPE html>{html.to_html()}"
        self.html_cache[use_uuid] = doc
        return doc

    def write_individual_html(self, backup_dir: Path, use_uuid: bool = False) -> None:
        self.write_html_content(
            backup_dir / "index.html", "Notes", self._accounts_html(use_uuid, True)
        )
        for folder in self.folders.values():
            folder_path = backup_dir / folder.to_path()
            folder_path.mkdir(parents=True, exist_ok=True)
            self.write_html_content(
                folder_path / "index.html",
                folder.name,
                folder.generate_html(individual_files=True, use_uuid=use_uuid),
            )
        for note in self.notes.values():
            note_file_name = note.title_as_filename(".html", use_uuid=use_uuid)
            note_path = (
                backup_dir / (note.folder.to_path() if note.folder else Path("")) / note_file_name
            )
            note_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                note_html = note.generate_html(individual_files=True, use_uuid=use_uuid)
            except Exception:
                note_html = Node(tag="div", children=["{Error rendering note}"])
            self.write_html_content(note_path, note.title, note_html)

    def _accounts_html(self, use_uuid: bool, individual_files: bool) -> Node:
        root = Node(tag="div")
        for account in self.accounts.values():
            root.add_child(
                account.generate_html(individual_files=individual_files, use_uuid=use_uuid)
            )
        return root

    def write_html_content(self, path: Path, title: str, content: Node) -> None:
        html = Node(tag="html")
        head = Node(tag="head")
        head.add_child(Node(tag="meta", attrs={"charset": "utf-8"}))
        style = Node(tag="style")
        style.add_child(self.HTML_STYLES)
        head.add_child(style)
        title_node = Node(tag="title")
        title_node.add_child(title)
        head.add_child(title_node)
        html.add_child(head)
        body = Node(tag="body")
        body.add_child(content)
        html.add_child(body)
        path.write_text(f"<!DOCTYPE html>{html.to_html()}", encoding="utf-8")

    def prepare_json(self) -> dict:
        return {
            "version": str(self.version),
            "file_path": str(self.file_path),
            "backup_type": self.backup.type if self.backup else 0,
            "html": self.generate_html(),
            "accounts": {
                account_id: account.prepare_json() for account_id, account in self.accounts.items()
            },
            "cloudkit_participants": {
                record_id: participant.prepare_json()
                for record_id, participant in self.cloud_kit_participants.items()
            },
            "folders": {
                folder_id: folder.prepare_json()
                for folder_id, folder in self.folders.items()
                if not folder.is_child()
            },
            "notes": {note_id: note.prepare_json() for note_id, note in self.notes.items()},
        }


def note_to_csv(note: AppleNote) -> list[Any]:
    pinned = "Y" if note.is_pinned else "N"
    return [
        note.primary_key,
        note.note_id,
        pinned,
        note.account.name,
        note.folder.name,
        note.cloudkit_last_modified_device,
        note.cloudkit_creator_record_id,
        note.title,
        note.creation_time,
        note.modify_time,
        note.plaintext,
        note.widget_snippet,
        note.is_password_protected,
        note.crypto_iterations,
        note.crypto_salt.hex() if note.crypto_salt else None,
        note.crypto_tag.hex() if note.crypto_tag else None,
        note.crypto_key.hex() if note.crypto_key else None,
        note.crypto_iv.hex() if note.crypto_iv else None,
        note.encrypted_data.hex() if note.encrypted_data else None,
        note.uuid,
    ]
