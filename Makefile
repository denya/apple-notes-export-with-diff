.PHONY: setup export diff markdown test lint format clean help

# Paths relative to this Makefile
REPO_ROOT := $(shell dirname $(realpath $(firstword $(MAKEFILE_LIST))))/..
PARSER_DIR := $(REPO_ROOT)/apple_cloud_notes_parser
EXPORTS_DIR := $(REPO_ROOT)/exports
NOTES_DIR := ~/Library/Group\ Containers/group.com.apple.notes

help:
	@echo "Notes Diff Tracker"
	@echo ""
	@echo "Usage:"
	@echo "  make setup    - Install Python dependencies with uv"
	@echo "  make export   - Run fresh Apple Notes export (JSON + HTML)"
	@echo "  make diff     - Export, generate diff, and create markdown files"
	@echo "  make markdown - Regenerate markdown files from latest export"
	@echo "  make test     - Run pytest test suite"
	@echo "  make lint     - Run ruff linter"
	@echo "  make format   - Format code with ruff"
	@echo "  make clean    - Remove temp files and caches"
	@echo ""
	@echo "Outputs:"
	@echo "  $(EXPORTS_DIR)/latest/     - Latest full export (JSON + HTML)"
	@echo "  $(EXPORTS_DIR)/markdown/   - Markdown files with frontmatter"
	@echo "  $(EXPORTS_DIR)/diffs/      - Incremental diff JSONs"

setup:
	uv sync

export:
	@echo "Running Apple Notes export..."
	@mkdir -p $(EXPORTS_DIR)/latest
	uv run python -m notes_parser.cli -m $(NOTES_DIR) -o $(EXPORTS_DIR)/latest -g --individual-files
	@echo "Export complete:"
	@echo "  HTML: $(EXPORTS_DIR)/latest/notes_rip/html/"
	@echo "  JSON: $(EXPORTS_DIR)/latest/notes_rip/json/"

diff:
	@echo "Running export and generating diff..."
	uv run python -m scripts.diff_notes

markdown:
	@echo "Regenerating markdown files from latest export..."
	uv run python -c "from scripts.diff_notes import load_export, find_latest_export, generate_markdown_files, MD_DIR; p = find_latest_export(); e = load_export(p) if p else None; print(f'Generated {generate_markdown_files(e)} markdown files in {MD_DIR}') if e else print('No export found. Run make diff first.')"

test:
	uv run pytest -v

lint:
	uv run ruff check scripts/ tests/ notes_parser/

format:
	uv run ruff format scripts/ tests/ notes_parser/
	uv run ruff check --fix scripts/ tests/ notes_parser/

clean:
	rm -rf __pycache__ .pytest_cache .ruff_cache
	rm -rf scripts/__pycache__ tests/__pycache__
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete
