#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

TOOLS_ROOT = Path(__file__).resolve().parent
if str(TOOLS_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT))

from domain_layout import (  # noqa: E402
    UNASSIGNED_DOMAIN_ID,
    domain_label_of,
    resolved_domain_name,
    tile_id_for_name,
)


def object_id(obj: dict[str, Any]) -> str:
    return str(obj.get("uid") or obj.get("id") or "").strip()


def object_name(obj: dict[str, Any], fallback: str = "") -> str:
    value = str(obj.get("name") or fallback).strip()
    return value or fallback


def sorted_objects(registry: dict[str, dict[str, Any]], object_type: str) -> list[dict[str, Any]]:
    return sorted(
        (obj for obj in registry.values() if obj.get("type") == object_type and object_id(obj)),
        key=lambda obj: (object_name(obj, object_id(obj)).lower(), object_id(obj)),
    )


def implementation_sort_key(implementation: dict[str, Any], registry: dict[str, dict[str, Any]]) -> tuple[str, str, str, str]:
    ref = str(implementation.get("ref") or "").strip()
    target = registry.get(ref, {})
    return (
        str(target.get("vendor") or "").lower(),
        object_name(target, ref).lower(),
        str(implementation.get("lifecycleStatus") or "").lower(),
        ref,
    )


def _tile_icon_for_capabilities(
    capabilities: list[dict[str, Any]],
    registry: dict[str, dict[str, Any]],
) -> str:
    labelled = []
    legacy_only = []
    for capability in capabilities:
        uid = object_id(capability)
        label = domain_label_of(capability)
        if label and label.get("icon"):
            labelled.append((uid, str(label["icon"])))
        elif not label and str(capability.get("domain") or "").strip():
            domain = registry.get(str(capability.get("domain")).strip()) or {}
            icon = domain.get("icon")
            if isinstance(icon, str) and icon.strip():
                legacy_only.append((uid, icon.strip()))
    if labelled:
        labelled.sort(key=lambda item: item[0])
        return labelled[0][1]
    if legacy_only:
        legacy_only.sort(key=lambda item: item[0])
        return legacy_only[0][1]
    return ""


