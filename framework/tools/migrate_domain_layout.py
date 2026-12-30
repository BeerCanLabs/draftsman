#!/usr/bin/env python3
"""Optional migration: retire domain and diagram_layout objects.

Copies domain names and icons onto capability.domainLabel, copies diagram_layout
lists onto software_deployment_pattern.diagramOrder, removes capability.domain,
and deletes migrated domain and diagram_layout files that nothing else still
references. Capability and pattern uids stay the same.

Usage:
    python3 framework/tools/migrate_domain_layout.py --workspace PATH --dry-run
    python3 framework/tools/migrate_domain_layout.py --workspace PATH --write
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import yaml

TOOLS_ROOT = Path(__file__).resolve().parent
if str(TOOLS_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT))

from domain_layout import (  # noqa: E402
    domain_label_disagrees,
    domain_label_of,
    format_domain_label,
    layout_entries,
    rewrite_icon_to_workspace,
)
from validate import (  # noqa: E402
    extract_referenced_uids,
    load_workspace_decision_record_approval_policy,
)


def _workspace_yaml_files(workspace: Path) -> list[Path]:
    files: list[Path] = []
    for folder in (workspace / "catalog", workspace / "configurations"):
        if not folder.is_dir():
            continue
        files.extend(sorted(path for path in folder.rglob("*.yaml") if path.is_file()))
        files.extend(sorted(path for path in folder.rglob("*.yml") if path.is_file()))
    return files


def _load_objects(workspace: Path) -> dict[Path, dict[str, Any]]:
    objects: dict[Path, dict[str, Any]] = {}
    for path in _workspace_yaml_files(workspace):
        try:
            with path.open("r", encoding="utf-8") as handle:
                docs = [doc for doc in yaml.safe_load_all(handle) if doc is not None]
        except Exception:
            continue
        if len(docs) == 1 and isinstance(docs[0], dict):
            objects[path] = docs[0]
    return objects


def _rel(path: Path, workspace: Path) -> str:
    try:
        return path.resolve().relative_to(workspace.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _dump(obj: dict[str, Any]) -> str:
    return yaml.safe_dump(obj, sort_keys=False, allow_unicode=True, default_flow_style=False)


def _approval_domain_tokens(workspace: Path) -> set[str]:
    policy = load_workspace_decision_record_approval_policy(workspace, [])
    tokens: set[str] = set()
    for rule in policy.get("rules") or []:
        if not isinstance(rule, dict):
            continue
        match = rule.get("match")
        if isinstance(match, dict) and match.get("domain"):
            tokens.add(str(match["domain"]))
    return tokens


def _contains_uid(data: Any, uid: str) -> bool:
    refs: set[str] = set()
    extract_referenced_uids(data, refs)
    if uid in refs:
        return True
    if isinstance(data, dict):
        return any(_contains_uid(value, uid) for key, value in data.items() if key != "uid")
    if isinstance(data, list):
        return any(_contains_uid(item, uid) for item in data)
    return str(data) == uid


def plan_migration(workspace: Path) -> dict[str, Any]:
    objects = _load_objects(workspace)
    by_uid: dict[str, tuple[Path, dict[str, Any]]] = {}
    for path, obj in objects.items():
        uid = str(obj.get("uid") or "")
        if uid:
            by_uid[uid] = (path, obj)

    domains = {uid: pair for uid, pair in by_uid.items() if pair[1].get("type") == "domain"}
    layouts = {uid: pair for uid, pair in by_uid.items() if pair[1].get("type") == "diagram_layout"}
    capabilities = {uid: pair for uid, pair in by_uid.items() if pair[1].get("type") == "capability"}
    patterns = {uid: pair for uid, pair in by_uid.items() if pair[1].get("type") == "software_deployment_pattern"}

    capability_changes: list[dict[str, Any]] = []
    pattern_changes: list[dict[str, Any]] = []
    warnings: list[str] = []
    referenced_domains: set[str] = set()

    for cap_uid, (path, cap) in sorted(capabilities.items()):
        domain_uid = str(cap.get("domain") or "").strip()
        if not domain_uid:
            continue
        referenced_domains.add(domain_uid)
        domain_pair = domains.get(domain_uid)
        existing = domain_label_of(cap)
        new_obj = dict(cap)
        actions: list[str] = []
        if existing is None and domain_pair is not None:
            domain_path, domain_obj = domain_pair
            label: dict[str, Any] = {"name": str(domain_obj.get("name") or "").strip()}
            if domain_obj.get("icon"):
                label["icon"] = rewrite_icon_to_workspace(
                    domain_obj.get("icon"),
                    domain_file=domain_path,
                    workspace_root=workspace,
                )
            new_obj["domainLabel"] = label
            actions.append(f"+ domainLabel {format_domain_label(label)}")
        elif existing is not None and domain_pair is not None:
            domain_obj = domain_pair[1]
            old_label = {"name": str(domain_obj.get("name") or "").strip()}
            if domain_obj.get("icon"):
                old_label["icon"] = domain_obj.get("icon")
            if domain_label_disagrees(cap.get("domainLabel") or {}, domain_obj):
                warnings.append(
                    f"WARNING {cap_uid} kept existing domainLabel {format_domain_label(cap.get('domainLabel') or {})}; "
                    f"old value was {format_domain_label(old_label)}"
                )
        if "domain" in new_obj:
            new_obj.pop("domain", None)
            actions.append("- domain")
        if actions:
            capability_changes.append({
                "uid": cap_uid,
                "path": path,
                "object": new_obj,
                "line": f"{cap_uid}  {_rel(path, workspace)}  {', '.join(actions)}",
            })

    layouts_by_pattern: dict[str, list[tuple[str, Path, dict[str, Any]]]] = {}
    for layout_uid, (path, layout) in layouts.items():
        pattern_uid = str(layout.get("pattern") or "")
        layouts_by_pattern.setdefault(pattern_uid, []).append((layout_uid, path, layout))

    for pattern_uid, entries in layouts_by_pattern.items():
        entries.sort(key=lambda item: item[0])
        layout_uid, _layout_path, layout = entries[0]
        pattern_pair = patterns.get(pattern_uid)
        if pattern_pair is None:
            continue
        pattern_path, pattern = pattern_pair
        if isinstance(pattern.get("diagramOrder"), dict):
            inline = pattern.get("diagramOrder") or {}
            legacy = {view: layout_entries(layout.get(view)) for view in ("logical", "deployment")}
            inline_lists = {view: layout_entries(inline.get(view)) for view in ("logical", "deployment") if view in inline}
            differs = False
            for view in ("logical", "deployment"):
                if view in inline_lists:
                    if inline_lists[view] != legacy.get(view, []):
                        differs = True
                elif legacy.get(view):
                    differs = True
            if differs:
                warnings.append(
                    f"WARNING {pattern_uid} kept existing diagramOrder; old value was diagram_layout {layout_uid}"
                )
            continue
        new_obj = dict(pattern)
        order: dict[str, Any] = {}
        if "logical" in layout:
            order["logical"] = layout_entries(layout.get("logical"))
        if "deployment" in layout:
            order["deployment"] = layout_entries(layout.get("deployment"))
        new_obj["diagramOrder"] = order
        pattern_changes.append({
            "uid": pattern_uid,
            "path": pattern_path,
            "object": new_obj,
            "line": f"{pattern_uid}  {_rel(pattern_path, workspace)}  + diagramOrder",
        })

    # Simulated catalog after capability.domain removal and inline copies.
    simulated: dict[str, dict[str, Any]] = {uid: dict(obj) for uid, (_path, obj) in by_uid.items()}
    for change in capability_changes:
        simulated[change["uid"]] = change["object"]
    for change in pattern_changes:
        simulated[change["uid"]] = change["object"]

    approval_tokens = _approval_domain_tokens(workspace)
    file_actions: list[dict[str, Any]] = []

    def other_referrer(uid: str, self_uid: str) -> str | None:
        for other_uid, obj in simulated.items():
            if other_uid == self_uid:
                continue
            if obj.get("type") == "capability" and str(obj.get("domain") or "") == uid:
                return other_uid
            probe = dict(obj)
            probe.pop("uid", None)
            if _contains_uid(probe, uid):
                return other_uid
        return None

    for domain_uid, (path, domain_obj) in sorted(domains.items(), key=lambda item: _rel(item[1][0], workspace)):
        rel = _rel(path, workspace)
        referrer = other_referrer(domain_uid, domain_uid)
        approval_hit = domain_uid in approval_tokens or str(domain_obj.get("name") or "") in approval_tokens
        if domain_uid not in referenced_domains:
            file_actions.append({"action": "KEEP", "path": path, "rel": rel, "reason": "no capability references it"})
        elif referrer:
            file_actions.append({"action": "KEEP", "path": path, "rel": rel, "reason": f"still referenced by {referrer}"})
        elif approval_hit:
            file_actions.append({"action": "KEEP", "path": path, "rel": rel, "reason": "still referenced by an approval rule"})
        else:
            file_actions.append({"action": "DELETE", "path": path, "rel": rel, "reason": ""})

    for layout_uid, (path, layout) in sorted(layouts.items(), key=lambda item: _rel(item[1][0], workspace)):
        rel = _rel(path, workspace)
        pattern_uid = str(layout.get("pattern") or "")
        referrer = other_referrer(layout_uid, layout_uid)
        if pattern_uid not in patterns:
            file_actions.append({"action": "KEEP", "path": path, "rel": rel, "reason": "pattern is missing"})
        elif referrer:
            file_actions.append({"action": "KEEP", "path": path, "rel": rel, "reason": f"still referenced by {referrer}"})
        else:
            file_actions.append({"action": "DELETE", "path": path, "rel": rel, "reason": ""})

    deletes = [item for item in file_actions if item["action"] == "DELETE"]
    keeps = [item for item in file_actions if item["action"] == "KEEP"]
    changed = len(capability_changes) + len(pattern_changes)
    return {
        "capability_changes": capability_changes,
        "pattern_changes": pattern_changes,
        "deletes": deletes,
        "keeps": keeps,
        "warnings": warnings,
        "changed": changed,
        "deleted": len(deletes),
    }


def format_plan(plan: dict[str, Any], *, write: bool) -> str:
    lines: list[str] = []
    for change in plan["capability_changes"] + plan["pattern_changes"]:
        lines.append(change["line"])
    for item in plan["deletes"]:
        lines.append(f"DELETE {item['rel']}")
    for item in plan["keeps"]:
        lines.append(f"KEEP   {item['rel']}  {item['reason']}")
    lines.extend(plan["warnings"])
    if plan["changed"] == 0 and plan["deleted"] == 0:
        lines.append(
            "0 objects changed, 0 files deleted" if write else "0 objects would change, 0 files would be deleted"
        )
    else:
        changed_word = "changed" if write else "would change"
        deleted_word = "deleted" if write else "would be deleted"
        total = plan["changed"] + plan["deleted"]
        lines.append(f"{total} objects {changed_word}, {plan['deleted']} files {deleted_word}")
    return "\n".join(lines) + "\n"


def apply_plan(plan: dict[str, Any]) -> None:
    for change in plan["capability_changes"] + plan["pattern_changes"]:
        change["path"].write_text(_dump(change["object"]), encoding="utf-8")
    for item in plan["deletes"]:
        item["path"].unlink()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Retire domain and diagram_layout objects.")
    parser.add_argument("--workspace", type=Path, default=Path("."))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    workspace = args.workspace.resolve()
    plan = plan_migration(workspace)
    write = bool(args.write)
    sys.stdout.write(format_plan(plan, write=write))
    if write:
        apply_plan(plan)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
