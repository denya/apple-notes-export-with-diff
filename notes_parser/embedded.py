"""Embedded object parsing for Apple Notes."""

from __future__ import annotations

import base64
import json
import zlib
from typing import Any

from .html import Node, render_html
from .nskeyed import extract_record_values
from .proto import notestore_pb2
from .uti import AppleUniformTypeIdentifier
from .versions import AppleNoteStoreVersion


class AppleNotesEmbeddedObject:
    def __init__(self, primary_key: Any, uuid: str, uti: str, note: Any | None) -> None:
        self.primary_key = primary_key
        self.uuid = uuid
        self.type = uti
        self.conforms_to = uti
        self.version = AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_UNKNOWN)
        self.is_password_protected = False
        self.backup = None
        self.database = None
        self.logger = None
        self.user_title = ""
        self.filepath = ""
        self.filename = ""
        self.backup_location = None
        self.possible_locations: list[str] = []
        self.gzipped_data = None
        self.thumbnails: list[Any] = []
        self.child_objects: list[Any] = []
        self.crypto_iv = None
        self.crypto_tag = None
        self.crypto_key = None
        self.crypto_salt = None
        self.crypto_iterations = None
        self.crypto_password = None
        self.note = None
        if note:
            self.set_note(note)

    def set_note(self, note: Any) -> None:
        self.note = note
        self.version = note.version
        self.is_password_protected = note.is_password_protected
        self.backup = note.backup
        self.logger = note.logger
        self.database = note.database
        self.user_title = self.get_media_zusertitle_for_row()
        if self.is_password_protected:
            self.add_cryptographic_settings()
        self.search_and_add_thumbnails()

    def add_cryptographic_settings(self) -> None:
        if not self.database:
            return
        unapplied_col = (
            "ZUNAPPLIEDENCRYPTEDRECORDDATA"
            if self.version >= AppleNoteStoreVersion.IOS_VERSION_18
            else "ZUNAPPLIEDENCRYPTEDRECORD"
        )
        query = (
            "SELECT ZCRYPTOINITIALIZATIONVECTOR, ZCRYPTOTAG, ZCRYPTOSALT, ZCRYPTOITERATIONCOUNT, "
            "ZCRYPTOVERIFIER, ZCRYPTOWRAPPEDKEY, "
            f"{unapplied_col} FROM ZICCLOUDSYNCINGOBJECT WHERE Z_PK=?"
        )
        for row in self.database.execute(query, (self.primary_key,)):
            self.crypto_iv = row["ZCRYPTOINITIALIZATIONVECTOR"]
            self.crypto_tag = row["ZCRYPTOTAG"]
            self.crypto_salt = row["ZCRYPTOSALT"]
            self.crypto_iterations = row["ZCRYPTOITERATIONCOUNT"]
            self.crypto_key = row["ZCRYPTOVERIFIER"] or row["ZCRYPTOWRAPPEDKEY"]
            correct = False
            if (
                self.crypto_password
                and self.crypto_salt
                and self.crypto_iterations
                and self.crypto_key
                and self.crypto_iv
            ):
                correct = self.backup.decrypter.check_cryptographic_settings(
                    self.crypto_password, self.crypto_salt, self.crypto_iterations, self.crypto_key
                )
            if row[unapplied_col] and not correct:
                values = extract_record_values(row[unapplied_col])
                if values:
                    self.crypto_iv = values.get("CryptoInitializationVector")
                    self.crypto_tag = values.get("CryptoTag")
                    self.crypto_salt = values.get("CryptoSalt")
                    self.crypto_iterations = values.get("CryptoIterationCount")
                    self.crypto_key = values.get("CryptoWrappedKey")

    def fetch_mergeable_data_by_uuid(self, uuid: str | None = None) -> bytes | None:
        uuid = uuid or self.uuid
        if not self.database:
            return None
        mergeable_column = (
            "ZMERGEABLEDATA1"
            if self.version >= AppleNoteStoreVersion.IOS_VERSION_13
            else "ZMERGEABLEDATA"
        )
        if self.is_password_protected:
            unapplied_col = (
                "ZUNAPPLIEDENCRYPTEDRECORDDATA"
                if self.version >= AppleNoteStoreVersion.IOS_VERSION_18
                else "ZUNAPPLIEDENCRYPTEDRECORD"
            )
            query = f"SELECT ZENCRYPTEDVALUESJSON, {unapplied_col} FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?"
            for row in self.database.execute(query, (uuid,)):
                encrypted_values = row["ZENCRYPTEDVALUESJSON"]
                if row[unapplied_col]:
                    values = extract_record_values(row[unapplied_col])
                    if values:
                        encrypted_values = values.get("EncryptedValues")
                if not encrypted_values:
                    return None
                decrypt_result = self.backup.decrypter.decrypt_with_password(
                    self.crypto_password,
                    self.crypto_salt,
                    self.crypto_iterations,
                    self.crypto_key,
                    self.crypto_iv,
                    self.crypto_tag,
                    encrypted_values,
                    f"{self.__class__.__name__} {uuid}",
                )
                if not decrypt_result:
                    return None
                parsed = json.loads(decrypt_result["plaintext"])
                return base64.b64decode(parsed.get("mergeableData", ""))
        else:
            query = f"SELECT {mergeable_column} FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?"
            for row in self.database.execute(query, (uuid,)):
                return row[mergeable_column]
        return None

    def add_child(self, child: Any) -> None:
        child.parent = self
        self.child_objects.append(child)

    def add_possible_location(self, possible_location: str) -> None:
        self.possible_locations.append(possible_location)

    def find_valid_file_path(self) -> Any | None:
        if not self.backup:
            return None
        return self.backup.find_valid_file_path(self.possible_locations)

    def search_and_add_thumbnails(self) -> None:
        if not self.database:
            return
        self.thumbnails = []
        query = "SELECT Z_PK, ZIDENTIFIER, ZHEIGHT, ZWIDTH FROM ZICCLOUDSYNCINGOBJECT WHERE ZATTACHMENT=?"
        for row in self.database.execute(query, (self.primary_key,)):
            thumbnail = AppleNotesEmbeddedThumbnail(
                row["Z_PK"],
                row["ZIDENTIFIER"],
                "thumbnail",
                self.note,
                self.backup,
                row["ZHEIGHT"],
                row["ZWIDTH"],
                self,
            )
            self.thumbnails.append(thumbnail)
        self.thumbnails.sort(key=lambda t: (t.height or 0) * (t.width or 0))

    def to_s(self) -> str:
        return f"Embedded Object {self.type}: {self.uuid}"

    def to_s_with_data(self, data_type: str = "media") -> str:
        if self.backup_location:
            return f"Embedded Object {self.type}: {self.uuid} with {data_type} in {self.backup_location}"
        return f"Embedded Object {self.type}: {self.uuid} with {data_type} in {self.filepath}"

    def get_media_uuid(self) -> str:
        return self.uuid

    def get_zidentifier_from_z_pk(self, z_pk: Any) -> str | None:
        for row in self.database.execute(
            "SELECT ZIDENTIFIER FROM ZICCLOUDSYNCINGOBJECT WHERE Z_PK=?", (z_pk,)
        ):
            return row["ZIDENTIFIER"]
        return None

    def get_media_uuid_from_zidentifier(self, zidentifier: str | None = None) -> str | None:
        zidentifier = zidentifier or self.uuid
        zmedia = self.get_zmedia_from_zidentifier(zidentifier)
        if zmedia is None:
            return None
        return self.get_zidentifier_from_z_pk(zmedia)

    def get_media_filepath(self) -> str:
        return self.filepath

    def get_media_filepath_with_uuid_and_filename(self) -> str:
        zgeneration = self.get_zgeneration_for_object()
        if zgeneration:
            zgeneration = f"{zgeneration}/"
        if self.is_password_protected:
            return f"{self.note.account.account_folder}Media/{self.get_media_uuid()}/{zgeneration}{self.get_media_uuid()}"
        return f"{self.note.account.account_folder}Media/{self.get_media_uuid()}/{zgeneration}{self.filename}"

    def get_media_filename(self) -> str:
        return self.filename

    def get_media_filename_from_zfilename(self, zidentifier: str | None = None) -> str | None:
        z_pk = self.get_zmedia_from_zidentifier(zidentifier or self.uuid)
        if z_pk is None:
            return None
        return self.get_media_filename_for_row(z_pk)

    def get_media_filename_for_row(self, z_pk: Any) -> str | None:
        for row in self.database.execute(
            "SELECT ZFILENAME FROM ZICCLOUDSYNCINGOBJECT WHERE Z_PK=?", (z_pk,)
        ):
            return row["ZFILENAME"]
        return None

    def get_media_zusertitle_for_row(self, z_pk: Any | None = None) -> str | None:
        z_pk = z_pk or self.primary_key
        for row in self.database.execute(
            "SELECT ZUSERTITLE FROM ZICCLOUDSYNCINGOBJECT WHERE Z_PK=?", (z_pk,)
        ):
            return row["ZUSERTITLE"]
        return None

    def get_zmedia_from_zidentifier(self, zidentifier: str | None = None) -> Any | None:
        zidentifier = zidentifier or self.uuid
        for row in self.database.execute(
            "SELECT ZMEDIA FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?", (zidentifier,)
        ):
            return row["ZMEDIA"]
        return None

    def get_zgeneration_for_object(self, zidentifier: str | None = None) -> str | None:
        if self.note.notestore.version < AppleNoteStoreVersion.IOS_VERSION_17:
            return ""
        zmedia = self.get_zmedia_from_zidentifier(zidentifier or self.uuid)
        if zmedia is None:
            return ""
        for row in self.database.execute(
            "SELECT ZGENERATION, ZGENERATION1, ZFALLBACKIMAGEGENERATION, ZFALLBACKPDFGENERATION, ZPAPERBUNDLEGENERATION FROM ZICCLOUDSYNCINGOBJECT WHERE Z_PK=?",
            (zmedia,),
        ):
            for key in [
                "ZGENERATION",
                "ZGENERATION1",
                "ZFALLBACKIMAGEGENERATION",
                "ZFALLBACKPDFGENERATION",
                "ZPAPERBUNDLEGENERATION",
            ]:
                if row[key]:
                    return row[key]
        return ""

    def get_parent_primary_key(self) -> Any | None:
        return self.parent.primary_key if hasattr(self, "parent") and self.parent else None

    @classmethod
    def generate_embedded_objects(cls, note: Any, note_proto: Any) -> dict[str, Any]:
        to_return: dict[str, Any] = {"to_string": "", "objects": []}
        notestore = note.notestore
        database = note.database
        note_id = note.note_id
        backup = note.backup
        if hasattr(note_proto, "document"):
            root_node = note_proto.document
        else:
            root_node = note_proto
        to_return["to_string"] = root_node.note.note_text
        for note_part in root_node.note.attribute_run:
            if not note_part.HasField("attachment_info"):
                continue
            tmp_embedded_object = None
            z_type_uti = "ZTYPEUTI, ZTYPEUTI1, ZALTTEXT, ZTOKENCONTENTIDENTIFIER"
            if notestore.version < AppleNoteStoreVersion.IOS_VERSION_15:
                z_type_uti = "ZTYPEUTI"
            query = (
                "SELECT Z_PK, ZNOTE, ZCREATIONDATE, ZMODIFICATIONDATE, "
                f"{z_type_uti}, ZSIZEHEIGHT, ZSIZEWIDTH, ZIDENTIFIER "
                "FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?"
            )
            for row in database.execute(query, (note_part.attachment_info.attachment_identifier,)):
                tmp_uti_string = row["ZTYPEUTI"]
                if "ZTYPEUTI1" in row.keys() and row["ZTYPEUTI1"]:
                    tmp_uti_string = row["ZTYPEUTI1"]
                tmp_uti = AppleUniformTypeIdentifier(tmp_uti_string)
                if tmp_uti.conforms_to_inline_attachment():
                    if tmp_uti.uti == "com.apple.notes.inlinetextattachment.hashtag":
                        tmp_embedded_object = AppleNotesEmbeddedInlineHashtag(
                            row["Z_PK"],
                            row["ZIDENTIFIER"],
                            row["ZTYPEUTI1"] if "ZTYPEUTI1" in row.keys() else None,
                            note,
                            row["ZALTTEXT"] if "ZALTTEXT" in row.keys() else None,
                            row["ZTOKENCONTENTIDENTIFIER"]
                            if "ZTOKENCONTENTIDENTIFIER" in row.keys()
                            else None,
                        )
                    elif tmp_uti.uti == "com.apple.notes.inlinetextattachment.mention":
                        tmp_embedded_object = AppleNotesEmbeddedInlineMention(
                            row["Z_PK"],
                            row["ZIDENTIFIER"],
                            row["ZTYPEUTI1"] if "ZTYPEUTI1" in row.keys() else None,
                            note,
                            row["ZALTTEXT"] if "ZALTTEXT" in row.keys() else None,
                            row["ZTOKENCONTENTIDENTIFIER"]
                            if "ZTOKENCONTENTIDENTIFIER" in row.keys()
                            else None,
                        )
                    elif tmp_uti.uti == "com.apple.notes.inlinetextattachment.link":
                        tmp_embedded_object = AppleNotesEmbeddedInlineLink(
                            row["Z_PK"],
                            row["ZIDENTIFIER"],
                            row["ZTYPEUTI1"] if "ZTYPEUTI1" in row.keys() else None,
                            note,
                            row["ZALTTEXT"] if "ZALTTEXT" in row.keys() else None,
                            row["ZTOKENCONTENTIDENTIFIER"]
                            if "ZTOKENCONTENTIDENTIFIER" in row.keys()
                            else None,
                        )
                    elif tmp_uti.uti == "com.apple.notes.inlinetextattachment.calculateresult":
                        tmp_embedded_object = AppleNotesEmbeddedInlineCalculateResult(
                            row["Z_PK"],
                            row["ZIDENTIFIER"],
                            row["ZTYPEUTI1"] if "ZTYPEUTI1" in row.keys() else None,
                            note,
                            row["ZALTTEXT"] if "ZALTTEXT" in row.keys() else None,
                            row["ZTOKENCONTENTIDENTIFIER"]
                            if "ZTOKENCONTENTIDENTIFIER" in row.keys()
                            else None,
                        )
                    elif (
                        tmp_uti.uti
                        == "com.apple.notes.inlinetextattachment.calculategraphexpression"
                    ):
                        tmp_embedded_object = AppleNotesEmbeddedInlineCalculateGraphExpression(
                            row["Z_PK"],
                            row["ZIDENTIFIER"],
                            row["ZTYPEUTI1"] if "ZTYPEUTI1" in row.keys() else None,
                            note,
                            row["ZALTTEXT"] if "ZALTTEXT" in row.keys() else None,
                            row["ZTOKENCONTENTIDENTIFIER"]
                            if "ZTOKENCONTENTIDENTIFIER" in row.keys()
                            else None,
                        )
                    else:
                        tmp_embedded_object = AppleNotesEmbeddedInlineAttachment(
                            row["Z_PK"],
                            row["ZIDENTIFIER"],
                            row["ZTYPEUTI1"] if "ZTYPEUTI1" in row.keys() else None,
                            note,
                            row["ZALTTEXT"] if "ZALTTEXT" in row.keys() else None,
                            row["ZTOKENCONTENTIDENTIFIER"]
                            if "ZTOKENCONTENTIDENTIFIER" in row.keys()
                            else None,
                        )
                elif tmp_uti.conforms_to_image():
                    tmp_embedded_object = AppleNotesEmbeddedPublicJpeg(
                        row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], note, backup, None
                    )
                    tmp_embedded_object.height = (
                        row["ZSIZEHEIGHT"] if "ZSIZEHEIGHT" in row.keys() else None
                    )
                    tmp_embedded_object.width = (
                        row["ZSIZEWIDTH"] if "ZSIZEWIDTH" in row.keys() else None
                    )
                elif tmp_uti.conforms_to_audiovisual():
                    tmp_embedded_object = AppleNotesEmbeddedPublicVideo(
                        row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], note, backup, None
                    )
                elif tmp_uti.conforms_to_audio():
                    tmp_embedded_object = AppleNotesEmbeddedPublicAudio(
                        row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], note, backup, None
                    )
                elif tmp_uti.uti == "public.vcard":
                    tmp_embedded_object = AppleNotesEmbeddedPublicVCard(
                        row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], note, backup
                    )
                    tmp_embedded_object.conforms_to = "vcard"
                elif tmp_uti.uti == "com.apple.ical.ics":
                    tmp_embedded_object = AppleNotesEmbeddedCalendar(
                        row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], note, backup
                    )
                    tmp_embedded_object.conforms_to = "ical"
                elif tmp_uti.conforms_to_document():
                    tmp_embedded_object = AppleNotesEmbeddedDocument(
                        row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], note, backup
                    )
                elif tmp_uti.uti == "com.adobe.pdf":
                    tmp_embedded_object = AppleNotesEmbeddedPDF(
                        row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], note, backup
                    )
                    tmp_embedded_object.conforms_to = "PDF"
                elif tmp_uti.uti == "public.url":
                    tmp_embedded_object = AppleNotesEmbeddedPublicURL(
                        row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], note
                    )
                    tmp_embedded_object.conforms_to = "url"
                elif tmp_uti.uti == "com.apple.notes.gallery":
                    tmp_embedded_object = AppleNotesEmbeddedGallery(
                        row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], note, backup
                    )
                    tmp_embedded_object.conforms_to = "gallery"
                elif tmp_uti.uti in {"com.apple.paper.doc.scan", "com.apple.paper.doc.pdf"}:
                    tmp_embedded_object = AppleNotesEmbeddedPaperDocScan(
                        row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], note, backup
                    )
                    tmp_embedded_object.conforms_to = "gallery"
                elif tmp_uti.uti == "com.apple.notes.table":
                    tmp_embedded_object = AppleNotesEmbeddedTable(
                        row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], note
                    )
                    tmp_embedded_object.conforms_to = "table"
                    tmp_embedded_object.rebuild_table()
                elif tmp_uti.uti in {"com.apple.drawing.2", "com.apple.drawing", "com.apple.paper"}:
                    tmp_embedded_object = AppleNotesEmbeddedDrawing(
                        row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], note, backup
                    )
                    tmp_embedded_object.conforms_to = "drawing"
                elif (
                    tmp_uti.is_public()
                    or tmp_uti.uti == "com.apple.macbinary-archive"
                    or tmp_uti.is_dynamic()
                ):
                    tmp_embedded_object = AppleNotesEmbeddedPublicObject(
                        row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], note, backup
                    )
                else:
                    tmp_embedded_object = AppleNotesEmbeddedObject(
                        row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], note
                    )
                if tmp_embedded_object:
                    tmp_embedded_object.conforms_to = tmp_uti.get_conforms_to_string()
            if not tmp_embedded_object:
                tmp_embedded_object = AppleNotesEmbeddedDeletedObject(
                    note_part.attachment_info.attachment_identifier,
                    note_part.attachment_info.type_uti,
                    note,
                )
                tmp_embedded_object.conforms_to = "deleted"
            to_return["to_string"] = to_return["to_string"].replace(
                "\ufffc", f"{{{tmp_embedded_object.to_s()}}}", 1
            )
            to_return["objects"].append(tmp_embedded_object)
        return to_return

    @classmethod
    def to_csv_headers(cls) -> list[str]:
        return [
            "Object Primary Key",
            "Note ID",
            "Parent Object ID",
            "Object UUID",
            "Object Type",
            "Object Filename",
            "Object Filepath on Phone",
            "Object Filepath on Computer",
            "Object User Title",
            "Object Alt Text",
            "Object Token Identifier",
        ]

    def to_csv(self) -> list[list[Any]]:
        rows = [
            [
                self.primary_key,
                self.note.note_id if self.note else None,
                self.get_parent_primary_key(),
                self.uuid,
                self.type,
                self.filename,
                self.filepath,
                self.backup_location,
                self.user_title,
                "",
                "",
            ]
        ]
        for child in self.child_objects:
            rows.extend(child.to_csv())
        for thumb in self.thumbnails:
            rows.extend(thumb.to_csv())
        return rows

    def get_thumbnail_size(self) -> dict[str, int] | None:
        if not self.thumbnails:
            return None
        thumb = self.thumbnails[0]
        return {"width": thumb.width, "height": thumb.height}

    def generate_html(self, individual_files: bool = False) -> Any:
        return self.to_s()

    def generate_html_with_images(self, individual_files: bool = False) -> Any:
        if self.thumbnails:
            for thumb in self.thumbnails:
                if getattr(thumb, "reference_location", None):
                    return thumb.generate_html(individual_files)
        if getattr(self, "reference_location", None):
            root = self.note.folder.to_relative_root(individual_files)
            href_target = f"{root}{self.reference_location}"
            size = self.get_thumbnail_size()
            node = Node(
                tag="a", attrs={"href": href_target, "data-apple-notes-zidentifier": self.uuid}
            )
            img_attrs = {"src": href_target, "data-apple-notes-zidentifier": self.uuid}
            if size and size["width"] > 0:
                img_attrs["width"] = str(size["width"])
            node.add_child(Node(tag="img", attrs=img_attrs))
            return node
        return f"{{{self.type} missing due to not having a file reference location}}"

    def generate_html_with_link(self, label: str, individual_files: bool = False) -> Any:
        if getattr(self, "reference_location", None):
            root = self.note.folder.to_relative_root(individual_files)
            node = Node(
                tag="a",
                attrs={
                    "href": f"{root}{self.reference_location}",
                    "data-apple-notes-zidentifier": self.uuid,
                },
            )
            node.add_child(f"{label} {self.filename}")
            return node
        return f"{{{label} missing due to not having a file reference location}}"

    def prepare_json(self) -> dict[str, Any]:
        backup_location = None
        if self.backup_location is not None:
            backup_location = str(self.backup_location)
        data = {
            "primary_key": self.primary_key,
            "parent_primary_key": self.get_parent_primary_key(),
            "note_id": self.note.note_id if self.note else None,
            "uuid": self.uuid,
            "type": self.type,
            "conforms_to": self.conforms_to,
            "filename": self.filename if self.filename else None,
            "filepath": self.filepath if self.filepath else None,
            "backup_location": backup_location,
            "user_title": self.user_title,
            "is_password_protected": self.is_password_protected,
            "html": render_html(self.generate_html()),
        }
        if self.thumbnails:
            data["thumbnails"] = [thumb.prepare_json() for thumb in self.thumbnails]
        if self.child_objects:
            data["child_objects"] = [child.prepare_json() for child in self.child_objects]
        return data


class AppleNotesEmbeddedInlineAttachment:
    def __init__(
        self, primary_key: Any, uuid: str, uti: str, note: Any, alt_text: str, token_identifier: str
    ) -> None:
        self.primary_key = primary_key
        self.uuid = uuid
        self.type = uti
        self.conforms_to = uti
        self.note = note
        self.alt_text = alt_text
        self.token_identifier = token_identifier
        self.backup = note.backup
        self.database = note.database
        self.logger = note.logger

    def to_s(self) -> str:
        return self.alt_text

    def to_csv(self) -> list[list[Any]]:
        return [
            [
                self.primary_key,
                self.note.note_id,
                "",
                self.uuid,
                self.type,
                "",
                "",
                "",
                "",
                self.alt_text,
                self.token_identifier,
            ]
        ]

    def generate_html(self, individual_files: bool = False) -> Any:
        return self.to_s()

    def prepare_json(self) -> dict[str, Any]:
        return {
            "primary_key": self.primary_key,
            "note_id": self.note.note_id,
            "uuid": self.uuid,
            "type": self.type,
            "conforms_to": self.conforms_to,
            "alt_text": self.alt_text,
            "token_identifier": self.token_identifier,
            "html": render_html(self.generate_html()),
        }


class AppleNotesEmbeddedInlineHashtag(AppleNotesEmbeddedInlineAttachment):
    def to_s(self) -> str:
        return self.alt_text or ""


