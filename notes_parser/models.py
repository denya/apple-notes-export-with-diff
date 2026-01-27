"""Account and folder models for Apple Notes."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from .cloudkit import AppleCloudKitRecord
from .html import Node, render_html


class AppleNotesAccount(AppleCloudKitRecord):
    def __init__(self, primary_key: int, name: str, identifier: str) -> None:
        super().__init__()
        self.primary_key = primary_key
        self.name = name
        self.identifier = identifier
        self.user_record_name = ""
        self.sort_order_name = name
        self.retain_order = False
        self.notes: list[Any] = []
        self.folders: list[Any] = []
        self.crypto_salt = None
        self.crypto_iterations = None
        self.crypto_key = None
        self.account_folder = f"Accounts/{self.identifier}/"
        self.html_cache: dict[tuple[bool, bool], Node] = {}

    def add_crypto_variables(
        self, crypto_salt: bytes, crypto_iterations: int, crypto_key: bytes
    ) -> None:
        self.crypto_salt = crypto_salt
        self.crypto_iterations = crypto_iterations
        self.crypto_key = crypto_key

    def clean_name(self) -> str:
        return self.name.replace("/", "_").replace(":", "_").replace("\\", "_")

    def add_note(self, note: Any) -> None:
        self.notes.append(note)

    def add_folder(self, folder: Any) -> None:
        self.folders = [f for f in self.folders if f.primary_key != folder.primary_key]
        self.folders.append(folder)

    @classmethod
    def to_csv_headers(cls) -> list[str]:
        return [
            "Account Primary Key",
            "Account Name",
            "Account Cloudkit Identifier",
            "Account Identifier",
            "Last Modified Device",
            "Number of Notes",
            "Crypto Salt (hex)",
            "Crypto Iteration Count (hex)",
            "Crypto Key (hex)",
        ]

    def to_csv(self) -> list[str | int | None]:
        return [
            self.primary_key,
            self.name,
            self.user_record_name,
            self.identifier,
            self.cloudkit_last_modified_device,
            len(self.notes),
            self.crypto_salt.hex() if self.crypto_salt else None,
            self.crypto_iterations,
            self.crypto_key.hex() if self.crypto_key else None,
        ]

    def sorted_folders(self) -> list[Any]:
        if not self.retain_order:
            return self.folders
        return sorted(self.folders, key=lambda f: f.sort_order)

    def generate_html(self, individual_files: bool = False, use_uuid: bool = False) -> Node:
        cache_key = (individual_files, use_uuid)
        if cache_key in self.html_cache:
            return self.html_cache[cache_key]
        root = Node(tag="div")
        h1 = Node(tag="h1")
        h1.add_child(
            Node(tag="a", attrs={"id": f"account_{self.primary_key}"}, children=[self.name])
        )
        root.add_child(h1)
        if self.user_record_name:
            div = Node(tag="div")
            div.add_child(Node(tag="b", children=["Cloudkit Identifier:"]))
            div.add_child(" ")
            div.add_child(self.user_record_name)
            root.add_child(div)
        div = Node(tag="div")
        div.add_child(Node(tag="b", children=["Account Identifier:"]))
        div.add_child(" ")
        div.add_child(self.identifier)
        root.add_child(div)
        if self.cloudkit_last_modified_device:
            div = Node(tag="div")
            div.add_child(Node(tag="b", children=["Last Modified Device:"]))
            div.add_child(" ")
            div.add_child(self.cloudkit_last_modified_device)
            root.add_child(div)
        div = Node(tag="div")
        div.add_child(Node(tag="b", children=["Number of Notes:"]))
        div.add_child(" ")
        div.add_child(str(len(self.notes)))
        root.add_child(div)
        div = Node(tag="div")
        div.add_child(Node(tag="b", children=["Folders:"]))
        ul = Node(tag="ul")
        for folder in self.sorted_folders():
            if not folder.is_child():
                ul.add_child(folder.generate_folder_hierarchy_html(individual_files, use_uuid))
        div.add_child(ul)
        root.add_child(div)
        self.html_cache[cache_key] = root
        return root

    def prepare_json(self) -> dict:
        return {
            "primary_key": self.primary_key,
            "name": self.name,
            "identifier": self.identifier,
            "cloudkit_identifier": self.user_record_name,
            "cloudkit_last_modified_device": self.cloudkit_last_modified_device,
            "html": render_html(self.generate_html()),
        }


class AppleNotesFolder(AppleCloudKitRecord):
    def __init__(self, primary_key: int, name: str, account: AppleNotesAccount) -> None:
        super().__init__()
        self.primary_key = primary_key
        self.name = name
        self.account = account
        self.account.add_folder(self)
        self.notes: list[Any] = []
        self.retain_order = False
        self.sort_order = float("-inf")
        self.parent: AppleNotesFolder | None = None
        self.parent_id: int | None = None
        self.parent_uuid: str | None = None
        self.uuid = ""
        self.child_folders: list[AppleNotesFolder] = []
        self.html_cache: dict[tuple[bool, bool], Node] = {}

    def add_note(self, note: Any) -> None:
        self.notes.append(note)

    def has_notes(self) -> bool:
        return bool(self.notes)

    def add_child(self, folder: AppleNotesFolder) -> None:
        folder.parent_id = self.primary_key
        folder.parent = self
        self.child_folders.append(folder)

    def is_child(self) -> bool:
        return self.parent is not None

    def is_parent(self) -> bool:
        return bool(self.child_folders)

    def is_orphan(self) -> bool:
        return self.parent is None and (self.parent_id is not None or self.parent_uuid is not None)

    def sort_children(self) -> None:
        self.child_folders.sort(key=lambda f: f.name)

    @classmethod
    def to_csv_headers(cls) -> list[str]:
        return [
            "Folder Primary Key",
            "Folder Name",
            "Number of Notes",
            "Owning Account ID",
            "Owning Account Name",
            "Cloudkit Participants",
            "Parent Folder Primary Key",
            "Parent Folder Name",
            "Smart Folder Query",
            "UUID",
        ]

    @classmethod
    def csv_smart_folder_query_column(cls) -> int:
        return 8

    def to_csv(self) -> list[Any]:
        participant_emails = ",".join([p.email or "" for p in self.share_participants])
        parent_id = ""
        parent_name = ""
        if self.is_child():
            parent_id = self.parent.primary_key
            parent_name = self.parent.name
        return [
            self.primary_key,
            self.name,
            len(self.notes),
            self.account.primary_key,
            self.account.name,
            participant_emails,
            parent_id,
            parent_name,
            "",
            self.uuid,
        ]

    def full_name(self) -> str:
        if not self.is_child():
            return self.name
        return f"{self.parent.full_name()} -> {self.name}"

    def full_name_with_links(
        self, individual_files: bool = False, use_uuid: bool = False, include_id: bool = False
    ) -> Node:
        current = self
        parents: list[AppleNotesFolder] = []
        while current.is_child():
            current = current.parent
            parents.append(current)
        span = Node(tag="span")
        for parent in reversed(parents):
            tmp_folder = parent.anchor_link(use_uuid=use_uuid)
            if individual_files:
                tmp_folder = str(parent.to_uri().joinpath("index.html"))
            attrs = {"href": tmp_folder}
            if include_id:
                attrs["id"] = f"folder_{parent.unique_id(use_uuid)}"
            span.add_child(Node(tag="a", attrs=attrs, children=[parent.name]))
            span.add_child(" -> ")
        tmp_folder = self.anchor_link(use_uuid=use_uuid)
        attrs = {"href": tmp_folder}
        if include_id:
            attrs["id"] = f"folder_{self.unique_id(use_uuid)}"
        span.add_child(Node(tag="a", attrs=attrs, children=[self.name]))
        return span

    def sorted_notes(self) -> list[Any]:
        if not self.retain_order:
            return self.notes
        return sorted(
            self.notes, key=lambda n: (1 if n.is_pinned else 0, n.modify_time), reverse=True
        )

    def clean_name(self) -> str:
        return self.name.replace("/", "_").replace(":", "_").replace("\\", "_")

    def to_relative_root(self, individual_files: bool = False) -> str:
        if not individual_files:
            return "../"
        if self.parent:
            return self.parent.to_relative_root(individual_files) + "../"
        return "../../../"

    def to_account_root(self, individual_files: bool = False) -> str:
        if not individual_files:
            return "../"
        if self.parent:
            return self.parent.to_account_root(individual_files) + "../"
        return "../"

    def to_path(self) -> Path:
        if self.parent:
            return self.parent.to_path() / Path(self.clean_name())
        return Path(f"{self.account.clean_name()}-{self.clean_name()}")

    def to_uri(self) -> Path:
        if self.parent:
            return self.parent.to_uri() / Path(quote(self.clean_name()))
        return Path(quote(f"{self.account.clean_name()}-{self.clean_name()}"))

    def unique_id(self, use_uuid: bool) -> str | int:
        return self.uuid if use_uuid and self.uuid else self.primary_key

    def anchor_link(self, use_uuid: bool = False) -> str:
        return f"#folder_{self.unique_id(use_uuid)}"

    def generate_folder_hierarchy_html(
        self, individual_files: bool = False, use_uuid: bool = False, relative_root: str = ""
    ) -> Node:
        folder_href = self.anchor_link(use_uuid=use_uuid)
        if individual_files:
            folder_href = str(self.to_uri().joinpath("index.html"))
        li = Node(tag="li", attrs={"class": "folder"})
        li.add_child(Node(tag="a", attrs={"href": folder_href}, children=[self.name]))
        if self.is_parent() or self.has_notes():
            ul = Node(tag="ul", attrs={"class": "folder_list"})
            for child in self.child_folders:
                ul.add_child(
                    child.generate_folder_hierarchy_html(individual_files, use_uuid, relative_root)
                )
            li.add_child(ul)
        return li

    def generate_html(self, individual_files: bool = False, use_uuid: bool = False) -> Node:
        cache_key = (individual_files, use_uuid)
        if cache_key in self.html_cache:
            return self.html_cache[cache_key]
        root = Node(tag="div")
        h1 = Node(tag="h1")
        if individual_files:
            link = Node(
                tag="a", attrs={"href": f"{self.to_account_root(individual_files)}index.html"}
            )
            link.add_child(self.account.name)
            h1.add_child(link)
            h1.add_child(" -> ")
            h1.add_child(self.full_name_with_links(individual_files, use_uuid, include_id=True))
        else:
            h1.add_child(
                Node(
                    tag="a",
                    attrs={"id": f"folder_{self.unique_id(use_uuid)}"},
                    children=[f"{self.account.name} - {self.full_name()}"],
                )
            )
        root.add_child(h1)
        if individual_files and self.is_parent():
            ul = Node(tag="ul", attrs={"class": "folder_list"})
            for child in self.child_folders:
                ul.add_child(
                    child.generate_folder_hierarchy_html(
                        individual_files, use_uuid, str(self.to_path())
                    )
                )
            root.add_child(ul)
        ul = Node(tag="ul")
        for note in self.sorted_notes():
            href = f"#note_{note.unique_id(use_uuid)}"
            if individual_files:
                href = quote(note.title_as_filename(".html", use_uuid=use_uuid))
            li = Node(tag="li")
            li.add_child(
                Node(tag="a", attrs={"href": href}, children=[f"Note {note.unique_id(use_uuid)}"])
            )
            li.add_child(f": {note.title}{' (📌)' if note.is_pinned else ''}")
            ul.add_child(li)
        root.add_child(ul)
        if not individual_files:
            for child in self.child_folders:
                root.add_child(child.generate_html(individual_files, use_uuid))
        self.html_cache[cache_key] = root
        return root

    def prepare_json(self) -> dict:
        return {
            "primary_key": self.primary_key,
            "uuid": self.uuid,
            "name": self.name,
            "account_id": self.account.primary_key,
            "account": self.account.name,
            "parent_folder_id": self.parent_id,
            "child_folders": {
                child.primary_key: child.prepare_json() for child in self.child_folders
            },
            "html": render_html(self.generate_html()),
        }


class AppleNotesSmartFolder(AppleNotesFolder):
    def __init__(self, primary_key: int, name: str, account: AppleNotesAccount, query: str) -> None:
        super().__init__(primary_key, name, account)
        self.query = query

    def to_csv(self) -> list[Any]:
        row = super().to_csv()
        row[self.csv_smart_folder_query_column()] = self.query
        return row

    def generate_html(self, individual_files: bool = False, use_uuid: bool = False) -> Node:
        root = Node(tag="div")
        h1 = Node(tag="h1")
        h1.add_child(
            Node(
                tag="a",
                attrs={"id": f"folder_{self.unique_id(use_uuid)}"},
                children=[f"{self.account.name} - {self.full_name()} "],
            )
        )
        root.add_child(h1)
        div = Node(tag="div")
        div.add_child("A smart folder looking for notes matching: ")
        code = Node(tag="code")
        code.add_child(self.query)
        div.add_child(code)
        root.add_child(div)
        return root

    def prepare_json(self) -> dict:
        data = super().prepare_json()
        data["query"] = self.query
        return data
