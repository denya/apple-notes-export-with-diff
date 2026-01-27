# Notes Parser Research Distillation

## Scope
This repo now contains a full Python port of the `apple_cloud_notes_parser` Ruby library with diff and markdown features integrated. The Python package lives under `notes_parser/` and is the default export path used by `scripts/diff_notes.py` and the Makefile.

## How to Run Export (Mac Notes)
- From repo: `uv run python -m notes_parser.cli -m ~/Library/Group\ Containers/group.com.apple.notes -o ../exports/latest -g --individual-files`
- Or: `make export`

Notes:
- `uv` does not expose `project.scripts` by default, so the Makefile calls the module directly.
- Exports are written to `../exports/latest/notes_rip/`.

## JSON/HTML Outputs
- JSON: `../exports/latest/notes_rip/json/all_notes_1.json`
- HTML: `../exports/latest/notes_rip/html/note_store1/index.html`

## Diff + Markdown
- `make diff` runs export + diff pipeline.
- `make markdown` regenerates markdown from latest export.

## Tests
- `uv run pytest -v`
- Current tests: diff logic, HTML rendering, plaintext extraction, version guessing.

## Key Implementation Notes
- Python package: `notes_parser/` mirrors Ruby logic (backup handling, CloudKit parsing, embedded objects, HTML generation, JSON/CSV export).
- JSON serialization uses `MessageToDict` for note proto to avoid non-serializable protobuf objects.
- `render_html()` converts internal `Node` trees into HTML strings for JSON.

## Known Issues / Findings
- Export may log `Error ripping note <id>: list index out of range` for notes with complex embedded data. Export continues and still outputs JSON/HTML, but some notes may be partially parsed.
- This matches embedded object reconstruction edge cases (tables/mergeable data). If needed, instrument `notes_parser/embedded.py` and `notes_parser/html.py` for more robust handling.

## Recent Fixes (Why Export Works Now)
- Fixed AppleNoteStoreVersion comparisons to allow range checks.
- Hardened CloudKit parsing type checks.
- Converted embedded object `html` fields to rendered strings (`render_html(...)`) and file paths to `str(...)` before JSON dump.
- Eliminated JSON serialization errors from `Node`/`Path` types.

## Permissions / Environment
- `uv` may require cache access outside the sandbox (e.g., `~/.cache/uv`).
- Mac Notes export needs access to `~/Library/Group Containers/group.com.apple.notes`.

