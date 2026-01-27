from notes_parser.html import htmlify_document
from notes_parser.proto import notestore_pb2


def test_htmlify_bold_text() -> None:
    proto = notestore_pb2.NoteStoreProto()
    proto.document.version = 1
    proto.document.note.note_text = "Bold"
    run = proto.document.note.attribute_run.add()
    run.length = 4
    run.font_weight = 1
    node = htmlify_document(proto, [], False)
    html = node.to_html()
    assert "Bold" in html
    assert "<b>" in html