class AppleNotesEmbeddedInlineMention(AppleNotesEmbeddedInlineAttachment):
    pass


class AppleNotesEmbeddedInlineLink(AppleNotesEmbeddedInlineAttachment):
    pass


class AppleNotesEmbeddedInlineCalculateResult(AppleNotesEmbeddedInlineAttachment):
    pass


class AppleNotesEmbeddedInlineCalculateGraphExpression(AppleNotesEmbeddedInlineAttachment):
    pass


class AppleNotesEmbeddedDeletedObject(AppleNotesEmbeddedObject):
    def __init__(self, uuid: str, uti: str, note: Any) -> None:
        super().__init__("Deleted", uuid, uti, note)

    def to_s(self) -> str:
        return f"{{Deleted embedded {self.type} object which had ZICCLOUDSYNCINGOBJECTS.ZIDENTIFIER: {self.uuid}}}"


class AppleNotesEmbeddedThumbnail(AppleNotesEmbeddedObject):
    def __init__(
        self,
        primary_key: Any,
        uuid: str,
        uti: str,
        note: Any,
        backup: Any,
        height: int,
        width: int,
        parent: Any,
    ) -> None:
        super().__init__(primary_key, uuid, uti, note)
        self.height = height
        self.width = width
        self.parent = parent
        self.filename = ""
        self.filepath = ""
        self.backup = backup
        self.zgeneration = self.get_zgeneration_for_thumbnail()
        if self.backup:
            self.back_up_file()

    def back_up_file(self) -> None:
        self.compute_all_filepaths()
        tmp = self.find_valid_file_path()
        if tmp:
            self.filepath = tmp.filepath()
            self.filename = tmp.filename()
            self.backup_location = tmp.backup_location()
            self.reference_location = self.backup.back_up_file(
                self.filepath,
                self.filename,
                self.backup_location,
                self.is_password_protected,
                self.crypto_password,
                self.crypto_salt,
                self.crypto_iterations,
                self.crypto_key,
                self.crypto_iv,
                self.crypto_tag,
            )

    def set_note(self, note: Any) -> None:
        super().set_note(note)
        self.zgeneration = self.get_zgeneration_for_thumbnail()
        self.back_up_file()

    def to_s(self) -> str:
        return self.to_s_with_data("thumbnail")

    def get_media_filepath(self) -> str:
        return (
            self.get_media_filepath_ios16_and_earlier()
            if self.version < AppleNoteStoreVersion.IOS_VERSION_17
            else self.get_media_filepath_ios17()
        )

    def get_media_filepath_ios16_and_earlier(self) -> str:
        if not self.note:
            return f"[Unknown Account]/Previews/{self.filename}"
        return f"{self.note.account.account_folder}Previews/{self.filename}"

    def get_media_filepath_ios17(self) -> str:
        zgeneration_string = f"{self.uuid}/{self.zgeneration}/" if self.zgeneration else ""
        if not self.note:
            return f"[Unknown Account]/Previews/{self.filename}"
        return f"{self.note.account.account_folder}Previews/{zgeneration_string}{self.filename}"

    def compute_all_filepaths(self) -> None:
        account_prefix = "[Unknown Account]/Previews/"
        if self.note:
            account_prefix = f"{self.note.account.account_folder}Previews/"
        for ext in ["jpg", "png", "jpeg"]:
            if self.is_password_protected:
                self.add_possible_location(f"{account_prefix}{self.uuid}.{ext}.encrypted")
            if self.zgeneration and not self.is_password_protected:
                self.add_possible_location(
                    f"{account_prefix}{self.uuid}/{self.zgeneration}/OrientedPreview.{ext}"
                )
                self.add_possible_location(
                    f"{account_prefix}{self.uuid}/{self.zgeneration}/Preview.{ext}"
                )
            if not self.is_password_protected:
                self.add_possible_location(f"{account_prefix}{self.uuid}.{ext}")
                self.add_possible_location(f"{account_prefix}{self.uuid}-oriented.{ext}")

    def get_media_filename(self) -> str:
        return (
            self.get_media_filename_ios16_and_earlier()
            if self.version < AppleNoteStoreVersion.IOS_VERSION_17
            else self.get_media_filename_ios17()
        )

    def get_media_filename_ios16_and_earlier(self) -> str:
        if self.is_password_protected:
            return f"{self.uuid}.{self.get_thumbnail_extension_ios16_and_earlier()}.encrypted"
        return f"{self.uuid}.{self.get_thumbnail_extension_ios16_and_earlier()}"

    def get_media_filename_ios17(self) -> str:
        if self.is_password_protected:
            return f"{self.uuid}.{self.get_thumbnail_extension_ios17()}.encrypted"
        if self.zgeneration:
            return f"Preview.{self.get_thumbnail_extension_ios17()}"
        return f"{self.uuid}.{self.get_thumbnail_extension_ios17()}"

    def get_zgeneration_for_thumbnail(self) -> str | None:
        if self.version < AppleNoteStoreVersion.IOS_VERSION_17 or not self.database:
            return None
        for row in self.database.execute(
            "SELECT ZGENERATION FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?", (self.uuid,)
        ):
            return row["ZGENERATION"]
        return None

    def get_thumbnail_extension_ios17(self) -> str:
        if self.parent and self.parent.type == "com.apple.notes.gallery":
            return "jpeg"
        if (
            self.parent
            and getattr(self.parent, "parent", None)
            and self.parent.parent.type == "com.apple.notes.gallery"
        ):
            return "jpeg"
        return "png"

    def get_thumbnail_extension_ios16_and_earlier(self) -> str:
        if self.parent and self.parent.type == "com.apple.notes.gallery":
            return "jpg"
        if (
            self.parent
            and getattr(self.parent, "parent", None)
            and self.parent.parent.type == "com.apple.notes.gallery"
        ):
            return "jpg"
        return "png"

    def generate_html(self, individual_files: bool) -> Any:
        if self.parent and getattr(self, "reference_location", None):
            href = self.reference_location
            if getattr(self.parent, "reference_location", None):
                href = self.parent.reference_location
            root = self.note.folder.to_relative_root(individual_files)
            node = Node(
                tag="a",
                attrs={"href": f"{root}{href}", "data-apple-notes-zidentifier": self.parent.uuid},
            )
            node.add_child(Node(tag="img", attrs={"src": f"{root}{self.reference_location}"}))
            return node
        return "{Thumbnail missing due to not having file reference point}"

    def prepare_json(self) -> dict[str, Any]:
        backup_location = None
        if self.backup_location is not None:
            backup_location = str(self.backup_location)
        return {
            "primary_key": self.primary_key,
            "parent_primary_key": self.get_parent_primary_key(),
            "note_id": self.note.note_id if self.note else None,
            "uuid": self.uuid,
            "type": self.type,
            "filename": self.filename or None,
            "filepath": self.filepath or None,
            "backup_location": backup_location,
            "is_password_protected": self.is_password_protected,
        }


