# Apple Notes Python Parser Spec (Port of apple_cloud_notes_parser)

This document reconstructs the Ruby parser behavior and provides a concrete Python implementation blueprint so we can drop the Ruby dependency and keep existing diff/markdown features.

## 0) Scope and parity goals

Target parity with Ruby output:
- Parse iOS 9-26 NoteStore.sqlite (modern) and legacy notes.sqlite.
- Support backup types: iTunes hashed, physical, single file, mac notes folder.
- Decrypt password-protected notes (note-level encryption), and encrypted iTunes backups.
- Rebuild plaintext, embedded objects, tables, attachments, and HTML.
- Emit JSON/CSV/HTML identical in shape to the Ruby tool.
- Add our existing features: diff output and markdown export.

Phasing is recommended:
1) Core plaintext JSON export for mac backups (what we use now).
2) Embedded objects + HTML + CSV.
3) Encrypted backups, CloudKit share participants, and full attachment extraction.

## 1) Inputs and outputs

### Inputs
- A Notes database (NoteStore.sqlite or legacy notes.sqlite) or a backup root.
- Optional password list for locked notes.

Supported backup types (mirror Ruby):
- Mac backup: /Users/<user>/Library/Group Containers/group.com.apple.notes
- iTunes hashed backup: root with Manifest.db and hashed files
- Physical backup: root above /private
- Single file: NoteStore.sqlite path

### Outputs
- JSON: full structured export (accounts, folders, notes, embedded objects)
- HTML: full or per-note (individual-files mode)
- CSV: accounts, folders, notes, embedded objects, CloudKit participants
- Optional: markdown export and diff results (existing Python project)

## 2) Database version detection

Ruby logic (AppleNoteStore.guess_ios_version) uses table/column presence:
- if ZICNOTEDATA has no columns => legacy
- if ZICCLOUDSYNCINGOBJECT has ZATTRIBUTEDSNIPPET => iOS 26
- if ZICCLOUDSYNCINGOBJECT has ZUNAPPLIEDENCRYPTEDRECORDDATA => iOS 18
- if ZICCLOUDSYNCINGOBJECT has ZGENERATION => iOS 17
- if ZICCLOUDSYNCINGOBJECT has ZACCOUNT6..8 => iOS 16
- if ZICCLOUDSYNCINGOBJECT has ZACCOUNT5 => iOS 15
- if ZICCLOUDSYNCINGOBJECT has ZLASTOPENEDDATE => iOS 14
- if ZICCLOUDSYNCINGOBJECT has ZACCOUNT4 => iOS 13
- if ZICCLOUDSYNCINGOBJECT has ZSERVERRECORDDATA => iOS 12
- if table Z_11NOTES exists => iOS 11
- else unknown

Python implementation (exact SQL):
```python

def get_table_columns(db, table: str) -> list[str]:
    sql = "SELECT sql FROM sqlite_master WHERE type='table' AND name=?"
    row = db.execute(sql, (table,)).fetchone()
    if not row or not row[0]:
        return []
    # parse column definitions from CREATE TABLE
    # use a minimal parser: split on commas at top level
    cols = []
    inner = row[0].split("(", 1)[1].rsplit(")", 1)[0]
    for part in inner.split(","):
        pieces = part.strip().split()
        if len(pieces) >= 2:
            cols.append(f"{pieces[0]}: {pieces[1]}")
    return sorted(cols)


def guess_ios_version(db_path: Path) -> int:
    db = sqlite3.connect(db_path)
    try:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        zic_cols = set(get_table_columns(db, "ZICCLOUDSYNCINGOBJECT"))
        zic_data_cols = set(get_table_columns(db, "ZICNOTEDATA"))
        if not zic_data_cols:
            return IOS_LEGACY_VERSION
        if "ZATTRIBUTEDSNIPPET: BLOB" in zic_cols:
            return IOS_VERSION_26
        if "ZUNAPPLIEDENCRYPTEDRECORDDATA: BLOB" in zic_cols:
            return IOS_VERSION_18
        if "ZGENERATION: VARCHAR" in zic_cols:
            return IOS_VERSION_17
        if "ZACCOUNT6: INTEGER" in zic_cols:
            return IOS_VERSION_16
        if "ZACCOUNT5: INTEGER" in zic_cols:
            return IOS_VERSION_15
        if "ZLASTOPENEDDATE: TIMESTAMP" in zic_cols:
            return IOS_VERSION_14
        if "ZACCOUNT4: INTEGER" in zic_cols:
            return IOS_VERSION_13
        if "ZSERVERRECORDDATA: BLOB" in zic_cols:
            return IOS_VERSION_12
        if "Z_11NOTES" in tables:
            return IOS_VERSION_11
        return IOS_VERSION_UNKNOWN
    finally:
        db.close()
```

