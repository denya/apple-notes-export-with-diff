# Development Guide

## Project Structure
```
ai-apple-notes-sync/
├── apple_cloud_notes_parser/   # Original Ruby library (don't modify)
├── notes-diff-tracker/         # This project (Python)
│   ├── scripts/
│   │   ├── models.py          # Pydantic models
│   │   └── diff_notes.py      # Diff logic + CLI
│   └── tests/
└── exports/                    # Output (outside repos)
    ├── latest/                 # Full export (JSON + HTML)
    ├── markdown/               # Markdown files
    └── diffs/                  # Incremental diffs
```

## Tech Stack
- Python 3.12+
- uv (package manager)
- ruff (linter/formatter)
- pytest (testing)
- Pydantic (data models)

## Commands
```bash
make setup      # uv sync
make diff       # Export + diff + markdown
make export     # Just Ruby parser (JSON + HTML)
make markdown   # Regenerate markdown only
make test       # pytest -v
make lint       # ruff check
```

## Key Files

### scripts/models.py
- `Note`: uuid, title, folder, plaintext, creation_time, modify_time
- `Folder`: uuid, name, account
- `Export`: notes dict + folders dict
- `DiffResult`: summary + notes diff + folders diff

### scripts/diff_notes.py
- `load_export(path)`: Load JSON export
- `diff_exports(old, new)`: Generate diff
- `generate_markdown_files(export)`: Create .md files with frontmatter
- `main()`: CLI entry point

## Paths (defined in diff_notes.py)
```python
EXPORTS_DIR = REPO_ROOT / "exports"      # ../exports
PARSER_DIR = REPO_ROOT / "apple_cloud_notes_parser"
```

## Testing
- Fixtures in `tests/fixtures/`
- 23 test cases
- Run: `make test`
