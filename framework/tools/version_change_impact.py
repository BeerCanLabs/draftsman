#!/usr/bin/env python3
"""Consumer impact list for a service definition version change.

`draft impact <uid>` lists every consuming product, its owner, the version and
setup it pinned, and the requirements it relies on that definition for. Dropped
satisfactions are flagged. DRAFT produces the list only and sends no notices.
"""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path
from typing import Any

import yaml

import deployment_pattern
import product_hosted_on

LINK_ORDER = (
    "service group substrate",
    "data component runsOn",
    "product component runsOn",
    "service group exposedThrough",
    "inherited edge (follows RA)",
)
TABLE_HEADERS = ("PRODUCT", "OWNER", "LINK", "VERSION PINNED", "SETUP", "RELIES ON")
MIN_WIDTHS = (19, 15, 25, 21, 13, 10)
AI_GATEWAY_WARNING = (
    "WARNING deprecated type ai_gateway: migrate to network_service with the AI Gateway capability"
)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _owner_team(obj: dict[str, Any] | None) -> str:
    owner = (obj or {}).get("owner")
    if isinstance(owner, dict):
        return _text(owner.get("team"))
    return ""


def load_workspace(workspace_root: Path) -> dict[str, Any]:
    """Load catalog objects, requirement groups, and workspace activation."""
    import generate_browser

    catalog = generate_browser.load_objects(workspace_root)
    requirements = generate_browser.load_workspace_requirements(workspace_root)
    workspace_config: dict[str, Any] = {}
    config_path = workspace_root / ".draft" / "workspace.yaml"
    if config_path.exists():
        try:
            loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
            if isinstance(loaded, dict):
                workspace_config = loaded
        except Exception:
            workspace_config = {}
    groups = {uid: item for uid, item in catalog.items() if item.get("type") == "requirement_group"}
    return {
        "catalog": catalog,
        "groups": groups,
        "active_group_ids": set(requirements.get("activeRequirementGroups") or []),
        "require_disposition": requirements.get("requireActiveRequirementGroupDisposition") is True,
        "workspace_config": workspace_config,
        "workspace_root": workspace_root,
    }


def _source_parts(obj: dict[str, Any]) -> tuple[str, ...]:
    source = obj.get("_source")
    if not source:
        return ()
    return Path(str(source)).parts


def synced_slug(obj: dict[str, Any]) -> str:
    parts = _source_parts(obj)
    for index, part in enumerate(parts):
        if part == "external_sdps" and index + 1 < len(parts):
            slug = parts[index + 1]
            if slug.endswith(".yaml"):
                return slug[: -len(".yaml")]
            return slug
    return ""


def _registration_repository(registration: dict[str, Any]) -> tuple[str, str]:
    repo = registration.get("repository") if isinstance(registration.get("repository"), dict) else {}
    owner = _text(repo.get("owner"))
    name = _text(repo.get("name"))
    if owner and name:
        return owner, name
    url = _text(repo.get("url")).rstrip("/")
    if url.endswith(".git"):
        url = url[:-4]
    bits = [item for item in url.replace(":", "/").split("/") if item]
    if len(bits) >= 2:
        return bits[-2], bits[-1]
    return "", ""