## 3) Core entities and JSON schema

Use the Ruby JSON schema as the source of truth (see apple_cloud_notes_parser/JSON.md). Key fields:
- NoteStore: version, file_path, backup_type, html, accounts, cloudkit_participants, folders, notes
- Account: primary_key, name, identifier, cloudkit_identifier, cloudkit_last_modified_device, html
- Folder: primary_key, uuid, name, account_id, account, parent_folder_id, child_folders, html, query
- Note: account_key, account, folder_key, folder, note_id, uuid, primary_key,
        creation_time, modify_time, cloudkit_creator_id, cloudkit_modifier_id,
        cloudkit_last_modified_device, is_pinned, is_password_protected,
        title, plaintext, widget_snippet, html, note_proto, embedded_objects, hashtags, mentions
- Embedded object: primary_key, parent_primary_key, note_id, uuid, type, filename,
                   filepath, backup_location, user_title, is_password_protected,
                   html, thumbnails, child_objects, table, url

## 4) Note parsing pipeline

### 4.1 Query for notes (modern)
The Ruby query varies by version. The Python port should keep the same mapping:

Fields to compute:
- folder_field, account_field, creation_date_field, note_id_field

Version rules:
- folder_field is ZFOLDER (modern), Z_11NOTES.Z_11FOLDERS in iOS 11
- account_field: ZACCOUNT7 (iOS16+), ZACCOUNT4 (iOS15), ZACCOUNT3 (<15), ZACCOUNT2 (iOS12/11)
- creation_date_field: ZCREATIONDATE3 for iOS15+, ZCREATIONDATE1 otherwise

Modern query (iOS12+):
```sql
SELECT ZICNOTEDATA.Z_PK, ZICNOTEDATA.ZNOTE,
       ZICNOTEDATA.ZCRYPTOINITIALIZATIONVECTOR, ZICNOTEDATA.ZCRYPTOTAG,
       ZICNOTEDATA.ZDATA,
       ZICCLOUDSYNCINGOBJECT.ZCRYPTOVERIFIER, ZICCLOUDSYNCINGOBJECT.ZCRYPTOSALT,
       ZICCLOUDSYNCINGOBJECT.ZCRYPTOITERATIONCOUNT, ZICCLOUDSYNCINGOBJECT.ZCRYPTOWRAPPEDKEY,
       ZICCLOUDSYNCINGOBJECT.ZISPASSWORDPROTECTED,
       ZICCLOUDSYNCINGOBJECT.ZMODIFICATIONDATE1, ZICCLOUDSYNCINGOBJECT.ZCREATIONDATE3,
       ZICCLOUDSYNCINGOBJECT.ZTITLE1, ZICCLOUDSYNCINGOBJECT.<account_field>,
       ZICCLOUDSYNCINGOBJECT.ZACCOUNT2, ZICCLOUDSYNCINGOBJECT.<folder_field>,
       ZICCLOUDSYNCINGOBJECT.<server_record_column>,
       ZICCLOUDSYNCINGOBJECT.<unapplied_encrypted_record_column>,
       ZICCLOUDSYNCINGOBJECT.<server_share_column>,
       ZICCLOUDSYNCINGOBJECT.ZISPINNED, ZICCLOUDSYNCINGOBJECT.ZIDENTIFIER,
       [ZWIDGETSNIPPET if iOS17+]
FROM ZICNOTEDATA, ZICCLOUDSYNCINGOBJECT
WHERE ZICNOTEDATA.ZNOTE=? AND ZICCLOUDSYNCINGOBJECT.Z_PK=ZICNOTEDATA.ZNOTE
```

