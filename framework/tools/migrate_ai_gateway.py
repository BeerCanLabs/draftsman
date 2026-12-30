#!/usr/bin/env python3
"""Rewrite deprecated ai_gateway objects as network_service objects.

The optional migration keeps each object's uid, path, and file name. It changes
only ``type`` and adds the AI Gateway capability when that uid is absent. It
never generates ``modelRouting``. ``--dry-run`` lists changes without writing.
``--write`` rewrites each matching file in place.

Usage:
    python3 framework/tools/draft.py migrate --ai-gateway --dry-run [--workspace PATH]
    python3 framework/tools/draft.py migrate --ai-gateway --write [--workspace PATH]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import yaml

AI_GATEWAY_CAPABILITY_UID = "01KTWS3D6T-5TAZ"
SKIP_DIR_NAMES = {".git", ".draft", "tools", "schemas", "docs", "adrs", ".github"}


def catalog_roots(workspace: Path) -> list[Path]:
    roots: list[Path] = []
    catalog = workspace / "catalog"
    if catalog.is_dir():
        roots.append(catalog)
    examples_catalog = workspace / "examples" / "catalog"
    if examples_catalog.is_dir() and examples_catalog not in roots:
        roots.append(examples_catalog)
    return roots


def iter_yaml_files(workspace: Path, roots: list[Path]) -> list[Path]:
    files: list[Path] = []
    workspace = workspace.resolve()
    for root in roots:
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in {".yaml", ".yml"}:
                continue
            # Skip only on the path inside the workspace. Absolute parents such as
            # /tmp/docs/adopter-ws must not hide catalog files.
            relative_parts = path.resolve().relative_to(workspace).parts
            if any(part in SKIP_DIR_NAMES for part in relative_parts):
                continue
            files.append(path)
    return files


def load_mapping(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError("top-level YAML document must be a mapping")
    return data


def capability_list(obj: dict[str, Any]) -> list[Any]:
    capabilities = obj.get("capabilities")
    if capabilities is None:
        return []
    if isinstance(capabilities, list):
        return list(capabilities)
    return [capabilities]


def plan_change(obj: dict[str, Any]) -> tuple[dict[str, Any], bool] | None:
    if obj.get("type") != "ai_gateway":
        return None
    updated = dict(obj)
    updated["type"] = "network_service"
    capabilities = capability_list(obj)
    added = AI_GATEWAY_CAPABILITY_UID not in capabilities
    if added:
        capabilities.append(AI_GATEWAY_CAPABILITY_UID)
        updated["capabilities"] = capabilities
    elif "capabilities" not in obj:
        updated["capabilities"] = capabilities
    return updated, added


def relative_display(path: Path, workspace: Path) -> str:
    try:
        return path.relative_to(workspace).as_posix()
    except ValueError:
        return path.as_posix()


def format_change(uid: str, rel_path: str, added_capability: bool) -> str:
    detail = "ai_gateway -> network_service, uid kept"
    if added_capability:
        detail = f"ai_gateway -> network_service, + capabilities {AI_GATEWAY_CAPABILITY_UID}, uid kept"
    return f"{uid}  {rel_path}\n                 {detail}"


def collect_changes(workspace: Path) -> tuple[list[tuple[str, Path, dict[str, Any], bool]], str | None]:
    roots = catalog_roots(workspace)
    if not roots:
        return [], f"Catalog directory not found in {workspace}"
    planned: list[tuple[str, Path, dict[str, Any], bool]] = []
    for path in iter_yaml_files(workspace, roots):
        try:
            obj = load_mapping(path)
        except Exception as exc:  # noqa: BLE001
            return [], f"{relative_display(path, workspace)}: cannot read file ({exc})"
        planned_change = plan_change(obj)
        if planned_change is None:
            continue
        updated, added = planned_change
        uid = str(obj.get("uid") or "")
        planned.append((uid, path, updated, added))
    planned.sort(key=lambda item: item[0])
    return planned, None


def write_object(path: Path, obj: dict[str, Any]) -> None:
    path.write_text(yaml.safe_dump(obj, sort_keys=False, allow_unicode=True), encoding="utf-8")


def run_migration(workspace: Path, *, write: bool) -> int:
    planned, error = collect_changes(workspace)
    if error:
        print(error, file=sys.stderr)
        return 1
    for uid, path, _updated, added in planned:
        print(format_change(uid, relative_display(path, workspace), added))
    count = len(planned)
    if write:
        for _uid, path, updated, _added in planned:
            try:
                write_object(path, updated)
            except Exception as exc:  # noqa: BLE001
                print(f"{relative_display(path, workspace)}: cannot write file ({exc})", file=sys.stderr)
                return 1
        noun = "object" if count == 1 else "objects"
        print(f"{count} {noun} changed")
    else:
        noun = "object" if count == 1 else "objects"
        print(f"{count} {noun} would change")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Migrate deprecated ai_gateway objects to network_service.")
    parser.add_argument("--workspace", type=Path, default=Path("."), help="Workspace root. Defaults to .")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="List changes without writing files.")
    mode.add_argument("--write", action="store_true", help="Rewrite each ai_gateway file in place.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    workspace = args.workspace.resolve()
    return run_migration(workspace, write=bool(args.write))


if __name__ == "__main__":
    sys.exit(main())