class AppleNotesEmbeddedPublicJpeg(AppleNotesEmbeddedObject):
    def __init__(
        self, primary_key: Any, uuid: str, uti: str, note: Any, backup: Any, parent: Any
    ) -> None:
        self.parent = parent
        super().__init__(primary_key, uuid, uti, note)
        self.filename = self.get_media_filename()
        self.filepath = self.get_media_filepath()
        self.height = 0
        self.width = 0
        self.add_possible_location(self.filepath)
        tmp = self.find_valid_file_path()
        if tmp:
            self.backup_location = tmp.backup_location()
            self.filepath = tmp.filepath()
            self.filename = tmp.filename()
            self.reference_location = self.backup.back_up_file(
                self.filepath,
                self.filename,
                self.backup_location,
                self.is_password_protected,
                self.crypto_password,
                self.crypto_salt,
                self.crypto_iterations,
                self.crypto_key,
                getattr(self, "crypto_asset_iv", None),
                getattr(self, "crypto_asset_tag", None),
            )

    def add_cryptographic_settings(self) -> None:
        for row in self.database.execute(
            "SELECT ZMEDIA FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?", (self.uuid,)
        ):
            for media_row in self.database.execute(
                "SELECT ZCRYPTOINITIALIZATIONVECTOR, ZCRYPTOTAG, ZCRYPTOSALT, ZCRYPTOITERATIONCOUNT, "
                "ZCRYPTOVERIFIER, ZCRYPTOWRAPPEDKEY, ZASSETCRYPTOTAG, ZASSETCRYPTOINITIALIZATIONVECTOR "
                "FROM ZICCLOUDSYNCINGOBJECT WHERE Z_PK=?",
                (row["ZMEDIA"],),
            ):
                self.crypto_iv = media_row["ZCRYPTOINITIALIZATIONVECTOR"]
                self.crypto_tag = media_row["ZCRYPTOTAG"]
                self.crypto_asset_tag = media_row["ZASSETCRYPTOTAG"]
                self.crypto_asset_iv = media_row["ZASSETCRYPTOINITIALIZATIONVECTOR"]
                self.crypto_salt = media_row["ZCRYPTOSALT"]
                self.crypto_iterations = media_row["ZCRYPTOITERATIONCOUNT"]
                self.crypto_key = media_row["ZCRYPTOVERIFIER"] or media_row["ZCRYPTOWRAPPEDKEY"]
        self.crypto_password = self.note.crypto_password

    def to_s(self) -> str:
        return self.to_s_with_data("image")

    def get_media_uuid(self) -> str | None:
        return self.get_media_uuid_from_zidentifier(self.uuid)

    def get_media_filepath(self) -> str:
        return self.get_media_filepath_with_uuid_and_filename()

    def get_media_filename(self) -> str | None:
        unapplied_col = (
            "ZUNAPPLIEDENCRYPTEDRECORDDATA"
            if self.version >= AppleNoteStoreVersion.IOS_VERSION_18
            else "ZUNAPPLIEDENCRYPTEDRECORD"
        )
        for row in self.database.execute(
            "SELECT ZMEDIA FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?", (self.uuid,)
        ):
            for media_row in self.database.execute(
                f"SELECT ZFILENAME, ZENCRYPTEDVALUESJSON, ZCRYPTOWRAPPEDKEY, ZCRYPTOINITIALIZATIONVECTOR, ZCRYPTOSALT, ZCRYPTOTAG, ZCRYPTOITERATIONCOUNT, {unapplied_col} FROM ZICCLOUDSYNCINGOBJECT WHERE Z_PK=?",
                (row["ZMEDIA"],),
            ):
                filename = media_row["ZFILENAME"]
                if self.is_password_protected:
                    encrypted_values = media_row["ZENCRYPTEDVALUESJSON"]
                    crypto_tag = media_row["ZCRYPTOTAG"]
                    crypto_salt = media_row["ZCRYPTOSALT"]
                    crypto_iterations = media_row["ZCRYPTOITERATIONCOUNT"]
                    crypto_key = media_row["ZCRYPTOWRAPPEDKEY"]
                    crypto_iv = media_row["ZCRYPTOINITIALIZATIONVECTOR"]
                    if media_row[unapplied_col]:
                        values = extract_record_values(media_row[unapplied_col])
                        if values:
                            encrypted_values = values.get("EncryptedValues")
                            crypto_iv = values.get("CryptoInitializationVector")
                            crypto_tag = values.get("CryptoTag")
                            crypto_salt = values.get("CryptoSalt")
                            crypto_iterations = values.get("CryptoIterationCount")
                            crypto_key = values.get("CryptoWrappedKey")
                    decrypt_result = self.backup.decrypter.decrypt_with_password(
                        self.crypto_password,
                        crypto_salt,
                        crypto_iterations,
                        crypto_key,
                        crypto_iv,
                        crypto_tag,
                        encrypted_values,
                        f"{self.__class__.__name__} {self.uuid}",
                    )
                    if decrypt_result:
                        parsed = json.loads(decrypt_result["plaintext"])
                        filename = parsed.get("filename")
                return filename
        return None

    def generate_html(self, individual_files: bool = False) -> Any:
        return self.generate_html_with_images(individual_files)