iOS11 query uses Z_11NOTES join to map folder id and account id.

Legacy query (notes.sqlite):
```sql
SELECT ZNOTE.Z_PK, ZNOTE.ZCREATIONDATE as ZCREATIONDATE1,
       ZNOTE.ZMODIFICATIONDATE as ZMODIFICATIONDATE1, ZNOTE.ZTITLE as ZTITLE1,
       ZNOTEBODY.ZCONTENT as ZDATA, ZSTORE.Z_PK as ZFOLDER, ZSTORE.ZACCOUNT,
       0 as ZISPINNED
FROM ZNOTE, ZNOTEBODY, ZSTORE
WHERE ZNOTE.Z_PK=? AND ZNOTEBODY.Z_PK=ZNOTE.ZBODY AND ZSTORE.Z_PK=ZNOTE.ZSTORE
```

### 4.2 Parse note contents
- If legacy: plaintext is ZDATA.
- If modern: ZDATA is gzip; decompress; parse NoteStoreProto; use note.note_text as plaintext.
- Replace embedded object placeholders (U+FFFC) with object string/HTML.

Core algorithms to port:

#### Gzip decompress
```python

def gunzip_bytes(data: bytes) -> bytes | None:
    if not data or data[:2] != b"\x1f\x8b":
        return None
    try:
        return zlib.decompress(data, zlib.MAX_WBITS | 16)
    except zlib.error:
        return None
```

#### Core time conversion
```python
APPLE_EPOCH = 978307200  # 2001-01-01

def core_time_to_datetime(core_time: int | None) -> datetime:
    if not core_time:
        return datetime.fromtimestamp(0)
    return datetime.fromtimestamp(core_time + APPLE_EPOCH)
```

#### Protobuf decode
Compile proto/notestore.proto to Python and decode with google.protobuf:
```python
from notes_proto import notestore_pb2

proto = notestore_pb2.NoteStoreProto()
proto.ParseFromString(decompressed_bytes)
plaintext = proto.document.note.note_text
attribute_runs = list(proto.document.note.attribute_run)
```

#### Attribute run HTML rendering (port ProtoPatches)
- Merge contiguous runs that share the same style (same paragraph_style, font, color, etc).
- Convert each run to HTML with headings, lists, blockquotes, inline styles, links.
- Uses style_type constants from AppleNote:
  - title(0), heading(1), subheading(2), monospaced(4)
  - lists: dotted(100), dashed(101), numbered(102), checkbox(103)
  - block_quote: paragraph_style.block_quote == 1

Key functions to port (one-to-one behavior):
- same_style, same_style_type, is_checkbox/list, total_indent
- open_alignment_tag, open_block_tag, open_indent_tag
- add_text_style_html (font weight, underline, strike, sup/sub, colors, links)
- add_html_text (newline handling)

## 5) Embedded objects

Embedded objects are created from attribute runs with attachment_info.

The Ruby code:
- Query ZICCLOUDSYNCINGOBJECT where ZIDENTIFIER == attachment_identifier.
- Inspect ZTYPEUTI / ZTYPEUTI1 to decide object class.
- For inline text attachments (hashtags, mentions, links, calc), use ZALTTEXT + ZTOKENCONTENTIDENTIFIER.
- For media/doc types, compute file paths and copy to output.
- Replace U+FFFC placeholders in plaintext with a string representation of the embedded object.