def registrations_by_slug(catalog: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for obj in catalog.values():
        if obj.get("type") != "product_registration":
            continue
        owner, name = _registration_repository(obj)
        if not owner or not name:
            continue
        slug = f"{owner}__{name}".lower()
        kind = obj.get("kind")
        # A product registration owns the repository slug used by synced products.
        # Module registrations share the repository and must not replace it.
        if slug not in found or kind in (None, "", "product"):
            found[slug] = obj
    return found


def is_impact_definition(
    obj: dict[str, Any] | None,
    *,
    workspace_config: dict[str, Any] | None = None,
    workspace_root: Path | None = None,
) -> bool:
    if not isinstance(obj, dict):
        return False
    object_type = obj.get("type")
    if object_type == "ai_gateway":
        return (
            deployment_pattern.effective_service_role(
                obj,
                deployment_pattern.object_source_path(obj),
                workspace_config,
                workspace_root,
            )
            == "definition"
        )
    return deployment_pattern.is_definition_object(
        obj,
        path=deployment_pattern.object_source_path(obj),
        workspace_config=workspace_config,
        workspace_root=workspace_root,
    )


def _sorted_links(labels: list[str]) -> list[str]:
    order = {label: index for index, label in enumerate(LINK_ORDER)}
    unique = list(dict.fromkeys(labels))
    return sorted(unique, key=lambda item: (order.get(item, len(LINK_ORDER)), item))


def _product_identity(
    sdp: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    registrations: dict[str, dict[str, Any]],
    slug_counts: dict[str, int],
) -> tuple[str, str, str]:
    slug = synced_slug(sdp)
    sdp_name = _text(sdp.get("name")) or _text(sdp.get("uid"))
    if slug:
        registration = registrations.get(slug.lower())
        owner_name, repo_name = ("", "")
        if registration:
            owner_name, repo_name = _registration_repository(registration)
        if not owner_name or not repo_name:
            if "__" in slug:
                owner_name, repo_name = slug.split("__", 1)
            else:
                owner_name, repo_name = slug, slug
        product = f"{owner_name}/{repo_name}"
        if slug_counts.get(slug.lower(), 0) > 1:
            product = f"{product} ({sdp_name})"
        owner = _owner_team(sdp) or _owner_team(registration) or "-"
        return product, owner, _text(sdp.get("uid"))
    owner = _owner_team(sdp)
    if not owner:
        context = sdp.get("businessContext") if isinstance(sdp.get("businessContext"), dict) else {}
        owner = _text(context.get("ownerNode"))
    return sdp_name, owner or "-", _text(sdp.get("uid"))


def _requirement_lookup(
    sdp: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
) -> dict[tuple[str, str, str], tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None]]:
    found: dict[tuple[str, str, str], tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None]] = {}
    for obj, group_id, group, requirement in product_hosted_on.product_applicable_requirements(
        sdp, catalog, groups, active_group_ids
    ):
        requirement_id = _text(requirement.get("id"))
        entry = product_hosted_on._recorded_entry(obj, group_id, requirement_id)
        found[(_text(obj.get("uid")), group_id, requirement_id)] = (obj, requirement, entry)
    return found


def _capability_for_row(
    lookup: dict[tuple[str, str, str], tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None]],
    row: dict[str, Any],
) -> str:
    key = (_text(row.get("appliesToUid")), _text(row.get("requirementGroup")), _text(row.get("requirementId")))
    item = lookup.get(key)
    if not item:
        return ""
    _obj, requirement, entry = item
    return product_hosted_on.requirement_capability(requirement, entry)


