# Notes Diff Tracker

Track changes in Apple Notes exports over time. Generates diffs showing added, modified, and removed notes.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) package manager
- Ruby 3.0+ (for [apple_cloud_notes_parser](https://github.com/threeplanetssoftware/apple_cloud_notes_parser))

## Setup

```bash
# Clone the Ruby parser (sibling directory)
cd ..
git clone https://github.com/threeplanetssoftware/apple_cloud_notes_parser.git
cd apple_cloud_notes_parser && bundle install && cd ..

# Install Python dependencies
cd notes-diff-tracker
make setup
```

## Usage

```bash
make diff      # Export notes + generate diff + create markdown files
make export    # Just run Ruby export (JSON + HTML)
make markdown  # Regenerate markdown from existing export
```

## Output

```
../exports/
├── latest/notes_rip/
│   ├── html/          # Individual HTML files by folder
│   └── json/          # Full JSON export
├── markdown/          # Markdown files with YAML frontmatter
│   ├── Cooking/
│   ├── Work/
│   └── ...
└── diffs/             # Incremental diff JSONs
    └── 2026-01-04_12-00-00.json
```

## Markdown Format

Each note is saved as a markdown file with YAML frontmatter:

```markdown
---
title: "Meeting Notes"
uuid: 2EA4C4A3-84C3-470B-8A34-55EB0E178519
folder: "Work"
created: 2025-01-02 14:00:00 +0100
modified: 2025-01-05 16:00:00 +0100
---

# Meeting Notes

Note content here...
```

File modification times are set to match the note's actual modification date.

## Diff Format

```json
{
  "timestamp": "2026-01-04T12:00:00",
  "summary": {
    "notes_added": 2,
    "notes_modified": 5,
    "notes_removed": 1,
    "folders_added": 1,
    "folders_removed": 0
  },
  "notes": {
    "added": [...],
    "modified": [{"before": {...}, "after": {...}}],
    "removed": [...]
  },
  "folders": {
    "added": [...],
    "removed": [...]
  }
}
```

## Development

```bash
make test      # Run pytest
make lint      # Run ruff linter
make format    # Format code
```