class AppleNotesEmbeddedPublicAudio(AppleNotesEmbeddedObject):
    def __init__(
        self, primary_key: Any, uuid: str, uti: str, note: Any, backup: Any, parent: Any
    ) -> None:
        self.parent = parent
        super().__init__(primary_key, uuid, uti, note)
        self.filename = self.get_media_filename()
        self.filepath = self.get_media_filepath()
        self.add_possible_location(self.filepath)
        tmp = self.find_valid_file_path()
        if tmp:
            self.backup_location = tmp.backup_location()
            self.filepath = tmp.filepath()
            self.filename = tmp.filename()
            self.reference_location = self.backup.back_up_file(
                self.filepath,
                self.filename,
                self.backup_location,
                self.is_password_protected,
                self.crypto_password,
                self.crypto_salt,
                self.crypto_iterations,
                self.crypto_key,
                getattr(self, "crypto_asset_iv", None),
                getattr(self, "crypto_asset_tag", None),
            )

    def to_s(self) -> str:
        return self.to_s_with_data("audio")

    def get_media_uuid(self) -> str | None:
        for row in self.database.execute(
            "SELECT ZMEDIA FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?", (self.uuid,)
        ):
            for media_row in self.database.execute(
                "SELECT ZIDENTIFIER FROM ZICCLOUDSYNCINGOBJECT WHERE Z_PK=?", (row["ZMEDIA"],)
            ):
                return media_row["ZIDENTIFIER"]
        return None

    def get_media_filepath(self) -> str:
        return self.get_media_filepath_with_uuid_and_filename()

    def get_media_filename(self) -> str | None:
        return self.get_media_filename_from_zfilename()

    def generate_html(self, individual_files: bool = False) -> Any:
        return self.generate_html_with_link("Audio", individual_files)


class AppleNotesEmbeddedPublicVideo(AppleNotesEmbeddedObject):
    def __init__(
        self, primary_key: Any, uuid: str, uti: str, note: Any, backup: Any, parent: Any
    ) -> None:
        self.parent = parent
        super().__init__(primary_key, uuid, uti, note)
        self.filename = self.get_media_filename()
        self.filepath = self.get_media_filepath()
        self.add_possible_location(self.filepath)
        tmp = self.find_valid_file_path()
        if tmp:
            self.backup_location = tmp.backup_location()
            self.filepath = tmp.filepath()
            self.filename = tmp.filename()
            self.reference_location = self.backup.back_up_file(
                self.filepath,
                self.filename,
                self.backup_location,
                self.is_password_protected,
                self.crypto_password,
                self.crypto_salt,
                self.crypto_iterations,
                self.crypto_key,
                getattr(self, "crypto_asset_iv", None),
                getattr(self, "crypto_asset_tag", None),
            )

    def to_s(self) -> str:
        return self.to_s_with_data("video")

    def get_media_uuid(self) -> str | None:
        for row in self.database.execute(
            "SELECT ZMEDIA FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?", (self.uuid,)
        ):
            for media_row in self.database.execute(
                "SELECT ZIDENTIFIER FROM ZICCLOUDSYNCINGOBJECT WHERE Z_PK=?", (row["ZMEDIA"],)
            ):
                return media_row["ZIDENTIFIER"]
        return None

    def get_media_filepath(self) -> str:
        return self.get_media_filepath_with_uuid_and_filename()

    def get_media_filename(self) -> str | None:
        return self.get_media_filename_from_zfilename()

    def generate_html(self, individual_files: bool = False) -> Any:
        return self.generate_html_with_images(individual_files)


