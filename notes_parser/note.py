"""Note parsing and rendering."""

from __future__ import annotations

import logging
from typing import Any

from google.protobuf.json_format import MessageToDict

from .cloudkit import AppleCloudKitRecord
from .embedded import (
    AppleNotesEmbeddedInlineHashtag,
    AppleNotesEmbeddedInlineMention,
    AppleNotesEmbeddedObject,
)
from .html import Node, htmlify_document, render_html
from .proto import notestore_pb2
from .utils import core_time_to_str, gunzip_bytes, is_gzip
from .versions import AppleNoteStoreVersion


class AppleNote(AppleCloudKitRecord):
    STYLE_TYPE_DEFAULT = -1
    STYLE_TYPE_TITLE = 0
    STYLE_TYPE_HEADING = 1
    STYLE_TYPE_SUBHEADING = 2
    STYLE_TYPE_MONOSPACED = 4
    STYLE_TYPE_DOTTED_LIST = 100
    STYLE_TYPE_DASHED_LIST = 101
    STYLE_TYPE_NUMBERED_LIST = 102
    STYLE_TYPE_CHECKBOX = 103

    STYLE_TYPE_BLOCK_QUOTE = 1

    STYLE_ALIGNMENT_LEFT = 0
    STYLE_ALIGNMENT_CENTER = 1
    STYLE_ALIGNMENT_RIGHT = 2
    STYLE_ALIGNMENT_JUSTIFY = 3

    FONT_TYPE_DEFAULT = 0
    FONT_TYPE_BOLD = 1
    FONT_TYPE_ITALIC = 2
    FONT_TYPE_BOLD_ITALIC = 3

    def __init__(
        self,
        primary_key: int,
        note_id: int,
        title: str,
        data: bytes,
        creation_time: int,
        modify_time: int,
        account: Any,
        folder: Any,
    ) -> None:
        super().__init__()
        self.plaintext: str | None = None
        self.decompressed_data: bytes | None = None
        self.encrypted_data: bytes | None = None
        self.widget_snippet: str | None = None
        self.note_proto = None
        self.crypto_iv = None
        self.crypto_tag = None
        self.crypto_key = None
        self.crypto_salt = None
        self.crypto_iterations = None
        self.crypto_password = None
        self.is_password_protected = False
        self.embedded_objects: list[Any] = []
        self.embedded_objects_recursive: list[Any] = []
        self.primary_key = primary_key
        self.note_id = note_id
        self.title = title
        self.compressed_data = data
        self.creation_time = core_time_to_str(creation_time)
        self.modify_time = core_time_to_str(modify_time)
        self.account = account
        self.folder = folder
        self.notestore = None
        self.database = None
        self.backup = None
        self.logger = logging.getLogger("notes_parser")
        self.uuid = ""
        self.version = AppleNoteStoreVersion()
        self.is_pinned = False
        self.html_cache: dict[tuple[bool, bool], Node] = {}

    def set_notestore(self, notestore: Any) -> None:
        self.notestore = notestore
        self.database = notestore.database
        self.backup = notestore.backup
        self.logger = self.backup.logger if self.backup else self.logger

    def process_note(self) -> None:
        if self.version.legacy():
            self.plaintext = (
                self.compressed_data.decode("utf-8", errors="ignore")
                if isinstance(self.compressed_data, (bytes, bytearray))
                else str(self.compressed_data)
            )
            self.compressed_data = None
            return
        self.is_compressed = is_gzip(self.compressed_data)
        if self.is_compressed:
            self.decompress_data()
        if self.decompressed_data:
            self.extract_plaintext()
            if self.plaintext and self.database:
                self.replace_embedded_objects()

    def extract_plaintext(self) -> None:
        if not self.decompressed_data:
            return
        try:
            proto = notestore_pb2.NoteStoreProto()
            proto.ParseFromString(self.decompressed_data)
            self.plaintext = proto.document.note.note_text
            self.note_proto = proto
        except Exception:
            self.logger.error("Error parsing protobuf for Note %s", self.note_id)

    def replace_embedded_objects(self) -> None:
        if not (self.plaintext and self.account and self.folder):
            return
        proto = notestore_pb2.NoteStoreProto()
        proto.ParseFromString(self.decompressed_data)
        replaced = AppleNotesEmbeddedObject.generate_embedded_objects(self, proto)
        self.plaintext = replaced["to_string"]
        for obj in replaced["objects"]:
            self.embedded_objects.append(obj)

    def add_cryptographic_settings(
        self,
        crypto_iv: bytes,
        crypto_tag: bytes,
        crypto_salt: bytes,
        crypto_iterations: int,
        crypto_verifier: bytes | None,
        crypto_wrapped_key: bytes | None,
    ) -> None:
        self.encrypted_data = self.compressed_data
        self.compressed_data = None
        self.is_password_protected = True
        self.crypto_iv = crypto_iv
        self.crypto_tag = crypto_tag
        self.crypto_salt = crypto_salt
        self.crypto_iterations = crypto_iterations
        self.crypto_key = crypto_verifier or crypto_wrapped_key

    def has_cryptographic_variables(self) -> bool:
        return bool(
            self.is_password_protected
            and self.encrypted_data
            and self.crypto_iv
            and self.crypto_tag
            and self.crypto_salt
            and self.crypto_iterations
            and self.crypto_key
        )

    def decrypt(self) -> bool:
        if not self.has_cryptographic_variables():
            return False
        result = self.backup.decrypter.decrypt(
            self.crypto_salt,
            self.crypto_iterations,
            self.crypto_key,
            self.crypto_iv,
            self.crypto_tag,
            self.encrypted_data,
            f"Apple Note: {self.note_id}",
        )
        if result:
            self.crypto_password = result["password"]
            self.compressed_data = result["plaintext"]
            self.decompress_data()
            if self.decompressed_data:
                self.extract_plaintext()
                if self.plaintext and self.database:
                    self.replace_embedded_objects()
            return True
        return False

    def decompress_data(self) -> None:
        self.decompressed_data = None
        if not is_gzip(self.compressed_data):
            return
        self.decompressed_data = gunzip_bytes(self.compressed_data)

    def has_tags(self) -> bool:
        return any(
            isinstance(obj, AppleNotesEmbeddedInlineHashtag) for obj in self.embedded_objects
        )

    def get_all_tags(self) -> list[Any]:
        return [
            obj for obj in self.embedded_objects if isinstance(obj, AppleNotesEmbeddedInlineHashtag)
        ]

    def all_embedded_objects(self) -> list[Any]:
        return self.embedded_objects + self.embedded_objects_recursive

    def unique_id(self, use_uuid: bool) -> str | int:
        return self.uuid if use_uuid and self.uuid else self.note_id

    def title_as_filename(self, ext: str = "", use_uuid: bool = False) -> str:
        file_title = self.title or "Untitled"
        for ch in "\\/*\"<>?|:'":
            file_title = file_title.replace(ch, "_")
        return f"{self.unique_id(use_uuid)} - {file_title}{ext}"

    def generate_html(self, individual_files: bool = False, use_uuid: bool = False) -> Node:
        cache_key = (individual_files, use_uuid)
        if cache_key in self.html_cache:
            return self.html_cache[cache_key]
        folder_href = f"#folder_{self.folder.unique_id(use_uuid)}"
        if individual_files:
            folder_href = "index.html"
        root = Node(tag="div")
        h1 = Node(tag="h1")
        h1.add_child(
            Node(
                tag="a",
                attrs={"id": f"note_{self.unique_id(use_uuid)}"},
                children=[f"Note {self.unique_id(use_uuid)}{' (📌)' if self.is_pinned else ''}"],
            )
        )
        root.add_child(h1)
        div = Node(tag="div")
        div.add_child(Node(tag="b", children=["Account:"]))
        div.add_child(" ")
        if individual_files:
            div.add_child(
                Node(
                    tag="a",
                    attrs={"href": f"{self.folder.to_account_root(individual_files)}index.html"},
                    children=[self.account.name],
                )
            )
        else:
            div.add_child(self.account.name)
        root.add_child(div)
        div = Node(tag="div")
        div.add_child(Node(tag="b", children=["Folder:"]))
        div.add_child(" ")
        div.add_child(
            self.folder.full_name_with_links(individual_files, use_uuid, include_id=False)
        )
        root.add_child(div)
        div = Node(tag="div")
        div.add_child(Node(tag="b", children=["Title:"]))
        div.add_child(" ")
        div.add_child(self.title)
        root.add_child(div)
        div = Node(tag="div")
        div.add_child(Node(tag="b", children=["Created:"]))
        div.add_child(" ")
        div.add_child(self.creation_time)
        root.add_child(div)
        div = Node(tag="div")
        div.add_child(Node(tag="b", children=["Modified:"]))
        div.add_child(" ")
        div.add_child(self.modify_time)
        root.add_child(div)
        creator = (
            self.notestore.cloud_kit_record_known(self.cloudkit_creator_record_id)
            if self.notestore
            else None
        )
        if creator:
            div = Node(tag="div")
            div.add_child(Node(tag="b", children=["CloudKit Creator:"]))
            div.add_child(" ")
            div.add_child(creator.email or "")
            root.add_child(div)
        modifier = (
            self.notestore.cloud_kit_record_known(self.cloudkit_modifier_record_id)
            if self.notestore
            else None
        )
        if modifier:
            div = Node(tag="div")
            div.add_child(Node(tag="b", children=["CloudKit Last Modified User:"]))
            div.add_child(" ")
            div.add_child(modifier.email or "")
            root.add_child(div)
        if self.cloudkit_last_modified_device:
            div = Node(tag="div")
            div.add_child(Node(tag="b", children=["CloudKit Last Modified Device:"]))
            div.add_child(" ")
            div.add_child(self.cloudkit_last_modified_device)
            root.add_child(div)
        if self.has_tags():
            div = Node(tag="div")
            div.add_child(Node(tag="b", children=["Tags:"]))
            div.add_child(" ")
            div.add_child(", ".join(tag.to_s() for tag in self.get_all_tags()))
            root.add_child(div)
        if self.widget_snippet:
            div = Node(tag="div")
            div.add_child(Node(tag="b", children=["Widget Snippet:"]))
            div.add_child(" ")
            div.add_child(self.widget_snippet)
            root.add_child(div)
        content_div = Node(tag="div", attrs={"class": "note-content"})
        if self.plaintext:
            if self.version.legacy():
                content_div.add_child(self.plaintext)
            else:
                content_div.add_child(self.generate_html_text(individual_files))
        elif self.encrypted_data:
            content_div.add_child("{Contents not decrypted}")
        root.add_child(content_div)
        self.html_cache[cache_key] = root
        return root

    @staticmethod
    def htmlify_document(
        document_proto: Any, embedded_objects: list[Any], individual_files: bool = False
    ) -> Node:
        return htmlify_document(document_proto, embedded_objects, individual_files)

    def generate_html_text(self, individual_files: bool = False) -> Node:
        if not self.decompressed_data:
            return Node()
        proto = notestore_pb2.NoteStoreProto()
        try:
            proto.ParseFromString(self.decompressed_data)
        except Exception:
            return Node()
        return AppleNote.htmlify_document(proto, self.embedded_objects, individual_files)

    def prepare_json(self) -> dict[str, Any]:
        note_proto = None
        if self.note_proto is not None:
            try:
                note_proto = MessageToDict(self.note_proto, preserving_proto_field_name=True)
            except Exception:
                note_proto = None
        data: dict[str, Any] = {
            "account_key": self.account.primary_key,
            "account": self.account.name,
            "folder_key": self.folder.primary_key,
            "folder": self.folder.name,
            "note_id": self.note_id,
            "uuid": self.uuid,
            "primary_key": self.primary_key,
            "creation_time": self.creation_time,
            "modify_time": self.modify_time,
            "cloudkit_creator_id": self.cloudkit_creator_record_id,
            "cloudkit_modifier_id": self.cloudkit_modifier_record_id,
            "cloudkit_last_modified_device": self.cloudkit_last_modified_device,
            "is_pinned": self.is_pinned,
            "is_password_protected": self.is_password_protected,
            "title": self.title,
            "plaintext": self.plaintext,
            "widget_snippet": self.widget_snippet,
            "html": render_html(self.generate_html()),
            "note_proto": note_proto,
        }
        data["embedded_objects"] = [obj.prepare_json() for obj in self.embedded_objects]
        data["hashtags"] = [
            obj.to_s()
            for obj in self.embedded_objects
            if isinstance(obj, AppleNotesEmbeddedInlineHashtag)
        ]
        data["mentions"] = [
            obj.to_s()
            for obj in self.embedded_objects
            if isinstance(obj, AppleNotesEmbeddedInlineMention)
        ]
        return data
