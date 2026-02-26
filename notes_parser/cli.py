"""CLI for Python Notes parser."""

from __future__ import annotations

import argparse
import logging
from datetime import datetime
from pathlib import Path

from .backup import AppleBackup
from .exporter import ExportOptions, export_notes


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Apple Notes parser (Python)")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "-i", "--itunes-dir", dest="itunes_dir", help="Root directory of an iTunes backup"
    )
    group.add_argument("-f", "--file", dest="file", help="Single NoteStore.sqlite file")
    group.add_argument(
        "-p", "--physical", dest="physical", help="Root directory of a physical backup"
    )
    group.add_argument(
        "-m", "--mac", dest="mac", help="Root directory of Mac Notes group container"
    )

    parser.add_argument(
        "-g", "--one-output-folder", action="store_true", help="Always write to same output folder"
    )
    parser.add_argument("-o", "--output-dir", default="./output", help="Output directory")
    parser.add_argument("-w", "--password-file", help="File with passwords, one per line")
    parser.add_argument("--manual-password", help="Manually enter password")
    parser.add_argument(
        "--show-password-successes", action="store_true", help="Show successful passwords"
    )
    parser.add_argument(
        "-r", "--retain-display-order", action="store_true", help="Retain display order"
    )
    parser.add_argument("--range-start", help="Start date YYYY-MM-DD")
    parser.add_argument("--range-end", help="End date YYYY-MM-DD")
    parser.add_argument(
        "--individual-files", action="store_true", help="Output individual HTML files"
    )
    parser.add_argument("--uuid", action="store_true", help="Use UUIDs in HTML output")
    parser.add_argument(
        "--diff", action="store_true", help="Run export+diff (uses current project diff logic)"
    )
    parser.add_argument(
        "--markdown", action="store_true", help="Generate markdown files after export"
    )
    parser.add_argument(
        "--markdown-output-dir",
        help="Output directory for markdown files (used with --markdown or --diff)",
    )

    return parser


def parse_date(value: str | None) -> int | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    return int(dt.timestamp())


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO)
    parser = build_parser()
    args = parser.parse_args(argv)
    markdown_output_dir = Path(args.markdown_output_dir) if args.markdown_output_dir else None

    if args.diff:
        from scripts.diff_notes import main as diff_main

        return diff_main(markdown_output_dir=markdown_output_dir)

    backup_type = None
    target = None
    if args.itunes_dir:
        backup_type = AppleBackup.HASHED_BACKUP_TYPE
        target = Path(args.itunes_dir)
    elif args.file:
        backup_type = AppleBackup.SINGLE_FILE_BACKUP_TYPE
        target = Path(args.file)
    elif args.physical:
        backup_type = AppleBackup.PHYSICAL_BACKUP_TYPE
        target = Path(args.physical)
    elif args.mac:
        backup_type = AppleBackup.MAC_BACKUP_TYPE
        target = Path(args.mac)

    output_dir = Path(args.output_dir)

    options = ExportOptions(
        backup_type=backup_type,
        target_directory=target,
        output_directory=output_dir,
        one_output_folder=args.one_output_folder,
        password_file=Path(args.password_file) if args.password_file else None,
        manual_password=args.manual_password,
        show_password_successes=args.show_password_successes,
        retain_order=args.retain_display_order,
        range_start=parse_date(args.range_start),
        range_end=parse_date(args.range_end),
        individual_files=args.individual_files,
        use_uuid=args.uuid,
    )

    export_notes(options)

    if args.markdown:
        from scripts.diff_notes import (
            MD_DIR,
            find_latest_export,
            generate_markdown_files,
            load_export,
        )

        latest = find_latest_export()
        if latest:
            export = load_export(latest)
            count = generate_markdown_files(export, output_dir=markdown_output_dir)
            print(f"Generated {count} markdown files in {markdown_output_dir or MD_DIR}")

    return 0
