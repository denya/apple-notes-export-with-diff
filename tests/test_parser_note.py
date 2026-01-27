import gzip

from notes_parser.note import AppleNote
from notes_parser.proto import notestore_pb2
from notes_parser.versions import AppleNoteStoreVersion


class DummyAccount:
    def __init__(self) -> None:
        self.primary_key = 1
        self.name = "Test"
        self.account_folder = "Accounts/Test/"

    def add_note(self, note) -> None:
        pass


class DummyFolder:
    def __init__(self) -> None:
        self.primary_key = 1
        self.name = "Folder"

    def add_note(self, note) -> None:
        pass

    def unique_id(self, use_uuid: bool) -> int:
        return 1

    def to_relative_root(self, individual_files: bool = False) -> str:
        return "../"

    def full_name_with_links(self, *args, **kwargs):
        return "Folder"


def build_proto(text: str) -> bytes:
    proto = notestore_pb2.NoteStoreProto()
    proto.document.version = 1
    proto.document.note.note_text = text
    run = proto.document.note.attribute_run.add()
    run.length = len(text)
    return proto.SerializeToString()


def test_note_plaintext_extraction() -> None:
    data = build_proto("Hello")
    gzipped = gzip.compress(data)
    note = AppleNote(1, 1, "Title", gzipped, 0, 0, DummyAccount(), DummyFolder())
    note.version = AppleNoteStoreVersion(AppleNoteStoreVersion.IOS_VERSION_17)
    note.process_note()
    assert note.plaintext == "Hello"