class AppleNotesEmbeddedPublicVCard(AppleNotesEmbeddedObject):
    def __init__(self, primary_key: Any, uuid: str, uti: str, note: Any, backup: Any) -> None:
        super().__init__(primary_key, uuid, uti, note)
        self.filename = self.get_media_filename()
        self.filepath = self.get_media_filepath()
        self.backup = backup
        self.add_possible_location(self.filepath)
        tmp = self.find_valid_file_path()
        if tmp:
            self.backup_location = tmp.backup_location()
            self.filepath = tmp.filepath()
            self.filename = tmp.filename()
            self.reference_location = self.backup.back_up_file(
                self.filepath,
                self.filename,
                self.backup_location,
                self.is_password_protected,
                self.crypto_password,
                self.crypto_salt,
                self.crypto_iterations,
                self.crypto_key,
                getattr(self, "crypto_asset_iv", None),
                getattr(self, "crypto_asset_tag", None),
            )

    def to_s(self) -> str:
        return self.to_s_with_data("VCard")

    def get_media_uuid(self) -> str | None:
        return self.get_media_uuid_from_zidentifier(self.uuid)

    def get_media_filepath(self) -> str:
        return self.get_media_filepath_with_uuid_and_filename()

    def get_media_filename(self) -> str | None:
        return self.get_media_filename_from_zfilename()

    def generate_html(self, individual_files: bool = False) -> Any:
        return self.generate_html_with_link("VCard", individual_files)


class AppleNotesEmbeddedDocument(AppleNotesEmbeddedObject):
    def __init__(self, primary_key: Any, uuid: str, uti: str, note: Any, backup: Any) -> None:
        super().__init__(primary_key, uuid, uti, note)
        self.filename = self.get_media_filename()
        self.filepath = self.get_media_filepath()
        self.backup = backup
        self.add_possible_location(self.filepath)
        tmp = self.find_valid_file_path()
        if tmp:
            self.backup_location = tmp.backup_location()
            self.filepath = tmp.filepath()
            self.filename = tmp.filename()
            self.reference_location = self.backup.back_up_file(
                self.filepath,
                self.filename,
                self.backup_location,
                self.is_password_protected,
                self.crypto_password,
                self.crypto_salt,
                self.crypto_iterations,
                self.crypto_key,
                getattr(self, "crypto_asset_iv", None),
                getattr(self, "crypto_asset_tag", None),
            )

    def to_s(self) -> str:
        return self.to_s_with_data("document")

    def get_media_uuid(self) -> str | None:
        return self.get_media_uuid_from_zidentifier(self.uuid)

    def get_media_filepath(self) -> str:
        return self.get_media_filepath_with_uuid_and_filename()

    def get_media_filename(self) -> str | None:
        return self.get_media_filename_from_zfilename()

    def generate_html(self, individual_files: bool = False) -> Any:
        return self.generate_html_with_link("Document", individual_files)


class AppleNotesEmbeddedPublicObject(AppleNotesEmbeddedObject):
    def __init__(self, primary_key: Any, uuid: str, uti: str, note: Any, backup: Any) -> None:
        super().__init__(primary_key, uuid, uti, note)
        self.filename = self.get_media_filename()
        self.filepath = self.get_media_filepath()
        self.backup = backup
        self.add_possible_location(self.filepath)
        tmp = self.find_valid_file_path()
        if tmp:
            self.backup_location = tmp.backup_location()
            self.filepath = tmp.filepath()
            self.filename = tmp.filename()
            self.reference_location = self.backup.back_up_file(
                self.filepath,
                self.filename,
                self.backup_location,
                self.is_password_protected,
                self.crypto_password,
                self.crypto_salt,
                self.crypto_iterations,
                self.crypto_key,
                getattr(self, "crypto_asset_iv", None),
                getattr(self, "crypto_asset_tag", None),
            )

    def to_s(self) -> str:
        return self.to_s_with_data("object")

    def get_media_uuid(self) -> str | None:
        return self.get_media_uuid_from_zidentifier(self.uuid)

    def get_media_filepath(self) -> str:
        return self.get_media_filepath_with_uuid_and_filename()

    def get_media_filename(self) -> str | None:
        return self.get_media_filename_from_zfilename()

    def generate_html(self, individual_files: bool = False) -> Any:
        return self.generate_html_with_link("File", individual_files)


class AppleNotesEmbeddedPublicURL(AppleNotesEmbeddedObject):
    def __init__(self, primary_key: Any, uuid: str, uti: str, note: Any) -> None:
        super().__init__(primary_key, uuid, uti, note)
        self.url = self.get_referenced_url()

    def to_s(self) -> str:
        return super().to_s() + f" pointing to {self.url}"

    def get_referenced_url(self) -> str | None:
        if self.is_password_protected:
            unapplied_col = (
                "ZUNAPPLIEDENCRYPTEDRECORDDATA"
                if self.version >= AppleNoteStoreVersion.IOS_VERSION_18
                else "ZUNAPPLIEDENCRYPTEDRECORD"
            )
            query = f"SELECT ZENCRYPTEDVALUESJSON, {unapplied_col} FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?"
            for row in self.database.execute(query, (self.uuid,)):
                encrypted_values = row["ZENCRYPTEDVALUESJSON"]
                if row[unapplied_col]:
                    values = extract_record_values(row[unapplied_col])
                    if values:
                        encrypted_values = values.get("EncryptedValues")
                decrypt_result = self.backup.decrypter.decrypt_with_password(
                    self.crypto_password,
                    self.crypto_salt,
                    self.crypto_iterations,
                    self.crypto_key,
                    self.crypto_iv,
                    self.crypto_tag,
                    encrypted_values,
                    f"{self.__class__.__name__} {self.uuid}",
                )
                if decrypt_result:
                    parsed = json.loads(decrypt_result["plaintext"])
                    return parsed.get("urlString")
        else:
            for row in self.database.execute(
                "SELECT ZURLSTRING FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?", (self.uuid,)
            ):
                return row["ZURLSTRING"]
        return None

    def generate_html(self, individual_files: bool = False) -> Any:
        from .html import Node

        root = self.note.folder.to_relative_root(individual_files)
        node = Node(tag="span")
        if self.thumbnails and getattr(self.thumbnails[0], "reference_location", None):
            node.add_child(
                Node(tag="img", attrs={"src": f"{root}{self.thumbnails[0].reference_location}"})
            )
        link = Node(tag="a", attrs={"href": self.url or ""})
        link.add_child(self.url or "")
        node.add_child(link)
        return node

    def prepare_json(self) -> dict[str, Any]:
        data = super().prepare_json()
        data["url"] = self.url
        return data


class AppleNotesEmbeddedPDF(AppleNotesEmbeddedPublicObject):
    def generate_html(self, individual_files: bool = False) -> Any:
        return self.generate_html_with_link("PDF", individual_files)


class AppleNotesEmbeddedCalendar(AppleNotesEmbeddedPublicObject):
    def generate_html(self, individual_files: bool = False) -> Any:
        return self.generate_html_with_link("Calendar", individual_files)


class AppleNotesEmbeddedGallery(AppleNotesEmbeddedObject):
    def __init__(self, primary_key: Any, uuid: str, uti: str, note: Any, backup: Any) -> None:
        super().__init__(primary_key, uuid, uti, note)
        self.filename = None
        self.filepath = None
        self.backup = backup
        self.add_gallery_children()

    def add_gallery_children(self) -> None:
        gzipped_data = None
        if self.is_password_protected:
            unapplied_col = (
                "ZUNAPPLIEDENCRYPTEDRECORDDATA"
                if self.version >= AppleNoteStoreVersion.IOS_VERSION_18
                else "ZUNAPPLIEDENCRYPTEDRECORD"
            )
            query = f"SELECT ZENCRYPTEDVALUESJSON, {unapplied_col} FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?"
            for row in self.database.execute(query, (self.uuid,)):
                encrypted_values = row["ZENCRYPTEDVALUESJSON"]
                if row[unapplied_col]:
                    values = extract_record_values(row[unapplied_col])
                    if values:
                        encrypted_values = values.get("EncryptedValues")
                decrypt_result = self.backup.decrypter.decrypt_with_password(
                    self.crypto_password,
                    self.crypto_salt,
                    self.crypto_iterations,
                    self.crypto_key,
                    self.crypto_iv,
                    self.crypto_tag,
                    encrypted_values,
                    f"AppleNotesEmbeddedGallery {self.uuid}",
                )
                if decrypt_result:
                    parsed = json.loads(decrypt_result["plaintext"])
                    gzipped_data = base64.b64decode(parsed.get("mergeableData", ""))
        else:
            mergeable_column = (
                "ZMERGEABLEDATA1"
                if self.note.version >= AppleNoteStoreVersion.IOS_VERSION_13
                else "ZMERGEABLEDATA"
            )
            query = f"SELECT {mergeable_column} FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?"
            for row in self.database.execute(query, (self.uuid,)):
                gzipped_data = row[mergeable_column]
        if not gzipped_data:
            return
        gunzipped = zlib.decompress(gzipped_data, zlib.MAX_WBITS | 16)
        proto = notestore_pb2.MergableDataProto()
        proto.ParseFromString(gunzipped)
        order: dict[int, str] = {}
        current_uuid = None
        current_order = None
        for (
            entry
        ) in proto.mergable_data_object.mergeable_data_object_data.mergeable_data_object_entry:
            if entry.custom_map:
                current_uuid = entry.custom_map.map_entry[0].value.string_value
            if entry.unknown_message:
                current_order = entry.unknown_message.unknown_entry.unknown_int2
            if current_uuid and current_order is not None:
                order[int(current_order)] = current_uuid
                current_uuid = None
                current_order = None
        for key in sorted(order.keys()):
            self.create_child_from_uuid(order[key])

    def create_child_from_uuid(self, uuid: str) -> None:
        query = "SELECT Z_PK, ZIDENTIFIER, ZTYPEUTI FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?"
        for row in self.database.execute(query, (uuid,)):
            child = AppleNotesEmbeddedPublicJpeg(
                row["Z_PK"], row["ZIDENTIFIER"], row["ZTYPEUTI"], self.note, self.backup, self
            )
            child.search_and_add_thumbnails()
            self.add_child(child)

    def generate_html(self, individual_files: bool = False) -> Any:
        from .html import Node

        node = Node(tag="div")
        for child in self.child_objects:
            node.add_child(child.generate_html(individual_files))
        return node