def _rows_with_setup_entries(
    definition: dict[str, Any],
    setup_id: str,
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    entries: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in definition.get("requirementImplementations") or []:
        if isinstance(entry, dict):
            entries[(_text(entry.get("requirementGroup")), _text(entry.get("requirementId")))] = entry
    if setup_id:
        snapshot = product_hosted_on.version_snapshot(definition, definition.get("definitionVersion"))
        setup = next((item for item in snapshot.get("setups") or [] if _text(item.get("id")) == setup_id), None)
        for entry in (setup or {}).get("requirementImplementations") or []:
            if isinstance(entry, dict):
                entries[(_text(entry.get("requirementGroup")), _text(entry.get("requirementId")))] = entry
    enriched = []
    for row in rows:
        copied = dict(row)
        key = (_text(row.get("requirementGroup")), _text(row.get("requirementId")))
        if key in entries:
            copied["entry"] = entries[key]
        enriched.append(copied)
    return enriched


def _current_setup_rows(
    definition: dict[str, Any],
    setup_id: str,
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
) -> tuple[list[dict[str, Any]], bool]:
    snapshot = product_hosted_on.version_snapshot(definition, definition.get("definitionVersion"))
    setup_ids = {_text(item.get("id")) for item in snapshot.get("setups") or []}
    removed = bool(setup_id) and setup_id not in setup_ids
    rows = product_hosted_on.effective_rows_for_pin(
        definition,
        snapshot,
        "" if removed else setup_id,
        catalog,
        groups,
        active_group_ids,
        require_disposition,
    )
    return rows, removed


def _evaluate_sdp(
    sdp: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
    workspace_config: dict[str, Any] | None,
    workspace_root: Path | None,
) -> dict[str, Any]:
    return product_hosted_on.evaluate_product_requirements(
        sdp,
        catalog,
        groups,
        active_group_ids,
        require_disposition,
        workspace_config=workspace_config,
        workspace_root=workspace_root,
    )


def _invalid_pin_sdp(sdp: dict[str, Any], definition: dict[str, Any], recorded_setup: str) -> dict[str, Any]:
    copied = dict(sdp)
    current_ids = {
        _text(item.get("id"))
        for item in deployment_pattern.current_setups(
            definition, path=deployment_pattern.object_source_path(definition)
        )
    }
    setup = recorded_setup if recorded_setup in current_ids else ""
    entries = []
    for entry in product_hosted_on.service_uses_entries(sdp):
        if _text(entry.get("definition")) != _text(definition.get("uid")):
            entries.append(dict(entry))
            continue
        rewritten = {"definition": _text(definition.get("uid"))}
        if setup:
            rewritten["setup"] = setup
        entries.append(rewritten)
    copied["serviceUses"] = entries
    return copied


def relies_on_rows(
    sdp: dict[str, Any],
    definition: dict[str, Any],
    evaluated: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
    *,
    workspace_config: dict[str, Any] | None = None,
    workspace_root: Path | None = None,
) -> list[dict[str, Any]]:
    uid = _text(definition.get("uid"))
    state = (evaluated.get("pins") or {}).get(uid) or {}
    source_eval = evaluated
    invalid = bool(state.get("invalid"))
    recorded_setup = _text(state.get("recordedSetup"))
    recorded_version = _text(state.get("recordedVersion"))
    if invalid:
        source_eval = _evaluate_sdp(
            _invalid_pin_sdp(sdp, definition, recorded_setup),
            catalog,
            groups,
            active_group_ids,
            require_disposition,
            workspace_config,
            workspace_root,
        )
    lookup = _requirement_lookup(sdp, catalog, groups, active_group_ids)
    follows_current = not recorded_version
    fallback = bool((state.get("snapshot") or {}).get("fallback"))
    compare = not follows_current and not invalid and not fallback
    current_version = (
        deployment_pattern.display_version(definition.get("definitionVersion"))
        if definition.get("definitionVersion")
        else ""
    )
    setup_id = recorded_setup if not invalid else (
        recorded_setup
        if recorded_setup
        in {
            _text(item.get("id"))
            for item in deployment_pattern.current_setups(
                definition, path=deployment_pattern.object_source_path(definition)
            )
        }
        else ""
    )
    current_setup_id = recorded_setup if compare else setup_id
    current_rows, setup_removed = _current_setup_rows(
        definition, current_setup_id, catalog, groups, active_group_ids, require_disposition
    )
    current_rows = _rows_with_setup_entries(definition, current_setup_id, current_rows)
    relies: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for row in source_eval.get("requirements") or []:
        if uid not in (row.get("metBy") or []):
            continue
        key = (
            _text(row.get("requirementGroup")),
            _text(row.get("requirementId")),
            _text(row.get("appliesToUid")),
        )
        if key in seen:
            continue
        seen.add(key)
        dropped = None
        if compare and current_version:
            capability = _capability_for_row(lookup, row)
            if setup_removed or not product_hosted_on.setup_provides_capability(current_rows, capability):
                dropped = current_version
        group = groups.get(key[0]) or {"uid": key[0], "name": key[0]}
        label = f"{deployment_pattern.group_label(group)} / {key[1]}"
        relies.append(
            {
                "requirementGroup": key[0],
                "requirementId": key[1],
                "appliesToUid": key[2],
                "droppedIn": dropped,
                "label": label,
            }
        )
    return relies


def _relies_text(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "-"
    parts = []
    for row in rows:
        text = row["label"]
        if row.get("droppedIn"):
            text += f" (dropped in {row['droppedIn']})"
        parts.append(text)
    return "; ".join(parts)


def collect_impact(
    definition_uid: str,
    workspace: dict[str, Any],
) -> dict[str, Any]:
    catalog = workspace["catalog"]
    definition = catalog.get(definition_uid)
    warnings: list[str] = []
    stderr: list[str] = []
    if definition is None:
        import module_sync

        removed = module_sync.removed_uid_owners(Path(workspace.get("workspace_root") or "."))
        if definition_uid in removed:
            name = removed[definition_uid]
            return {
                "error": f'ERROR {definition_uid} was removed by its owning registration "{name}"',
                "exit": 1,
                "stderr": stderr,
            }
        return {"error": f"ERROR unknown uid {definition_uid}", "exit": 1, "stderr": stderr}
    if not is_impact_definition(
        definition,
        workspace_config=workspace.get("workspace_config"),
        workspace_root=workspace.get("workspace_root"),
    ):
        return {"error": f"ERROR {definition_uid} is not a service definition", "exit": 1, "stderr": stderr}
    if definition.get("type") == "ai_gateway":
        stderr.append(AI_GATEWAY_WARNING)

    registrations = registrations_by_slug(catalog)
    consumers_raw: list[tuple[dict[str, Any], list[str]]] = []
    slug_counts: dict[str, int] = {}
    for obj in catalog.values():
        if obj.get("type") != "software_deployment_pattern":
            continue
        links = product_hosted_on.consumption_links(
            obj,
            catalog,
            workspace_config=workspace.get("workspace_config"),
            workspace_root=workspace.get("workspace_root"),
        )
        if definition_uid not in links:
            continue
        consumers_raw.append((obj, _sorted_links(links[definition_uid])))
        slug = synced_slug(obj)
        if slug:
            slug_counts[slug.lower()] = slug_counts.get(slug.lower(), 0) + 1

    consumers: list[dict[str, Any]] = []
    for sdp, links in consumers_raw:
        product, owner, sdp_uid = _product_identity(sdp, catalog, registrations, slug_counts)
        evaluated = _evaluate_sdp(
            sdp,
            catalog,
            workspace["groups"],
            workspace["active_group_ids"],
            workspace["require_disposition"],
            workspace.get("workspace_config"),
            workspace.get("workspace_root"),
        )
        pin = product_hosted_on.pin_for(sdp, definition_uid)
        recorded_version = _text((pin or {}).get("version"))
        recorded_setup = _text((pin or {}).get("setup"))
        valid = product_hosted_on.pin_is_valid(sdp, definition, pin, set(evaluated.get("consumed") or {}))
        if pin is not None and not valid:
            stderr.append(
                f"WARNING {definition_uid}: {product} has an invalid service pin; run draft validate"
            )
        relies = relies_on_rows(
            sdp,
            definition,
            evaluated,
            catalog,
            workspace["groups"],
            workspace["active_group_ids"],
            workspace["require_disposition"],
            workspace_config=workspace.get("workspace_config"),
            workspace_root=workspace.get("workspace_root"),
        )
        consumers.append(
            {
                "product": product,
                "owner": owner,
                "links": links,
                "version": deployment_pattern.display_version(recorded_version) if recorded_version else None,
                "setup": recorded_setup or None,
                "reliesOn": [
                    {
                        "requirementGroup": item["requirementGroup"],
                        "requirementId": item["requirementId"],
                        "appliesToUid": item["appliesToUid"],
                        "droppedIn": item["droppedIn"],
                    }
                    for item in relies
                ],
                "reliesText": _relies_text(relies),
                "sdpUid": sdp_uid,
                "versionPinned": (
                    deployment_pattern.display_version(recorded_version) if recorded_version else "- (follows current)"
                ),
                "setupText": recorded_setup or "-",
                "linkText": "; ".join(links),
            }
        )

    consumers.sort(key=lambda item: (item["product"].casefold(), item["sdpUid"]))
    current = definition.get("definitionVersion")
    payload = {
        "definition": definition_uid,
        "definitionVersion": deployment_pattern.display_version(current) if _text(current) else None,
        "consumers": [
            {
                "product": item["product"],
                "owner": item["owner"],
                "links": item["links"],
                "version": item["version"],
                "setup": item["setup"],
                "reliesOn": item["reliesOn"],
            }
            for item in consumers
        ],
    }
    return {
        "error": "",
        "exit": 0,
        "stderr": stderr,
        "warnings": warnings,
        "payload": payload,
        "rows": consumers,
        "countLine": count_line(len(consumers)),
    }


def count_line(count: int) -> str:
    if count == 1:
        return "1 consuming product"
    return f"{count} consuming products"


def format_table(rows: list[dict[str, Any]]) -> str:
    values = [
        [
            item["product"],
            item["owner"],
            item["linkText"],
            item["versionPinned"],
            item["setupText"],
            item["reliesText"],
        ]
        for item in rows
    ]
    widths = list(MIN_WIDTHS)
    for index, header in enumerate(TABLE_HEADERS):
        widths[index] = max([widths[index], len(header), *[len(row[index]) for row in values]])
    header_line = ""
    for index, header in enumerate(TABLE_HEADERS):
        header_line += header.ljust(widths[index]) if index < len(TABLE_HEADERS) - 1 else header
    lines = [header_line.rstrip()]
    for row in values:
        line = ""
        for index, cell in enumerate(row):
            line += cell.ljust(widths[index]) if index < len(row) - 1 else cell
        lines.append(line.rstrip())
    lines.append(count_line(len(rows)))
    return "\n".join(lines)


def consuming_products_view(result: dict[str, Any]) -> dict[str, Any]:
    rows = result.get("rows") or []
    body = []
    for item in rows:
        body.append(
            "<tr>"
            f"<td>{html.escape(item['product'])}</td>"
            f"<td>{html.escape(item['owner'])}</td>"
            f"<td>{html.escape(item['linkText'])}</td>"
            f"<td>{html.escape(item['versionPinned'])}</td>"
            f"<td>{html.escape(item['setupText'])}</td>"
            f"<td>{html.escape(item['reliesText'])}</td>"
            "</tr>"
        )
    table = (
        '<table class="conn-table consuming-products-table">'
        "<thead><tr>"
        "<th>Product</th><th>Owner</th><th>Link</th><th>Version pinned</th><th>Setup</th><th>Relies on</th>"
        "</tr></thead><tbody>"
        + "".join(body)
        + "</tbody></table>"
        if rows
        else ""
    )
    return {
        "countLine": result.get("countLine") or count_line(0),
        "tableHtml": table,
        "rows": [
            {
                "product": item["product"],
                "owner": item["owner"],
                "link": item["linkText"],
                "versionPinned": item["versionPinned"],
                "setup": item["setupText"],
                "reliesOn": item["reliesText"],
            }
            for item in rows
        ],
    }


def run_impact(uid: str, workspace_root: Path, output_format: str = "table") -> int:
    workspace = load_workspace(workspace_root)
    result = collect_impact(uid, workspace)
    for line in result.get("stderr") or []:
        print(line, file=sys.stderr)
    if result.get("error"):
        print(result["error"], file=sys.stderr)
        return int(result.get("exit") or 1)
    if output_format == "json":
        print(json.dumps(result["payload"], indent=2))
        return 0
    print(format_table(result.get("rows") or []))
    return 0