### 5.1 UTI to class mapping
Match Ruby's AppleUniformTypeIdentifier and AppleNotesEmbeddedObject.generate_embedded_objects:
- inline attachments: com.apple.notes.inlinetextattachment.*
  - hashtag, mention, link, calculateresult, calculategraphexpression
- images: public.jpeg, public.png, public.heic, etc -> AppleNotesEmbeddedPublicJpeg
- audio: public.mp3, com.apple.m4a-audio -> AppleNotesEmbeddedPublicAudio
- audiovisual: public.mpeg-4, quicktime -> AppleNotesEmbeddedPublicVideo
- vcard: public.vcard -> AppleNotesEmbeddedPublicVCard
- ical: com.apple.ical.ics -> AppleNotesEmbeddedCalendar
- documents: office, rtfd, markdown -> AppleNotesEmbeddedDocument
- pdf: com.adobe.pdf -> AppleNotesEmbeddedPDF
- url: public.url -> AppleNotesEmbeddedPublicURL
- gallery: com.apple.notes.gallery -> AppleNotesEmbeddedGallery
- scan: com.apple.paper.doc.scan or com.apple.paper.doc.pdf -> AppleNotesEmbeddedPaperDocScan
- table: com.apple.notes.table -> AppleNotesEmbeddedTable
- drawing: com.apple.drawing(.2) or com.apple.paper -> AppleNotesEmbeddedDrawing
- fallback: public.* or dyn.* -> AppleNotesEmbeddedPublicObject

### 5.2 Media file path rules
These rules come from AppleNotesEmbeddedObject and subclasses. They depend on account folder and iOS version.

General patterns (account folder prefix):
- Account folder: "Accounts/<account_identifier>/" if present.
- Media files: "Accounts/<id>/Media/<media_uuid>/<generation?>/<filename or uuid>"
- Previews (thumbnails): "Accounts/<id>/Previews/<...>"

Key helper logic:
- get_media_uuid: for many types, lookup ZMEDIA -> ZIDENTIFIER
- get_media_filename: often ZFILENAME from the ZMEDIA row
- iOS 17+ introduces ZGENERATION and related columns to form subpaths

Examples from Ruby:
- Thumbnail (iOS17): Accounts/<id>/Previews/<uuid>/<zgeneration>/Preview.png
- Thumbnail (iOS16): Accounts/<id>/Previews/<uuid>.png
- Media (password protected): Accounts/<id>/Media/<uuid>/<zgeneration>/<uuid>

### 5.3 Tables (com.apple.notes.table)
Tables are stored in ZMERGEABLEDATA blob. Ruby:
- fetch gzipped mergeable data (ZMERGEABLEDATA1 or ZMERGEABLEDATA)
- decompress and parse MergableDataProto
- build key_items/type_items/uuid_items arrays
- traverse MergeableDataObjectEntry list to find ICTable and parse rows/columns
- parse cellColumns dictionary and populate table cells
- If RTL, reverse columns

Python must port AppleNotesEmbeddedTable.rebuild_table exactly (see Ruby file).

## 6) CloudKit and NSKeyedArchive decoding

Ruby uses keyed_archive gem to parse NSKeyedArchive blobs from:
- ZSERVERRECORDDATA
- ZSERVERSHAREDATA
- ZUNAPPLIEDENCRYPTEDRECORDDATA
- ZENCRYPTEDVALUESJSON (when password protected)

Python approach:
- Use plistlib.loads(blob) to get the NSKeyedArchive raw structure.
- Implement a small resolver to turn $objects indices into Python dicts.
- Only resolve the parts we need:
  - for share participants: Participants -> NS.objects -> UserIdentity
  - for server record data: ModifiedByDevice, CreatorUserRecordID.RecordName, etc
  - for encrypted record: ValueStore.RecordValues.(NS.keys, NS.objects)