class AppleNotesEmbeddedPaperDocScan(AppleNotesEmbeddedObject):
    def __init__(self, primary_key: Any, uuid: str, uti: str, note: Any, backup: Any) -> None:
        super().__init__(primary_key, uuid, uti, note)
        self.filename = ""
        self.filepath = ""
        self.backup = backup
        self.zgeneration = self.get_zgeneration_for_fallback_pdf()
        self.compute_all_filepaths()
        tmp = self.find_valid_file_path()
        if tmp:
            self.filepath = tmp.filepath()
            self.filename = tmp.filename()
            self.backup_location = tmp.backup_location()
            self.reference_location = self.backup.back_up_file(
                self.filepath,
                self.filename,
                self.backup_location,
                self.is_password_protected,
                self.crypto_password,
                self.crypto_salt,
                self.crypto_iterations,
                self.crypto_key,
                getattr(self, "crypto_iv", None),
                getattr(self, "crypto_tag", None),
            )

    def add_cryptographic_settings(self) -> None:
        query = (
            "SELECT ZCRYPTOINITIALIZATIONVECTOR, ZCRYPTOTAG, ZCRYPTOSALT, ZCRYPTOITERATIONCOUNT, "
            "ZCRYPTOVERIFIER, ZCRYPTOWRAPPEDKEY, ZFALLBACKIMAGECRYPTOTAG, ZFALLBACKIMAGECRYPTOINITIALIZATIONVECTOR "
            "FROM ZICCLOUDSYNCINGOBJECT WHERE Z_PK=?"
        )
        for row in self.database.execute(query, (self.primary_key,)):
            self.crypto_iv = row["ZCRYPTOINITIALIZATIONVECTOR"]
            self.crypto_tag = row["ZCRYPTOTAG"]
            self.crypto_fallback_tag = row["ZFALLBACKIMAGECRYPTOTAG"]
            self.crypto_fallback_iv = row["ZFALLBACKIMAGECRYPTOINITIALIZATIONVECTOR"]
            self.crypto_salt = row["ZCRYPTOSALT"]
            self.crypto_iterations = row["ZCRYPTOITERATIONCOUNT"]
            self.crypto_key = row["ZCRYPTOVERIFIER"] or row["ZCRYPTOWRAPPEDKEY"]
        self.crypto_password = self.note.crypto_password

    def to_s(self) -> str:
        return self.to_s_with_data("scan")

    def get_zgeneration_for_fallback_pdf(self) -> str:
        if self.note.notestore.version < AppleNoteStoreVersion.IOS_VERSION_17:
            return ""
        for row in self.database.execute(
            "SELECT ZFALLBACKPDFGENERATION FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?",
            (self.uuid,),
        ):
            return row["ZFALLBACKPDFGENERATION"]
        return ""

    def compute_all_filepaths(self) -> None:
        account_prefix = "[Unknown Account]/FallbackPDFs/"
        if self.note:
            account_prefix = f"{self.note.account.account_folder}FallbackPDFs/"
        zgeneration = self.get_zgeneration_for_fallback_pdf()
        if self.is_password_protected:
            self.add_possible_location(f"{account_prefix}{self.uuid}.pdf.encrypted")
        else:
            self.add_possible_location(f"{account_prefix}{self.uuid}.pdf")
        if zgeneration:
            if self.is_password_protected:
                self.add_possible_location(
                    f"{account_prefix}{self.uuid}/{zgeneration}/FallbackPDF.pdf.encrypted"
                )
            else:
                self.add_possible_location(
                    f"{account_prefix}{self.uuid}/{zgeneration}/FallbackPDF.pdf"
                )

    def generate_html(self, individual_files: bool = False) -> Any:
        return self.generate_html_with_images(individual_files)


class AppleNotesEmbeddedDrawing(AppleNotesEmbeddedObject):
    def __init__(self, primary_key: Any, uuid: str, uti: str, note: Any, backup: Any) -> None:
        super().__init__(primary_key, uuid, uti, note)
        self.filename = ""
        self.filepath = ""
        self.backup = backup
        self.zgeneration = self.get_zgeneration_for_fallback_image()
        self.compute_all_filepaths()
        tmp = self.find_valid_file_path()
        if tmp:
            self.filepath = tmp.filepath()
            self.filename = tmp.filename()
            self.backup_location = tmp.backup_location()
            self.reference_location = self.backup.back_up_file(
                self.filepath,
                self.filename,
                self.backup_location,
                self.is_password_protected,
                self.crypto_password,
                self.crypto_salt,
                self.crypto_iterations,
                self.crypto_key,
                getattr(self, "crypto_fallback_iv", None),
                getattr(self, "crypto_fallback_tag", None),
            )

    def add_cryptographic_settings(self) -> None:
        query = (
            "SELECT ZCRYPTOINITIALIZATIONVECTOR, ZCRYPTOTAG, ZCRYPTOSALT, ZCRYPTOITERATIONCOUNT, "
            "ZCRYPTOVERIFIER, ZCRYPTOWRAPPEDKEY, ZFALLBACKIMAGECRYPTOTAG, ZFALLBACKIMAGECRYPTOINITIALIZATIONVECTOR "
            "FROM ZICCLOUDSYNCINGOBJECT WHERE Z_PK=?"
        )
        for row in self.database.execute(query, (self.primary_key,)):
            self.crypto_iv = row["ZCRYPTOINITIALIZATIONVECTOR"]
            self.crypto_tag = row["ZCRYPTOTAG"]
            self.crypto_fallback_tag = row["ZFALLBACKIMAGECRYPTOTAG"]
            self.crypto_fallback_iv = row["ZFALLBACKIMAGECRYPTOINITIALIZATIONVECTOR"]
            self.crypto_salt = row["ZCRYPTOSALT"]
            self.crypto_iterations = row["ZCRYPTOITERATIONCOUNT"]
            self.crypto_key = row["ZCRYPTOVERIFIER"] or row["ZCRYPTOWRAPPEDKEY"]
        self.crypto_password = self.note.crypto_password

    def to_s(self) -> str:
        return self.to_s_with_data("drawing")

    def get_zgeneration_for_fallback_image(self) -> str:
        if self.note.notestore.version < AppleNoteStoreVersion.IOS_VERSION_17:
            return ""
        for row in self.database.execute(
            "SELECT ZFALLBACKIMAGEGENERATION FROM ZICCLOUDSYNCINGOBJECT WHERE ZIDENTIFIER=?",
            (self.uuid,),
        ):
            return row["ZFALLBACKIMAGEGENERATION"]
        return ""

    def compute_all_filepaths(self) -> None:
        account_prefix = "[Unknown Account]/FallbackImages/"
        if self.note:
            account_prefix = f"{self.note.account.account_folder}FallbackImages/"
        for ext in ["jpeg", "png", "jpg"]:
            if self.is_password_protected:
                self.add_possible_location(f"{account_prefix}{self.uuid}.{ext}.encrypted")
                self.add_possible_location(
                    f"{account_prefix}{self.uuid}/{self.zgeneration}/FallbackImage.{ext}.encrypted"
                )
            else:
                self.add_possible_location(f"{account_prefix}{self.uuid}.{ext}")
                self.add_possible_location(
                    f"{account_prefix}{self.uuid}/{self.zgeneration}/FallbackImage.{ext}"
                )

    def generate_html(self, individual_files: bool = False) -> Any:
        return self.generate_html_with_images(individual_files)


