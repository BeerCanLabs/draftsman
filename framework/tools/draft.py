#!/usr/bin/env python3
"""DRAFT command-line entry point.

Usage:
    python3 framework/tools/draft.py migrate --ai-gateway --dry-run [--workspace PATH]
    python3 framework/tools/draft.py migrate --ai-gateway --write [--workspace PATH]
    python3 framework/tools/draft.py migrate --retire-domain-layout --dry-run [--workspace PATH]
    python3 framework/tools/draft.py migrate --retire-domain-layout --write [--workspace PATH]
    python3 framework/tools/draft.py impact <uid> [--format table|json] [--workspace PATH]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

TOOLS_ROOT = Path(__file__).resolve().parent
if str(TOOLS_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT))

import migrate_ai_gateway  # noqa: E402
import version_change_impact  # noqa: E402
from migrate_domain_layout import main as migrate_domain_layout_main  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="draft", description="DRAFT framework command line.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    migrate = subparsers.add_parser("migrate", help="Run an optional catalog migration.")
    target = migrate.add_mutually_exclusive_group(required=True)
    target.add_argument(
        "--ai-gateway",
        action="store_true",
        help="Rewrite deprecated ai_gateway objects as network_service objects with the AI Gateway capability.",
    )
    target.add_argument(
        "--retire-domain-layout",
        action="store_true",
        help="Copy deprecated domain and diagram_layout data onto capability.domainLabel and pattern diagramOrder.",
    )
    migrate.add_argument("--workspace", type=Path, default=Path("."), help="Workspace root. Defaults to .")
    mode = migrate.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="List changes without writing files.")
    mode.add_argument("--write", action="store_true", help="Rewrite matching files in place.")
    impact = subparsers.add_parser("impact", help="List products that consume a service definition.")
    impact.add_argument("uid", help="Service definition uid.")
    impact.add_argument("--format", choices=("table", "json"), default="table", help="Output format. Defaults to table.")
    impact.add_argument("--workspace", type=Path, default=Path("."), help="Workspace root. Defaults to .")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "migrate":
        forwarded = ["--workspace", str(args.workspace)]
        forwarded.append("--write" if args.write else "--dry-run")
        if args.ai_gateway:
            return migrate_ai_gateway.main(forwarded)
        if args.retire_domain_layout:
            return migrate_domain_layout_main(forwarded)
        parser.error("migrate requires --ai-gateway or --retire-domain-layout")
    if args.command == "impact":
        return version_change_impact.run_impact(args.uid, args.workspace.resolve(), args.format)
    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