Minimal resolver sketch:
```python

def nska_unpack(blob: bytes) -> dict:
    root = plistlib.loads(blob)
    objects = root["$objects"]
    top = root["$top"]

    def resolve(obj):
        if isinstance(obj, dict) and "UID" in obj:
            return resolve(objects[obj["UID"]])
        if isinstance(obj, dict):
            return {k: resolve(v) for k, v in obj.items() if k != "$class"}
        if isinstance(obj, list):
            return [resolve(v) for v in obj]
        return obj

    return resolve(top)
```

Use the unpacked dict the same way Ruby does.

## 7) Encryption

### 7.1 Note encryption
Ruby uses:
- PBKDF2-HMAC-SHA256 to derive key-encrypting key (16 bytes)
- AES key unwrap to unwrap wrapped key
- AES-128-GCM to decrypt the note data

Python equivalent using cryptography:
```python
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.keywrap import aes_key_unwrap
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def derive_kek(password: str, salt: bytes, iterations: int, length: int = 16) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=length, salt=salt, iterations=iterations)
    return kdf.derive(password.encode("utf-8"))


def decrypt_note(password: str, salt: bytes, iterations: int, wrapped_key: bytes,
                 iv: bytes, tag: bytes, ciphertext: bytes) -> bytes | None:
    kek = derive_kek(password, salt, iterations)
    key = aes_key_unwrap(kek, wrapped_key)
    aesgcm = AESGCM(key)
    return aesgcm.decrypt(iv, ciphertext + tag, None)
```

### 7.2 Encrypted iTunes backup
Ruby uses:
- Manifest.plist to obtain manifest key and protection class
- AES key unwrap + AES-256-CBC decrypt for Manifest.db

Python should port AppleBackupHashed logic if we keep iTunes support.

## 8) Python module design

Proposed package layout inside ai-apple-notes-sync-with-diff:
```
notes_parser/
  __init__.py
  cli.py
  versions.py
  backup/
    base.py
    mac.py
    hashed.py
    physical.py
    single.py
  db/
    notestore.py
    queries.py
  notes/
    account.py
    folder.py
    note.py
    embedded/
      base.py
      inline.py
      table.py
      image.py
      ...
  crypto/
    decrypter.py
  proto/
    notestore.proto
    notestore_pb2.py
  html/
    attribute_runs.py
    builders.py
  nska/
    decode.py
```

Key class ports:
- AppleNoteStore -> NoteStore
- AppleNote -> Note
- AppleNotesAccount -> Account
- AppleNotesFolder -> Folder
- AppleNotesEmbeddedObject -> EmbeddedObject (+ subclasses)
- AppleDecrypter -> Decrypter

## 9) CLI parity

Match Ruby CLI options where possible:
- --itunes-dir, --physical, --file, --mac
- --output-dir, --one-output-folder
- --password-file, --manual-password, --show-password-successes
- --range-start, --range-end
- --retain-display-order
- --individual-files
- --uuid

Also add our existing workflow:
- --markdown (generate markdown in exports/markdown)
- --diff (generate diffs)

## 10) Integration with existing Python project

Current `scripts/diff_notes.py` uses Ruby export. Replace `run_export()` with Python export:
- Add `notes_parser/cli.py export` to generate JSON/HTML into exports/latest/notes_rip
- Use same JSON schema so `Export.from_json` continues to work.

## 11) Testing strategy

- Unit tests for:
  - version detection
  - core_time conversion
  - gzip decompress
  - protobuf decode for known fixtures
  - embedded table parsing (small mergeabledata fixture)
  - NSKeyedArchive decode (fixture with known keys)
- Integration test that loads a fixture NoteStore.sqlite and produces JSON that matches Ruby output for a subset.

## 12) Known tricky areas (do not skip)

- Attribute run merging and HTML generation (lists, checklists, blockquotes).
- iOS 17+ ZGENERATION paths for attachments and thumbnails.
- Encrypted notes that require ZUNAPPLIEDENCRYPTEDRECORDDATA keys.
- LocalAccount where account folder is not under Accounts/.