def build_domain_capability_index(registry: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Build canonical domain-label -> capability -> implementation mappings.

    The source of record is capability.domainLabel, then the legacy domain
    object's name. Tiles group by exact trimmed name. This intentionally does
    not read domain.capabilities.
    """
    grouped: dict[str, list[dict[str, Any]]] = {}
    raw_caps: dict[str, list[dict[str, Any]]] = {}
    for capability in sorted_objects(registry, "capability"):
        capability_uid = object_id(capability)
        name = resolved_domain_name(capability, registry)
        tile_name = name if name else "Unassigned"
        tile_id = tile_id_for_name(tile_name) if name else UNASSIGNED_DOMAIN_ID
        raw_implementations = capability.get("implementations")
        implementations = raw_implementations if isinstance(raw_implementations, list) else []
        implementation_entries = [
            {
                "ref": str(implementation.get("ref") or "").strip(),
                "lifecycleStatus": implementation.get("lifecycleStatus", ""),
                "configuration": implementation.get("configuration", ""),
                "notes": implementation.get("notes", ""),
            }
            for implementation in sorted(
                (item for item in implementations if isinstance(item, dict)),
                key=lambda item: implementation_sort_key(item, registry),
            )
        ]
        grouped.setdefault(tile_id, []).append(
            {
                "id": capability_uid,
                "uid": capability_uid,
                "name": object_name(capability, capability_uid),
                "description": capability.get("description", ""),
                "owner": capability.get("owner", {}),
                "implementationCount": len([item for item in implementation_entries if item.get("ref")]),
                "implementations": implementation_entries,
            }
        )
        raw_caps.setdefault(tile_id, []).append(capability)

    domain_entries: list[dict[str, Any]] = []
    names_by_id: dict[str, str] = {}
    for capability in registry.values():
        if capability.get("type") != "capability":
            continue
        name = resolved_domain_name(capability, registry)
        if name:
            names_by_id[tile_id_for_name(name)] = name
        else:
            names_by_id[UNASSIGNED_DOMAIN_ID] = "Unassigned"

    for tile_id, capabilities in grouped.items():
        if tile_id == UNASSIGNED_DOMAIN_ID and not capabilities:
            continue
        domain_entries.append(
            {
                "id": tile_id,
                "uid": tile_id,
                "name": names_by_id.get(tile_id, tile_id),
                "description": "",
                "icon": _tile_icon_for_capabilities(raw_caps.get(tile_id, []), registry),
                "capabilities": sorted(
                    capabilities,
                    key=lambda capability: (str(capability.get("name") or "").lower(), str(capability.get("id") or "")),
                ),
            }
        )

    domains = sorted(
        domain_entries,
        key=lambda domain: (
            1 if domain.get("id") == UNASSIGNED_DOMAIN_ID else 0,
            str(domain.get("name") or "").lower(),
            str(domain.get("name") or ""),
        ),
    )
    return {
        "version": 1,
        "source": "capability.domainLabel",
        "domains": domains,
    }


def build_requirement_implementation_index(registry: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Build canonical requirement implementation evidence rows."""
    rows: list[dict[str, Any]] = []
    for obj in sorted(registry.values(), key=lambda item: (object_name(item, object_id(item)).lower(), object_id(item))):
        implementations = obj.get("requirementImplementations")
        if not isinstance(implementations, list):
            continue
        for implementation in implementations:
            if not isinstance(implementation, dict):
                continue
            requirement_group = str(implementation.get("requirementGroup") or "").strip()
            requirement_id = str(implementation.get("requirementId") or "").strip()
            implementation_entry = dict(implementation)
            rows.append(
                {
                    "object": object_id(obj),
                    "requirementGroup": requirement_group,
                    "requirementId": requirement_id,
                    "status": implementation.get("status", ""),
                    "evidence": implementation.get("evidence", ""),
                    "notes": implementation.get("notes", ""),
                    "implementation": implementation_entry,
                }
            )
    rows.sort(key=lambda row: (row["requirementGroup"], row["requirementId"], row["object"]))
    return {
        "version": 1,
        "source": "object.requirementImplementations",
        "rows": rows,
    }


# Fields an index consumer needs to find an object and say what it is. The whole object would be
# several times larger -- a real catalog runs to thousands of entries -- and an index is meant to
# be small enough for an agent to load, so this is a projection rather than a dump.
OBJECT_INDEX_FIELDS = ("uid", "name", "type", "catalogStatus", "description", "domain", "domainLabel", "source", "target", "label", "technology", "direction")


def build_object_index(registry: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """A flat, searchable list of catalog objects.

    The relationship indexes above answer "what implements this capability". They cannot answer
    "is there anything called X", which is what a search tool needs, and there was no key in the
    generated index that carried the objects themselves.
    """
    objects = []
    for obj in registry.values():
        if not object_id(obj):
            continue
        objects.append({
            field: obj.get(field)
            for field in OBJECT_INDEX_FIELDS
            if obj.get(field) is not None
        })
    return sorted(objects, key=lambda o: (str(o.get("type") or ""), str(o.get("name") or "")))


def build_catalog_indexes(registry: dict[str, dict[str, Any]]) -> dict[str, Any]:
    try:
        from catalog_indexes import build_domain_capability_index as build_raw_index
    except ImportError:
        from framework.tools.catalog_indexes import build_domain_capability_index as build_raw_index

    raw_idx = build_raw_index(registry)
    return {
        "objects": build_object_index(registry),
        "domainCapability": build_domain_capability_index(registry),
        "requirementImplementations": build_requirement_implementation_index(registry),
        "domainCapabilities": raw_idx["domainCapabilities"],
        "capabilityDomain": raw_idx["capabilityDomain"],
        "unassignedCapabilities": raw_idx["unassignedCapabilities"],
    }