class AppleNotesEmbeddedTable(AppleNotesEmbeddedObject):
    LEFT_TO_RIGHT_DIRECTION = "CRTableColumnDirectionLeftToRight"
    RIGHT_TO_LEFT_DIRECTION = "CRTableColumnDirectionRightToLeft"

    def __init__(self, primary_key: Any, uuid: str, uti: str, note: Any) -> None:
        super().__init__(primary_key, uuid, uti, note)
        self.reconstructed_table: list[list[str]] = []
        self.reconstructed_table_html: list[list[Any]] = []
        self.row_items: list[Any] = []
        self.table_objects: list[Any] = []
        self.uuid_items: list[Any] = []
        self.type_items: list[Any] = []
        self.key_items: list[Any] = []
        self.total_rows = 0
        self.total_columns = 0
        self.row_indices: dict[int, int] = {}
        self.column_indices: dict[int, int] = {}
        self.table_direction = self.LEFT_TO_RIGHT_DIRECTION

    def to_s(self) -> str:
        string_to_add = " with cells: "
        for row in self.reconstructed_table:
            string_to_add += "\n"
            for column in row:
                string_to_add += f"\t{column}"
        return super().to_s() + string_to_add

    def get_target_uuid_from_object_entry(self, object_entry: Any) -> int:
        return object_entry.custom_map.map_entry[0].value.unsigned_integer_value

    def initialize_table(self) -> None:
        for _ in range(self.total_rows):
            self.reconstructed_table.append(["" for _ in range(self.total_columns)])
            self.reconstructed_table_html.append(["" for _ in range(self.total_columns)])

    def parse_rows(self, object_entry: Any) -> None:
        self.total_rows = 0
        for attachment in object_entry.ordered_set.ordering.array.attachment:
            self.row_indices[self.uuid_items.index(attachment.uuid)] = self.total_rows
            self.total_rows += 1
        for element in object_entry.ordered_set.ordering.contents.element:
            key_object = self.get_target_uuid_from_object_entry(
                self.table_objects[element.key.object_index]
            )
            value_object = self.get_target_uuid_from_object_entry(
                self.table_objects[element.value.object_index]
            )
            self.row_indices[value_object] = self.row_indices[key_object]

    def parse_columns(self, object_entry: Any) -> None:
        self.total_columns = 0
        for attachment in object_entry.ordered_set.ordering.array.attachment:
            self.column_indices[self.uuid_items.index(attachment.uuid)] = self.total_columns
            self.total_columns += 1
        for element in object_entry.ordered_set.ordering.contents.element:
            key_object = self.get_target_uuid_from_object_entry(
                self.table_objects[element.key.object_index]
            )
            value_object = self.get_target_uuid_from_object_entry(
                self.table_objects[element.value.object_index]
            )
            self.column_indices[value_object] = self.column_indices[key_object]

    def parse_cell_columns(self, object_entry: Any) -> None:
        from .note import AppleNote

        for column in object_entry.dictionary.element:
            current_column = self.get_target_uuid_from_object_entry(
                self.table_objects[column.key.object_index]
            )
            target_dict = self.table_objects[column.value.object_index]
            for row in target_dict.dictionary.element:
                current_row = self.get_target_uuid_from_object_entry(
                    self.table_objects[row.key.object_index]
                )
                target_cell = self.table_objects[row.value.object_index]
                replaced = AppleNotesEmbeddedObject.generate_embedded_objects(
                    self.note, target_cell
                )
                cell_html = AppleNote.htmlify_document(target_cell, replaced["objects"])
                cell_string = replaced.get("to_string") or ""
                if current_row in self.row_indices and current_column in self.column_indices:
                    self.reconstructed_table[self.row_indices[current_row]][
                        self.column_indices[current_column]
                    ] = cell_string
                    self.reconstructed_table_html[self.row_indices[current_row]][
                        self.column_indices[current_column]
                    ] = cell_html
                for obj in replaced["objects"]:
                    self.note.embedded_objects_recursive.append(obj)

    def parse_table(self, object_entry: Any) -> None:
        if (
            object_entry.custom_map
            and self.type_items[object_entry.custom_map.type] == "com.apple.notes.ICTable"
        ):
            need_cell_columns = None
            for map_entry in object_entry.custom_map.map_entry:
                key = self.key_items[map_entry.key - 1] if map_entry.key > 0 else None
                if key == "crTableColumnDirection":
                    pass
                elif key == "crRows":
                    self.parse_rows(self.table_objects[map_entry.value.object_index])
                elif key == "crColumns":
                    self.parse_columns(self.table_objects[map_entry.value.object_index])
                elif key == "cellColumns":
                    need_cell_columns = self.table_objects[map_entry.value.object_index]
                if self.total_rows > 0 and self.total_columns > 0 and need_cell_columns:
                    if not self.reconstructed_table:
                        self.initialize_table()
                    self.parse_cell_columns(need_cell_columns)
                    need_cell_columns = None
            if self.table_direction == self.RIGHT_TO_LEFT_DIRECTION:
                for row in self.reconstructed_table:
                    row.reverse()
                for row in self.reconstructed_table_html:
                    row.reverse()

    def rebuild_table(self) -> None:
        if not self.gzipped_data:
            self.gzipped_data = self.fetch_mergeable_data_by_uuid(self.uuid)
        if not self.gzipped_data:
            return
        mergeable_data = zlib.decompress(self.gzipped_data, zlib.MAX_WBITS | 16)
        proto = notestore_pb2.MergableDataProto()
        proto.ParseFromString(mergeable_data)
        self.key_items = list(
            proto.mergable_data_object.mergeable_data_object_data.mergeable_data_object_key_item
        )
        self.type_items = list(
            proto.mergable_data_object.mergeable_data_object_data.mergeable_data_object_type_item
        )
        self.uuid_items = list(
            proto.mergable_data_object.mergeable_data_object_data.mergeable_data_object_uuid_item
        )
        self.table_objects = list(
            proto.mergable_data_object.mergeable_data_object_data.mergeable_data_object_entry
        )
        for entry in self.table_objects:
            if entry.custom_map and entry.custom_map.map_entry:
                if (
                    entry.custom_map.map_entry[0].key
                    == self.key_items.index("crTableColumnDirection") + 1
                ):
                    self.table_direction = entry.custom_map.map_entry[0].value.string_value
        for entry in self.table_objects:
            if (
                entry.custom_map
                and self.type_items[entry.custom_map.type] == "com.apple.notes.ICTable"
            ):
                self.parse_table(entry)

    def generate_html(self, individual_files: bool = False) -> Any:
        from .html import Node

        if not self.reconstructed_table_html:
            return self.to_s()
        table = Node(tag="table")
        for row in self.reconstructed_table_html:
            tr = Node(tag="tr")
            for column in row:
                td = Node(tag="td")
                if isinstance(column, Node):
                    td.add_child(column)
                else:
                    td.add_child(column)
                tr.add_child(td)
            table.add_child(tr)
        return table

    def prepare_json(self) -> dict[str, Any]:
        data = super().prepare_json()
        data["table"] = []
        for row in self.reconstructed_table:
            data["table"].append(list(row))
        return data
