# Apple Notes Parser & Diff Tracker

Export, track, and version your Apple Notes. This tool reads the Apple Notes database, generates structured exports (JSON, HTML, Markdown), and tracks changes over time with automatic diffing.

> **Note**: This is a Python port of the original [apple_cloud_notes_parser](https://github.com/threeplanetssoftware/apple_cloud_notes_parser) Ruby tool, automagically ported to Python by [Claude Code](https://claude.com/claude-code) with added diff tracking and markdown export features.

## Features

- 📝 **Parse Apple Notes**: Extracts notes from macOS, iOS backups, iTunes backups
- 🔄 **Track Changes**: Automatically diff exports to show added, modified, and removed notes
- 📄 **Multiple Formats**: Export to JSON, HTML, and Markdown with YAML frontmatter
- 🔒 **Encryption Support**: Handles password-protected notes and encrypted backups
- 📦 **Modern Python**: Built with Python 3.10+, Pydantic models, and uv package manager
- ✅ **Well Tested**: Comprehensive test suite with pytest

## Quick Start

### Requirements

- Python 3.10 or higher
- [uv](https://docs.astral.sh/uv/) package manager
- macOS (for direct Apple Notes access)

### Installation

```bash
# Clone the repository
git clone <your-repo-url>
cd ai-apple-notes-sync-with-diff

# Install dependencies
make setup
```

### Usage

```bash
# Export notes, generate diff, and create markdown files
make diff

# Just export notes (JSON + HTML)
make export

# Regenerate markdown from existing export
make markdown
```

That's it! Your notes will be exported to `../exports/`.

## Output Structure

```
../exports/
├── latest/
│   └── notes_rip/
│       ├── html/              # HTML files organized by folder
│       └── json/              # Full JSON export
├── markdown/                  # Markdown files with YAML frontmatter
│   ├── Personal/
│   ├── Work/
│   └── Recipes/
└── diffs/                     # Change tracking JSONs
    └── 2026-01-27_14-30-00.json
```

## Markdown Export Example

Each note becomes a markdown file with metadata:

```markdown
---
title: "Meeting Notes - Q1 Planning"
uuid: 2EA4C4A3-84C3-470B-8A34-55EB0E178519
folder: "Work"
created: 2025-01-15 09:00:00 +0100
modified: 2025-01-27 14:30:00 +0100
---

# Meeting Notes - Q1 Planning

- Budget allocation
- Team goals
- Timeline discussion
```

File timestamps are preserved to match the note's actual modification date.

## Advanced Usage

### Direct CLI Access

```bash
# Export from Apple Notes database
uv run python -m notes_parser.cli \
  -m ~/Library/Group\ Containers/group.com.apple.notes \
  -o ../exports/latest \
  -g --individual-files
```

### Supported Database Locations

- **macOS**: `~/Library/Group Containers/group.com.apple.notes`
- **iTunes Backup**: Hashed backup with `Manifest.db`
- **Physical Backup**: Root above `/private`
- **Single Database**: Direct `.sqlite` file path

## Development

```bash
make test      # Run pytest test suite
make lint      # Check code with ruff
make format    # Format code with ruff
make clean     # Remove cache files
```

### Project Structure

```
ai-apple-notes-sync-with-diff/
├── notes_parser/          # Core parser (Python port of Ruby tool)
│   ├── backup.py         # Backup handling
│   ├── note.py           # Note parsing
│   ├── html.py           # HTML generation
│   └── cli.py            # Command-line interface
├── scripts/
│   ├── models.py         # Pydantic data models
│   └── diff_notes.py     # Diff logic and markdown export
├── tests/                # pytest test suite
└── docs/                 # Technical specifications
```

## How It Works

1. **Parse**: Reads the SQLite database used by Apple Notes
2. **Extract**: Decodes CloudKit protobuf records and reconstructs note content
3. **Export**: Generates JSON, HTML, and Markdown files
4. **Diff**: Compares with previous exports to track changes
5. **Track**: Saves incremental diffs with timestamps

## Diff Output Example

```json
{
  "timestamp": "2026-01-27T14:30:00",
  "summary": {
    "notes_added": 3,
    "notes_modified": 5,
    "notes_removed": 1,
    "folders_added": 1,
    "folders_removed": 0
  },
  "notes": {
    "added": [{"uuid": "...", "title": "New Note", ...}],
    "modified": [{"before": {...}, "after": {...}}],
    "removed": [{"uuid": "...", "title": "Deleted Note", ...}]
  }
}
```

## Credits

- Original Ruby tool: [apple_cloud_notes_parser](https://github.com/threeplanetssoftware/apple_cloud_notes_parser) by threeplanetssoftware
- Python port and diff features: Ported to Python by [Claude Code](https://claude.com/claude-code)

## License

MIT (see LICENSE file)
