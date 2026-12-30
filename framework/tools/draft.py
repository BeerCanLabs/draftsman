#!/usr/bin/env python3
"""DRAFT command-line entry point.

Usage:
    draft migrate --retire-domain-layout --dry-run [--workspace PATH]
    draft migrate --retire-domain-layout --write [--workspace PATH]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

TOOLS_ROOT = Path(__file__).resolve().parent
if str(TOOLS_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT))

from migrate_domain_layout import main as migrate_domain_layout_main  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="draft", description="DRAFT framework commands.")
    sub = parser.add_subparsers(dest="command", required=True)
    migrate = sub.add_parser("migrate", help="Run an optional catalog migration.")
    migrate.add_argument("--retire-domain-layout", action="store_true", required=True)
    migrate.add_argument("--workspace", type=Path, default=Path("."))
    mode = migrate.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "migrate" and args.retire_domain_layout:
        forwarded = ["--workspace", str(args.workspace)]
        forwarded.append("--write" if args.write else "--dry-run")
        return migrate_domain_layout_main(forwarded)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
