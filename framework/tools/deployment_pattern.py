#!/usr/bin/env python3
"""Cloud-neutral deployment patterns, named setups, and definition versions.

A service definition may embed a deploymentPattern, named setups with
requirementImplementations, a definitionVersion, and a changelog. This module
validates those fields, computes effective setup satisfactions, and renders the
definition page and pattern diagrams.
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

DEFINITION_TYPES = {"runtime_service", "data_store_service", "network_service", "host"}
PATTERN_FIELD_TYPES = DEFINITION_TYPES | {"ai_gateway"}
HOST_KINDS = {"virtual_machine", "container", "managed_service", "bare_metal", "serverless"}
ZONE_TIERS = {"frontend", "application", "data"}
INTERACTION_DIRECTIONS = {"outbound", "inbound"}
LISTENER_PROTOCOLS = {
    "REST", "gRPC", "GraphQL", "WebSocket", "AMQP", "SMTP", "SQL", "Redis",
    "Kafka", "SQS", "SNS", "S3", "DynamoDB", "HTTP", "HTTPS", "TCP", "UDP", "other",
}
SETUP_QUALITIES = {"availability", "scalability", "recoverability"}
SETUP_STATUSES = {"satisfied", "not-applicable", "not-compliant"}
EVIDENCE_MECHANISMS = {
    "technologyComponent",
    "technologyComponentConfiguration",
    "deploymentConfiguration",
    "relationship",
    "internalComponent",
    "decisionRecord",
    "field",
}
CHANGE_LEVELS = {"patch", "minor", "major"}
SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

PATTERN_KEYS = {
    "hostKind",
    "networkZones",
    "serviceGroups",
    "externalInteractions",
    "patternVariants",
}
ZONE_KEYS = {"id", "name", "tier", "description"}
GROUP_KEYS = {"name", "scalingUnit", "members"}
MEMBER_KEYS = {"ref", "role", "networkZone", "configuration"}
ADDED_MEMBER_KEYS = MEMBER_KEYS | {"serviceGroup"}
INTERACTION_KEYS = {"targetCapability", "targetSystem", "protocol", "purpose", "direction"}
VARIANT_KEYS = {
    "setup",
    "addsMembers",
    "removesMembers",
    "addsZones",
    "removesZones",
    "addsExternalInteractions",
    "removesExternalInteractions",
}
REMOVE_MEMBER_KEYS = {"ref", "serviceGroup", "role"}
REMOVE_INTERACTION_KEYS = {"targetCapability", "targetSystem", "protocol"}
SETUP_KEYS = {
    "id",
    "name",
    "description",
    "addressesQualities",
    "addsInternalComponents",
    "addsExternalInteractions",
    "addsNotes",
    "notes",
    "requirementImplementations",
}
CHANGELOG_KEYS = {
    "version",
    "date",
    "change",
    "summary",
    "setups",
    "requirementImplementations",
    "deploymentPattern",
}
EXEMPTED_REQUIREMENT_IDS = {
    "runtime-substrate",
    "C1.data-classification",
    "PR.DS.data-classification",
}
AVAILABILITY_IDS = {"availability", "ha-replication-mechanism", "resilience-model"}
FAILURE_DOMAIN_IDS = {"failure-domain"}
CONCRETE_PLACEMENT_KEYS = {
    "deploymentTarget",
    "host",
    "server",
    "cloud",
    "region",
    "environment",
    "networkPlacement",
}


def is_blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    return False


def non_empty(value: Any) -> bool:
    return not is_blank(value) and value != [] and value != {}


def object_name(catalog: dict[str, dict[str, Any]], uid: Any, fallback: str | None = None) -> str:
    target = catalog.get(str(uid) if uid is not None else "")
    if isinstance(target, dict) and non_empty(target.get("name")):
        return str(target["name"])
    if fallback:
        return fallback
    return str(uid or "")


def parse_semver(value: Any) -> tuple[int, int, int] | None:
    if not isinstance(value, str):
        return None
    match = SEMVER_RE.match(value.strip())
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def display_version(value: Any) -> str:
    parsed = parse_semver(value)
    if not parsed:
        return str(value or "").lstrip("v")
    return f"{parsed[0]}.{parsed[1]}.{parsed[2]}"


def changelog_date_text(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value or "")


DEFAULT_DEFINITION_FOLDER_NAMES = ("shared-services",)


def configured_definition_folders(workspace_config: dict[str, Any] | None) -> tuple[list[str], bool]:
    """Return configured definition folders and whether workspace paths named them."""
    paths = (workspace_config or {}).get("paths")
    if not isinstance(paths, dict):
        return [], False
    explicit = paths.get("serviceDefinitionsFolder")
    if isinstance(explicit, str) and explicit.strip():
        return [explicit.strip().strip("/")], True
    folders = paths.get("catalogFolders")
    if isinstance(folders, list):
        named = [
            str(folder).strip().strip("/")
            for folder in folders
            if str(folder).strip().strip("/").split("/")[-1] == "shared-services"
        ]
        return named, True
    return [], False


def path_in_folder(path: Path, folder: str, workspace_root: Path | None) -> bool:
    parts = Path(folder).parts
    if not parts:
        return False
    source = Path(path)
    if workspace_root is None:
        if source.is_absolute():
            return False
        rel = source.parts
        return rel[: len(parts)] == parts or (rel[:1] == ("catalog",) and rel[1 : 1 + len(parts)] == parts)
    try:
        resolved = source if source.is_absolute() else (Path(workspace_root) / source)
        rel = resolved.resolve().relative_to(Path(workspace_root).resolve()).parts
    except ValueError:
        return False
    return rel[: len(parts)] == parts or (rel[:1] == ("catalog",) and rel[1 : 1 + len(parts)] == parts)


def effective_service_role(
    obj: dict[str, Any],
    path: Path | None,
    workspace_config: dict[str, Any] | None,
    workspace_root: Path | None,
    service_role_fn: Any = None,
) -> str:
    """Return definition or instance for pattern, setup, and version fields.

    Declared serviceRole wins. Otherwise workspace paths decide, then the
    default shared-services folder. catalog/service-definitions counts only
    when paths.serviceDefinitionsFolder names it.
    """
    del service_role_fn
    declared = obj.get("serviceRole")
    if declared in ("definition", "instance"):
        return str(declared)
    if path is None:
        path = object_source_path(obj)
    if path is None:
        return "instance"
    folders, configured = configured_definition_folders(workspace_config)
    if configured:
        for folder in folders:
            if path_in_folder(Path(path), folder, workspace_root):
                return "definition"
        return "instance"
    for name in DEFAULT_DEFINITION_FOLDER_NAMES:
        if path_in_folder(Path(path), f"catalog/{name}", workspace_root) or path_in_folder(Path(path), name, workspace_root):
            return "definition"
    return "instance"


def carries_deployment_pattern(obj: dict[str, Any]) -> bool:
    return "deploymentPattern" in obj and obj.get("deploymentPattern") is not None


def object_source_path(obj: dict[str, Any]) -> Path | None:
    source = obj.get("_source")
    if not source:
        return None
    return Path(str(source))


def resolved_service_role(
    obj: dict[str, Any],
    *,
    role: str | None = None,
    path: Path | None = None,
    workspace_config: dict[str, Any] | None = None,
    workspace_root: Path | None = None,
    service_role_fn: Any = None,
) -> str:
    if role in ("definition", "instance"):
        return str(role)
    return effective_service_role(obj, path or object_source_path(obj), workspace_config, workspace_root, service_role_fn)


def is_definition_object(
    obj: dict[str, Any],
    *,
    path: Path | None = None,
    workspace_config: dict[str, Any] | None = None,
    workspace_root: Path | None = None,
    service_role_fn: Any = None,
) -> bool:
    return obj.get("type") in DEFINITION_TYPES and resolved_service_role(
        obj,
        path=path,
        workspace_config=workspace_config,
        workspace_root=workspace_root,
        service_role_fn=service_role_fn,
    ) == "definition"


def current_setups(
    obj: dict[str, Any],
    *,
    role: str | None = None,
    path: Path | None = None,
    workspace_config: dict[str, Any] | None = None,
    workspace_root: Path | None = None,
    service_role_fn: Any = None,
) -> list[dict[str, Any]]:
    setups = obj.get("setups")
    if isinstance(setups, list):
        return [entry for entry in setups if isinstance(entry, dict)]
    if resolved_service_role(
        obj,
        role=role,
        path=path,
        workspace_config=workspace_config,
        workspace_root=workspace_root,
        service_role_fn=service_role_fn,
    ) != "definition":
        return []
    legacy = obj.get("deploymentConfigurations")
    if isinstance(legacy, list):
        return [entry for entry in legacy if isinstance(entry, dict)]
    return []


def requirement_exempted(obj: dict[str, Any], group_id: str, requirement_id: str) -> bool:
    # D4 exempts the requirement itself, including when a child group inherits it.
    del group_id
    return carries_deployment_pattern(obj) and str(requirement_id) in EXEMPTED_REQUIREMENT_IDS


def group_label(group: dict[str, Any]) -> str:
    name = re.sub(r"\s+RequirementGroup$", "", str(group.get("name") or "")).strip()
    authority = group.get("authority")
    short = ""
    if isinstance(authority, dict):
        short = str(authority.get("shortName") or "").strip()
    if short:
        return f"{short} {name}".strip()
    return name or str(group.get("uid") or "")


def requirement_row_label(group: dict[str, Any], requirement: dict[str, Any] | None, requirement_id: str) -> str:
    description = ""
    if isinstance(requirement, dict):
        description = str(requirement.get("description") or "").strip()
    label = f"{group_label(group)} / {requirement_id}"
    if description:
        return f"{label}: {description}"
    return label


def _unknown_keys(node: dict[str, Any], allowed: set[str]) -> list[str]:
    return sorted(str(key) for key in node if str(key) not in allowed)


def _internal_index(obj: dict[str, Any]) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for entry in obj.get("internalComponents") or []:
        if isinstance(entry, dict) and non_empty(entry.get("ref")) and str(entry["ref"]) not in index:
            index[str(entry["ref"])] = entry
    return index


def _effective_role(member: dict[str, Any], internals: dict[str, dict[str, Any]]) -> str:
    if non_empty(member.get("role")):
        return str(member["role"]).strip()
    inherited = internals.get(str(member.get("ref") or ""), {})
    if non_empty(inherited.get("role")):
        return str(inherited["role"]).strip()
    return ""


def _effective_configuration(member: dict[str, Any], internals: dict[str, dict[str, Any]]) -> str:
    if non_empty(member.get("configuration")):
        return str(member["configuration"]).strip()
    inherited = internals.get(str(member.get("ref") or ""), {})
    if non_empty(inherited.get("configuration")):
        return str(inherited["configuration"]).strip()
    return ""


def _component_configurations(catalog: dict[str, dict[str, Any]], ref: str) -> set[str]:
    target = catalog.get(ref) or {}
    ids: set[str] = set()
    for configuration in target.get("configurations") or []:
        if isinstance(configuration, dict) and non_empty(configuration.get("id")):
            ids.add(str(configuration["id"]))
    return ids


def _interaction_direction(entry: dict[str, Any]) -> str:
    direction = entry.get("direction")
    if direction in INTERACTION_DIRECTIONS:
        return str(direction)
    return "outbound"


def _interaction_target(entry: dict[str, Any]) -> tuple[str, str] | None:
    has_cap = non_empty(entry.get("targetCapability"))
    has_sys = non_empty(entry.get("targetSystem"))
    if has_cap == has_sys:
        return None
    if has_cap:
        return "targetCapability", str(entry["targetCapability"])
    return "targetSystem", str(entry["targetSystem"])


def apply_pattern_variant(
    pattern: dict[str, Any],
    variant: dict[str, Any] | None,
    internals: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Apply one variant: removals first, then additions."""
    result = {
        "hostKind": pattern.get("hostKind"),
        "networkZones": [dict(zone) for zone in (pattern.get("networkZones") or []) if isinstance(zone, dict)],
        "serviceGroups": [],
        "externalInteractions": [
            dict(item) for item in (pattern.get("externalInteractions") or []) if isinstance(item, dict)
        ],
    }
    for group in pattern.get("serviceGroups") or []:
        if not isinstance(group, dict):
            continue
        copied = dict(group)
        copied["members"] = [dict(member) for member in (group.get("members") or []) if isinstance(member, dict)]
        result["serviceGroups"].append(copied)
    if not isinstance(variant, dict):
        return result

    for removal in variant.get("removesMembers") or []:
        if isinstance(removal, str):
            for group in result["serviceGroups"]:
                group["members"] = [member for member in group["members"] if str(member.get("ref")) != removal]
        elif isinstance(removal, dict) and non_empty(removal.get("ref")):
            for group in result["serviceGroups"]:
                group["members"] = [
                    member
                    for member in group["members"]
                    if not _member_matches_removal(member, removal, group.get("name"), internals)
                ]

    removed_zones = {str(zone_id) for zone_id in (variant.get("removesZones") or []) if non_empty(zone_id)}
    if removed_zones:
        result["networkZones"] = [zone for zone in result["networkZones"] if str(zone.get("id")) not in removed_zones]
        for group in result["serviceGroups"]:
            for member in group["members"]:
                if str(member.get("networkZone") or "") in removed_zones:
                    member.pop("networkZone", None)

    for removal in variant.get("removesExternalInteractions") or []:
        if not isinstance(removal, dict):
            continue
        target = _interaction_target(removal)
        protocol = str(removal.get("protocol") or "")
        if not target or not protocol:
            continue
        result["externalInteractions"] = [
            item
            for item in result["externalInteractions"]
            if not (_interaction_target(item) == target and str(item.get("protocol") or "") == protocol)
        ]

    for zone in variant.get("addsZones") or []:
        if isinstance(zone, dict):
            result["networkZones"].append(dict(zone))

    groups_by_name = {str(group.get("name")): group for group in result["serviceGroups"]}
    for member in variant.get("addsMembers") or []:
        if not isinstance(member, dict):
            continue
        group_name = str(member.get("serviceGroup") or "")
        group = groups_by_name.get(group_name)
        if group is None:
            continue
        added = {key: member[key] for key in MEMBER_KEYS if key in member}
        group["members"].append(added)

    for interaction in variant.get("addsExternalInteractions") or []:
        if isinstance(interaction, dict):
            result["externalInteractions"].append(dict(interaction))
    return result


def _member_matches_removal(
    member: dict[str, Any],
    removal: dict[str, Any],
    group_name: Any,
    internals: dict[str, dict[str, Any]] | None = None,
) -> bool:
    if str(member.get("ref")) != str(removal.get("ref")):
        return False
    if non_empty(removal.get("serviceGroup")) and str(group_name) != str(removal["serviceGroup"]):
        return False
    if non_empty(removal.get("role")):
        effective = _effective_role(member, internals or {})
        if effective != str(removal["role"]):
            return False
    return True


def _validate_member(
    member: Any,
    context: str,
    obj: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    zone_ids: set[str],
    failures: list[str],
    *,
    require_group: bool = False,
    group_names: set[str] | None = None,
) -> dict[str, Any] | None:
    if not isinstance(member, dict):
        failures.append(f"{context}: member must be a mapping")
        return None
    allowed = ADDED_MEMBER_KEYS if require_group else MEMBER_KEYS
    unknown = _unknown_keys(member, allowed)
    for key in unknown:
        failures.append(f"{context}: unknown key {key}")
    if is_blank(member.get("ref")):
        failures.append(f"{context}: missing required field ref")
        return None
    ref = str(member["ref"])
    internals = _internal_index(obj)
    if ref not in internals:
        failures.append(f"{context}: member {ref} is not listed in internalComponents")
    if "role" in member and is_blank(member.get("role")):
        failures.append(f"{context}: empty required string role")
    if non_empty(member.get("networkZone")) and str(member["networkZone"]) not in zone_ids:
        failures.append(f"{context}: networkZone {member['networkZone']} does not exist")
    if "networkZone" in member and is_blank(member.get("networkZone")):
        failures.append(f"{context}: empty required string networkZone")
    configuration = member.get("configuration")
    if "configuration" in member and is_blank(configuration):
        failures.append(f"{context}: empty required string configuration")
    elif non_empty(configuration):
        known = _component_configurations(catalog, ref)
        if str(configuration) not in known:
            failures.append(f"{context}: unknown configuration {configuration}")
    if require_group:
        if is_blank(member.get("serviceGroup")):
            failures.append(f"{context}: missing required field serviceGroup")
        elif group_names is not None and str(member["serviceGroup"]) not in group_names:
            failures.append(f"{context}: serviceGroup {member['serviceGroup']} does not exist")
    return member


def _validate_interaction(
    interaction: Any,
    context: str,
    catalog: dict[str, dict[str, Any]],
    failures: list[str],
    *,
    removal: bool = False,
) -> None:
    if not isinstance(interaction, dict):
        failures.append(f"{context}: external interaction must be a mapping")
        return
    allowed = REMOVE_INTERACTION_KEYS if removal else INTERACTION_KEYS
    for key in _unknown_keys(interaction, allowed):
        failures.append(f"{context}: unknown key {key}")
    target = _interaction_target(interaction)
    if target is None:
        failures.append(f"{context}: external interaction needs exactly one of targetCapability or targetSystem")
        return
    kind, uid = target
    found = catalog.get(uid)
    if kind == "targetCapability":
        if not found or found.get("type") != "capability":
            failures.append(f"{context}: targetCapability {uid} must name a catalog capability")
    else:
        if not found or found.get("type") != "system":
            failures.append(f"{context}: targetSystem {uid} must name a catalog system")
    if is_blank(interaction.get("protocol")):
        failures.append(f"{context}: missing required field protocol")
    elif str(interaction["protocol"]) not in LISTENER_PROTOCOLS:
        failures.append(f"{context}: unsupported protocol {interaction['protocol']}")
    if not removal:
        if is_blank(interaction.get("purpose")):
            failures.append(f"{context}: missing required field purpose")
        if "direction" in interaction and interaction.get("direction") not in INTERACTION_DIRECTIONS:
            failures.append(f"{context}: direction must be outbound or inbound")


def _duplicate_members(
    groups: list[dict[str, Any]],
    internals: dict[str, dict[str, Any]],
    context: str,
    failures: list[str],
) -> None:
    for group in groups:
        seen: set[tuple[str, str, str, str]] = set()
        for member in group.get("members") or []:
            if not isinstance(member, dict) or is_blank(member.get("ref")):
                continue
            key = (
                str(member["ref"]),
                _effective_role(member, internals),
                str(member.get("networkZone") or ""),
                _effective_configuration(member, internals),
            )
            if key in seen:
                failures.append(
                    f"{context}: duplicate member {key[0]} in group {group.get('name')} "
                    f"with the same role, zone and configuration"
                )
            seen.add(key)


def _duplicate_interactions(interactions: list[dict[str, Any]], context: str, failures: list[str]) -> None:
    seen: set[tuple[str, str, str, str]] = set()
    for item in interactions:
        target = _interaction_target(item)
        if not target:
            continue
        key = (target[0], target[1], str(item.get("protocol") or ""), str(item.get("purpose") or ""), _interaction_direction(item))
        compact = (key[0], key[1], key[2], key[3] + "|" + key[4])
        if compact in seen:
            failures.append(f"{context}: duplicate external interaction {target[1]} {item.get('protocol')}")
        seen.add(compact)


def validate_deployment_pattern(
    obj: dict[str, Any],
    path: Path,
    catalog: dict[str, dict[str, Any]],
    setup_ids: set[str],
    failures: list[str],
) -> bool:
    """Validate deploymentPattern. Return True when the base pattern has no errors."""
    if not carries_deployment_pattern(obj):
        return True
    pattern = obj.get("deploymentPattern")
    context = f"{path}: deploymentPattern"
    start = len(failures)
    if not isinstance(pattern, dict):
        failures.append(f"{context}: Change field 'deploymentPattern' to a mapping")
        return False
    for key in _unknown_keys(pattern, PATTERN_KEYS | CONCRETE_PLACEMENT_KEYS):
        failures.append(f"{context}: unknown key {key}")
    for key in sorted(CONCRETE_PLACEMENT_KEYS & set(pattern)):
        failures.append(f"{context}: unknown key {key}")
    if "hostKind" in pattern:
        if is_blank(pattern.get("hostKind")):
            failures.append(f"{context}: empty required string hostKind")
        elif str(pattern["hostKind"]) not in HOST_KINDS:
            failures.append(f"{context}: hostKind must be one of {sorted(HOST_KINDS)}")

    zone_ids: list[str] = []
    zones = pattern.get("networkZones", [])
    if zones is None:
        zones = []
    if not isinstance(zones, list):
        failures.append(f"{context}: networkZones must be a list")
        zones = []
    for index, zone in enumerate(zones):
        zctx = f"{context}.networkZones[{index}]"
        if not isinstance(zone, dict):
            failures.append(f"{zctx}: zone must be a mapping")
            continue
        for key in _unknown_keys(zone, ZONE_KEYS):
            failures.append(f"{zctx}: unknown key {key}")
        if is_blank(zone.get("id")):
            failures.append(f"{zctx}: missing required field id")
        elif str(zone["id"]) in zone_ids:
            failures.append(f"{context}: duplicate zone id {zone['id']}")
        else:
            zone_ids.append(str(zone["id"]))
        if is_blank(zone.get("name")):
            failures.append(f"{zctx}: missing required field name")
        if "tier" in zone and zone.get("tier") not in ZONE_TIERS:
            failures.append(f"{zctx}: tier must be frontend, application or data")
        if "description" in zone and is_blank(zone.get("description")):
            failures.append(f"{zctx}: empty required string description")

    group_names: list[str] = []
    groups = pattern.get("serviceGroups", [])
    if groups is None:
        groups = []
    if not isinstance(groups, list):
        failures.append(f"{context}: serviceGroups must be a list")
        groups = []
    internals = _internal_index(obj)
    zone_id_set = set(zone_ids)
    for index, group in enumerate(groups):
        gctx = f"{context}.serviceGroups[{index}]"
        if not isinstance(group, dict):
            failures.append(f"{gctx}: service group must be a mapping")
            continue
        for key in _unknown_keys(group, GROUP_KEYS):
            failures.append(f"{gctx}: unknown key {key}")
        if is_blank(group.get("name")):
            failures.append(f"{gctx}: missing required field name")
        elif str(group["name"]) in group_names:
            failures.append(f"{context}: duplicate group name {group['name']}")
        else:
            group_names.append(str(group["name"]))
        if "scalingUnit" in group and is_blank(group.get("scalingUnit")):
            failures.append(f"{gctx}: empty required string scalingUnit")
        members = group.get("members", [])
        if members is None:
            members = []
        if not isinstance(members, list):
            failures.append(f"{gctx}: members must be a list")
            continue
        for member_index, member in enumerate(members):
            _validate_member(member, f"{gctx}.members[{member_index}]", obj, catalog, zone_id_set, failures)
    _duplicate_members([group for group in groups if isinstance(group, dict)], internals, context, failures)

    interactions = pattern.get("externalInteractions", [])
    if interactions is None:
        interactions = []
    if not isinstance(interactions, list):
        failures.append(f"{context}: externalInteractions must be a list")
        interactions = []
    for index, interaction in enumerate(interactions):
        _validate_interaction(interaction, f"{context}.externalInteractions[{index}]", catalog, failures)
    _duplicate_interactions([item for item in interactions if isinstance(item, dict)], context, failures)

    variants = pattern.get("patternVariants", [])
    if variants is None:
        variants = []
    if not isinstance(variants, list):
        failures.append(f"{context}: patternVariants must be a list")
        variants = []
    seen_setups: set[str] = set()
    base_failures = [item for item in failures[start:] if ".patternVariants" not in item]
    for index, variant in enumerate(variants):
        vctx = f"{context}.patternVariants[{index}]"
        variant_start = len(failures)
        if not isinstance(variant, dict):
            failures.append(f"{vctx}: variant must be a mapping")
            continue
        for key in _unknown_keys(variant, VARIANT_KEYS):
            failures.append(f"{vctx}: unknown key {key}")
        setup_id = variant.get("setup")
        if is_blank(setup_id):
            failures.append(f"{vctx}: missing required field setup")
        else:
            setup_text = str(setup_id)
            if setup_text in seen_setups:
                failures.append(f"{vctx}: two variants for setup {setup_text}")
            seen_setups.add(setup_text)
            if setup_text not in setup_ids:
                failures.append(f"{path}: ERROR patternVariants: unknown setup {setup_text}")
        applied_base = {
            "hostKind": pattern.get("hostKind"),
            "networkZones": [dict(zone) for zone in zones if isinstance(zone, dict)],
            "serviceGroups": [],
            "externalInteractions": [dict(item) for item in interactions if isinstance(item, dict)],
        }
        for group in groups:
            if isinstance(group, dict):
                copied = dict(group)
                copied["members"] = [dict(member) for member in (group.get("members") or []) if isinstance(member, dict)]
                applied_base["serviceGroups"].append(copied)

        remaining_zones = set(zone_ids)
        for zone_id in variant.get("removesZones") or []:
            if str(zone_id) not in remaining_zones:
                failures.append(f"{vctx}: removesZones matches nothing for {zone_id}")
            remaining_zones.discard(str(zone_id))
        added_zone_ids: list[str] = []
        for zone_index, zone in enumerate(variant.get("addsZones") or []):
            zctx = f"{vctx}.addsZones[{zone_index}]"
            if not isinstance(zone, dict):
                failures.append(f"{zctx}: zone must be a mapping")
                continue
            for key in _unknown_keys(zone, ZONE_KEYS):
                failures.append(f"{zctx}: unknown key {key}")
            if is_blank(zone.get("id")) or is_blank(zone.get("name")):
                failures.append(f"{zctx}: missing required field id or name")
                continue
            zone_id = str(zone["id"])
            if zone_id in remaining_zones or zone_id in added_zone_ids:
                failures.append(f"{vctx}: addsZones id {zone_id} already exists")
            added_zone_ids.append(zone_id)
        final_zones = remaining_zones | set(added_zone_ids)

        working_groups = applied_base["serviceGroups"]
        for removal in variant.get("removesMembers") or []:
            matched = False
            if isinstance(removal, str):
                for group in working_groups:
                    before = len(group["members"])
                    group["members"] = [member for member in group["members"] if str(member.get("ref")) != removal]
                    matched = matched or len(group["members"]) != before
            elif isinstance(removal, dict):
                for key in _unknown_keys(removal, REMOVE_MEMBER_KEYS):
                    failures.append(f"{vctx}: unknown key {key}")
                for group in working_groups:
                    kept = []
                    for member in group["members"]:
                        if _member_matches_removal(member, removal, group.get("name"), internals):
                            matched = True
                        else:
                            kept.append(member)
                    group["members"] = kept
            else:
                failures.append(f"{vctx}: removesMembers entry must be a uid or mapping")
            if not matched:
                failures.append(f"{vctx}: removesMembers matches nothing")

        remaining_interactions = list(applied_base["externalInteractions"])
        for removal in variant.get("removesExternalInteractions") or []:
            _validate_interaction(removal, f"{vctx}.removesExternalInteractions", catalog, failures, removal=True)
            target = _interaction_target(removal) if isinstance(removal, dict) else None
            protocol = str(removal.get("protocol") or "") if isinstance(removal, dict) else ""
            kept = []
            matched = False
            for item in remaining_interactions:
                if target and _interaction_target(item) == target and str(item.get("protocol") or "") == protocol:
                    matched = True
                else:
                    kept.append(item)
            remaining_interactions = kept
            if not matched:
                failures.append(f"{vctx}: removesExternalInteractions matches nothing")

        group_name_set = {str(group.get("name")) for group in working_groups}
        for member_index, member in enumerate(variant.get("addsMembers") or []):
            _validate_member(
                member,
                f"{vctx}.addsMembers[{member_index}]",
                obj,
                catalog,
                final_zones,
                failures,
                require_group=True,
                group_names=group_name_set,
            )
            if isinstance(member, dict) and non_empty(member.get("serviceGroup")):
                for group in working_groups:
                    if str(group.get("name")) == str(member["serviceGroup"]):
                        group["members"].append({key: member[key] for key in MEMBER_KEYS if key in member})
        _duplicate_members(working_groups, internals, vctx, failures)

        for interaction_index, interaction in enumerate(variant.get("addsExternalInteractions") or []):
            _validate_interaction(
                interaction,
                f"{vctx}.addsExternalInteractions[{interaction_index}]",
                catalog,
                failures,
            )
            if isinstance(interaction, dict):
                remaining_interactions.append(interaction)
        _duplicate_interactions(remaining_interactions, vctx, failures)
        _ = variant_start
    return not base_failures


def _find_requirement(group: dict[str, Any], requirement_id: str, groups: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    seen: set[str] = set()
    current = group
    while isinstance(current, dict):
        uid = str(current.get("uid") or "")
        if uid in seen:
            break
        seen.add(uid)
        for requirement in current.get("requirements") or []:
            if isinstance(requirement, dict) and requirement.get("id") == requirement_id:
                return requirement
        parent = current.get("inherits")
        parent_ids = parent if isinstance(parent, list) else ([parent] if parent else [])
        current = None
        for parent_id in parent_ids:
            current = groups.get(str(parent_id))
            if current:
                break
    return None


def _validate_module():
    import validate
    return validate


def _requirement_applies(requirement: dict[str, Any], obj: dict[str, Any]) -> bool:
    return bool(_validate_module().requirement_applies_to_object(requirement, obj))


def _group_applies(group: dict[str, Any], obj: dict[str, Any]) -> bool:
    applies = group.get("appliesTo") or []
    if not isinstance(applies, list) or obj.get("type") not in applies:
        return False
    qualifiers = group.get("appliesToQualifiers") or {}
    if isinstance(qualifiers, dict):
        for key, expected in qualifiers.items():
            if obj.get(key) != expected:
                return False
    return True


def workspace_group_is_active(
    group: dict[str, Any],
    group_id: str,
    obj: dict[str, Any],
    active_group_ids: set[str],
    require_disposition: bool,
) -> bool:
    if group.get("activation") != "workspace":
        return True
    declared = obj.get("requirementGroups") or []
    declared_ids = {str(item) for item in declared} if isinstance(declared, list) else set()
    if group_id in declared_ids:
        return True
    if group_id in active_group_ids and (require_disposition or True):
        # Setups contract: a workspace group applies when listed in activeRequirementGroups.
        return group_id in active_group_ids
    return False


def requirement_applicable_to_definition(
    obj: dict[str, Any],
    group_id: str,
    requirement_id: str,
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
) -> tuple[bool, dict[str, Any] | None, dict[str, Any] | None, str]:
    group = groups.get(str(group_id))
    if not group:
        return False, None, None, "unknown-group"
    requirement = _find_requirement(group, str(requirement_id), groups)
    if not requirement:
        return False, group, None, "unknown-requirement"
    if not _group_applies(group, obj) or not _requirement_applies(requirement, obj):
        return False, group, requirement, "not-applicable"
    if group.get("activation") == "workspace" and str(group_id) not in active_group_ids:
        declared = obj.get("requirementGroups") or []
        declared_ids = {str(item) for item in declared} if isinstance(declared, list) else set()
        if str(group_id) not in declared_ids:
            return False, group, requirement, "not-applicable"
    if group.get("activation") == "always" or str(group_id) in active_group_ids or (
        isinstance(obj.get("requirementGroups"), list) and str(group_id) in {str(item) for item in obj.get("requirementGroups")}
    ):
        if requirement_exempted(obj, group_id, requirement_id):
            return False, group, requirement, "not-applicable"
        return True, group, requirement, ""
    if require_disposition:
        return False, group, requirement, "not-applicable"
    return False, group, requirement, "not-applicable"


def _evidence_present(entry: dict[str, Any]) -> bool:
    return any(non_empty(entry.get(field)) for field in ("mechanism", "ref", "key", "notes"))


def validate_requirement_entry(
    entry: Any,
    *,
    setup_id: str | None,
    obj: dict[str, Any],
    path: Path,
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
    failures: list[str],
    stored_earlier: bool = False,
    seen: set[tuple[str, str]] | None = None,
) -> None:
    prefix = f"setup {setup_id}" if setup_id else "definition"
    context = f"{path}: {prefix} requirementImplementations"
    if not isinstance(entry, dict):
        failures.append(f"{context}: entry must be a mapping")
        return
    group_id = entry.get("requirementGroup")
    requirement_id = entry.get("requirementId")
    status = entry.get("status")
    if is_blank(group_id) or is_blank(requirement_id) or is_blank(status):
        failures.append(f"{context}: requirementGroup, requirementId and status are required")
        return
    group_id = str(group_id)
    requirement_id = str(requirement_id)
    if seen is not None:
        key = (group_id, requirement_id)
        if key in seen:
            failures.append(f"{path}: ERROR {prefix}: duplicate requirement {requirement_id}")
        seen.add(key)
    if status not in SETUP_STATUSES:
        failures.append(f"{path}: ERROR {prefix}: invalid status {status}")
    mechanism = entry.get("mechanism")
    if non_empty(mechanism) and str(mechanism) not in EVIDENCE_MECHANISMS:
        failures.append(f"{path}: ERROR {prefix}: invalid mechanism {mechanism}")
    if "criteria" in entry and entry.get("criteria") is not None and not isinstance(entry.get("criteria"), dict):
        failures.append(f"{path}: ERROR {prefix}: criteria must be a mapping")
    if non_empty(entry.get("ref")) and str(entry["ref"]) not in catalog:
        failures.append(f"{path}: ERROR {prefix}: unknown ref {entry['ref']}")
    applicable, group, requirement, reason = requirement_applicable_to_definition(
        obj, group_id, requirement_id, groups, active_group_ids, require_disposition
    )
    if stored_earlier:
        if group is None and reason == "unknown-group":
            return
        if requirement is None and reason == "unknown-requirement":
            return
    else:
        if reason == "unknown-group":
            failures.append(f"{path}: ERROR {prefix}: unknown requirement group {group_id}")
            return
        if reason == "unknown-requirement":
            failures.append(f"{path}: ERROR {prefix}: unknown requirement {requirement_id} in {group_id}")
            return
        if requirement_exempted(obj, group_id, requirement_id):
            failures.append(
                f"{path}: ERROR requirement {requirement_id} is not applicable to a definition carrying deploymentPattern"
            )
        elif not applicable:
            failures.append(
                f"{path}: ERROR {prefix}: requirement {requirement_id} in {group_id} is not applicable"
            )
    if status == "not-applicable" and isinstance(requirement, dict) and requirement.get("naAllowed") is not True:
        failures.append(f"{path}: ERROR {prefix}: not-applicable is not allowed for {requirement_id}")
    if status == "satisfied" and not _evidence_present(entry):
        failures.append(f"{path}: ERROR {prefix}: satisfied requirement {requirement_id} must carry evidence")


def validate_setups_and_legacy(
    obj: dict[str, Any],
    path: Path,
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
    failures: list[str],
    warnings: list[str],
    *,
    is_definition: bool,
) -> set[str]:
    setup_ids: set[str] = set()
    has_setups = "setups" in obj and obj.get("setups") is not None
    has_legacy = isinstance(obj.get("deploymentConfigurations"), list) and bool(obj.get("deploymentConfigurations"))
    if has_setups and not is_definition:
        failures.append(f"{path}: ERROR setups is allowed only on a service definition")
    if has_setups and has_legacy and is_definition:
        failures.append(f"{path}: ERROR definition has both setups and deploymentConfigurations")
    if is_definition and has_legacy:
        warnings.append(
            f"{path}: WARNING deprecated field deploymentConfigurations on {obj.get('uid')}: use setups"
        )
        for index, entry in enumerate(obj.get("deploymentConfigurations") or []):
            if isinstance(entry, dict) and "requirementImplementations" in entry:
                failures.append(
                    f"{path}: ERROR deploymentConfigurations[{index}] contains requirementImplementations; move the entry to setups"
                )
    setups = obj.get("setups") if has_setups else (obj.get("deploymentConfigurations") if is_definition and has_legacy else None)
    if setups is None:
        return setup_ids
    if not isinstance(setups, list):
        failures.append(f"{path}: ERROR setups must be a list")
        return setup_ids
    for index, setup in enumerate(setups):
        context = f"{path}: setups[{index}]"
        if not isinstance(setup, dict):
            failures.append(f"{context}: setup must be a mapping")
            continue
        if has_setups:
            for key in _unknown_keys(setup, SETUP_KEYS):
                failures.append(f"{context}: unknown key {key}")
        setup_id = setup.get("id")
        if is_blank(setup_id) or is_blank(setup.get("name")) or is_blank(setup.get("description")):
            failures.append(f"{context}: setup requires id, name and description")
            continue
        setup_id = str(setup_id)
        if setup_id in setup_ids:
            failures.append(f"{path}: ERROR duplicate setup id {setup_id}")
        setup_ids.add(setup_id)
        qualities = setup.get("addressesQualities")
        if qualities is not None:
            if not isinstance(qualities, list):
                failures.append(f"{context}: addressesQualities must be a list")
            else:
                invalid = [quality for quality in qualities if quality not in SETUP_QUALITIES]
                if invalid:
                    failures.append(f"{context}: addressesQualities contains invalid values {invalid}")
        entries = setup.get("requirementImplementations")
        if entries is None:
            continue
        if not isinstance(entries, list):
            failures.append(f"{context}: requirementImplementations must be a list")
            continue
        seen: set[tuple[str, str]] = set()
        for entry in entries:
            validate_requirement_entry(
                entry,
                setup_id=setup_id,
                obj=obj,
                path=path,
                catalog=catalog,
                groups=groups,
                active_group_ids=active_group_ids,
                require_disposition=require_disposition,
                failures=failures,
                seen=seen,
            )
    return setup_ids


def validate_definition_version(
    obj: dict[str, Any],
    path: Path,
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
    failures: list[str],
    *,
    is_definition: bool,
) -> None:
    has_version = "definitionVersion" in obj and obj.get("definitionVersion") is not None
    has_changelog = "changelog" in obj and obj.get("changelog") is not None
    if (has_version or has_changelog) and not is_definition:
        field = "definitionVersion" if has_version else "changelog"
        failures.append(f"{path}: ERROR {field} is allowed only on a service definition")
        return
    version = obj.get("definitionVersion")
    parsed_current = None
    if has_version:
        parsed_current = parse_semver(version)
        if parsed_current is None:
            failures.append(f"{path}: ERROR definitionVersion must be MAJOR.MINOR.PATCH")
    if has_changelog and not has_version:
        failures.append(f"{path}: ERROR changelog is allowed only when definitionVersion is set")
    changelog = obj.get("changelog")
    if changelog is None:
        return
    if not isinstance(changelog, list):
        failures.append(f"{path}: ERROR changelog must be a list")
        return
    seen_versions: set[tuple[int, int, int]] = set()
    parsed_entries: list[tuple[int, int, int]] = []
    for index, entry in enumerate(changelog):
        context = f"{path}: changelog[{index}]"
        if not isinstance(entry, dict):
            failures.append(f"{context}: changelog entry must be a mapping")
            continue
        for key in _unknown_keys(entry, CHANGELOG_KEYS):
            failures.append(f"{context}: unknown key {key}")
        for field in ("version", "date", "change", "summary"):
            if field not in entry or (field != "date" and is_blank(entry.get(field))) or (
                field == "date" and entry.get("date") in (None, "")
            ):
                failures.append(f"{context}: missing required field {field}")
        parsed = parse_semver(entry.get("version"))
        if parsed is None:
            failures.append(f"{context}: ERROR definitionVersion must be MAJOR.MINOR.PATCH")
        else:
            if parsed in seen_versions:
                failures.append(f"{path}: ERROR changelog versions must be unique")
            seen_versions.add(parsed)
            parsed_entries.append(parsed)
        date_text = changelog_date_text(entry.get("date"))
        if date_text and not DATE_RE.match(date_text):
            failures.append(f"{context}: date must be YYYY-MM-DD")
        if non_empty(entry.get("change")) and str(entry["change"]) not in CHANGE_LEVELS:
            failures.append(f"{context}: change must be patch, minor or major")
        is_current = parsed_current is not None and parsed == parsed_current
        if is_current:
            for stored in ("setups", "requirementImplementations", "deploymentPattern"):
                if stored in entry:
                    failures.append(f"{context}: current changelog entry may not carry {stored}")
        else:
            if "setups" in entry:
                if not isinstance(entry.get("setups"), list):
                    failures.append(f"{context}: setups must be a list")
                else:
                    stored_ids: set[str] = set()
                    for setup in entry.get("setups") or []:
                        if not isinstance(setup, dict) or is_blank(setup.get("id")) or is_blank(setup.get("name")) or is_blank(setup.get("description")):
                            failures.append(f"{context}: stored setup requires id, name and description")
                            continue
                        if str(setup["id"]) in stored_ids:
                            failures.append(f"{context}: duplicate setup id {setup['id']}")
                        stored_ids.add(str(setup["id"]))
                        for impl in setup.get("requirementImplementations") or []:
                            validate_requirement_entry(
                                impl,
                                setup_id=str(setup["id"]),
                                obj=obj,
                                path=path,
                                catalog=catalog,
                                groups=groups,
                                active_group_ids=active_group_ids,
                                require_disposition=require_disposition,
                                failures=failures,
                                stored_earlier=True,
                            )
            if "requirementImplementations" in entry:
                if not isinstance(entry.get("requirementImplementations"), list):
                    failures.append(f"{context}: requirementImplementations must be a list")
                else:
                    for impl in entry.get("requirementImplementations") or []:
                        validate_requirement_entry(
                            impl,
                            setup_id=None,
                            obj=obj,
                            path=path,
                            catalog=catalog,
                            groups=groups,
                            active_group_ids=active_group_ids,
                            require_disposition=require_disposition,
                            failures=failures,
                            stored_earlier=True,
                        )
    if parsed_entries and parsed_entries != sorted(parsed_entries, reverse=True):
        failures.append(f"{path}: ERROR changelog entries must be newest first")
    if parsed_current is not None and parsed_entries and parsed_entries[0] != parsed_current:
        failures.append(f"{path}: ERROR newest changelog version must equal definitionVersion")


def _automatic_satisfactions(
    obj: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
) -> dict[tuple[str, str], dict[str, Any]]:
    found: dict[tuple[str, str], dict[str, Any]] = {}
    recorded_override: dict[tuple[str, str], str] = {}
    for entry in obj.get("requirementImplementations") or []:
        if isinstance(entry, dict) and non_empty(entry.get("requirementGroup")) and non_empty(entry.get("requirementId")):
            recorded_override[(str(entry["requirementGroup"]), str(entry["requirementId"]))] = str(entry.get("status") or "")

    def consider(group_id: str, group: dict[str, Any], requirement: dict[str, Any]) -> None:
        requirement_id = str(requirement.get("id") or "")
        key = (group_id, requirement_id)
        if recorded_override.get(key) in {"not-compliant", "not-applicable"}:
            return
        if requirement_exempted(obj, group_id, requirement_id):
            return
        validate = _validate_module()
        satisfied_mechanisms = []
        evidence_bits = []
        for mechanism in requirement.get("canBeSatisfiedBy") or []:
            if not isinstance(mechanism, dict):
                continue
            if mechanism.get("mechanism") == "deploymentConfiguration":
                # Setup qualities satisfy the definition's check, but the base table
                # lists only satisfactions that hold on the definition itself.
                continue
            if validate.mechanism_satisfied(obj, mechanism, catalog):
                satisfied_mechanisms.append(mechanism)
                evidence_bits.append(_automatic_evidence(obj, mechanism, catalog) or str(mechanism.get("mechanism")))
        minimum = int(requirement.get("minimumSatisfactions", 1) or 1)
        if len(satisfied_mechanisms) >= minimum:
            found[key] = {
                "requirementGroup": group_id,
                "requirementId": requirement_id,
                "status": "satisfied",
                "evidence": "; ".join(bit for bit in evidence_bits if bit),
                "source": "automatic",
                "group": group,
                "requirement": requirement,
            }

    for group_id, group in groups.items():
        if not _group_applies(group, obj):
            continue
        if group.get("activation") == "workspace" and group_id not in active_group_ids:
            declared = obj.get("requirementGroups") or []
            if not (isinstance(declared, list) and group_id in {str(item) for item in declared}):
                continue
        inherited = []
        current = group
        seen: set[str] = set()
        while isinstance(current, dict):
            uid = str(current.get("uid") or "")
            if uid in seen:
                break
            seen.add(uid)
            inherited.extend([item for item in (current.get("requirements") or []) if isinstance(item, dict)])
            parent = current.get("inherits")
            parent_ids = parent if isinstance(parent, list) else ([parent] if parent else [])
            current = groups.get(str(parent_ids[0])) if parent_ids else None
        for requirement in inherited:
            if _requirement_applies(requirement, obj):
                consider(group_id, group, requirement)
    return found


def _automatic_evidence(obj: dict[str, Any], mechanism: dict[str, Any], catalog: dict[str, dict[str, Any]]) -> str:
    kind = mechanism.get("mechanism")
    if kind == "field":
        key = mechanism.get("key")
        if non_empty(key) and non_empty(obj.get(str(key))):
            return f"field: {key}"
        return ""
    if kind == "decisionRecord":
        key = mechanism.get("key")
        for entry in obj.get("decisionRecords") or []:
            if isinstance(entry, dict) and (not key or entry.get("key") == key or entry.get("concern") == key):
                target = catalog.get(str(entry.get("ref") or ""))
                if target and target.get("type") == "decision_record":
                    return f"decisionRecord: {key or entry.get('key')}"
        return ""
    if kind == "internalComponent":
        criteria = mechanism.get("criteria") if isinstance(mechanism.get("criteria"), dict) else {}
        role = criteria.get("role")
        for entry in obj.get("internalComponents") or []:
            if isinstance(entry, dict) and (not role or entry.get("role") == role):
                return f"internalComponent: {object_name(catalog, entry.get('ref'))}"
        return ""
    if kind == "deploymentConfiguration":
        quality = (mechanism.get("criteria") or {}).get("quality") if isinstance(mechanism.get("criteria"), dict) else None
        for setup in current_setups(obj) or (obj.get("deploymentConfigurations") or []):
            if isinstance(setup, dict) and quality and quality in (setup.get("addressesQualities") or []):
                return f"deploymentConfiguration: addressesQualities {quality}"
        return ""
    return ""


def recorded_evidence_text(entry: dict[str, Any], catalog: dict[str, dict[str, Any]]) -> str:
    mechanism = str(entry.get("mechanism") or "").strip()
    ref = entry.get("ref")
    key = entry.get("key")
    notes = str(entry.get("notes") or "").strip()
    text = ""
    if mechanism and non_empty(ref):
        text = f"{mechanism}: {object_name(catalog, ref)}"
    elif mechanism and non_empty(key):
        text = f"{mechanism}: {key}"
    elif mechanism:
        text = mechanism
    elif notes and not non_empty(ref) and not non_empty(key):
        text = notes
        notes = ""
    elif non_empty(ref):
        text = object_name(catalog, ref)
    elif non_empty(key):
        text = str(key)
    if notes:
        text = f"{text}; {notes}" if text else notes
    return text or "-"


def definition_satisfactions(
    obj: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
    recorded: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    automatic = _automatic_satisfactions(obj, catalog, groups, active_group_ids, require_disposition)
    rows.update(automatic)
    source_entries = recorded if recorded is not None else (obj.get("requirementImplementations") or [])
    for entry in source_entries:
        if not isinstance(entry, dict):
            continue
        group_id = str(entry.get("requirementGroup") or "")
        requirement_id = str(entry.get("requirementId") or "")
        if not group_id or not requirement_id:
            continue
        group = groups.get(group_id) or {"uid": group_id, "name": group_id}
        requirement = _find_requirement(group, requirement_id, groups) if group_id in groups else None
        status = str(entry.get("status") or "")
        rows[(group_id, requirement_id)] = {
            "requirementGroup": group_id,
            "requirementId": requirement_id,
            "status": status,
            "evidence": recorded_evidence_text(entry, catalog),
            "source": "recorded",
            "group": group,
            "requirement": requirement,
            "entry": entry,
        }
    return _sorted_rows(rows, groups)


def _sorted_rows(rows: dict[tuple[str, str], dict[str, Any]], groups: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    group_order = {group_id: index for index, group_id in enumerate(groups)}
    def sort_key(item: dict[str, Any]) -> tuple[int, int, str]:
        group_id = item["requirementGroup"]
        group = groups.get(group_id) or {}
        req_ids = [str(req.get("id")) for req in (group.get("requirements") or []) if isinstance(req, dict)]
        parent = group.get("inherits")
        if parent and str(parent) in groups:
            parent_ids = [str(req.get("id")) for req in (groups[str(parent)].get("requirements") or []) if isinstance(req, dict)]
            req_ids = parent_ids + req_ids
        try:
            req_index = req_ids.index(item["requirementId"])
        except ValueError:
            req_index = 999
        return (group_order.get(group_id, 999), req_index, item["requirementId"])
    return sorted(rows.values(), key=sort_key)


def setup_effective_satisfactions(
    obj: dict[str, Any],
    setup: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
    definition_rows: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    base_rows = definition_rows if definition_rows is not None else definition_satisfactions(
        obj, catalog, groups, active_group_ids, require_disposition
    )
    effective: dict[tuple[str, str], dict[str, Any]] = {}
    for row in base_rows:
        if row.get("status") == "satisfied":
            effective[(row["requirementGroup"], row["requirementId"])] = {
                **row,
                "changed": "-",
            }
    qualities = setup.get("addressesQualities") or []
    if isinstance(qualities, list):
        for group_id, group in groups.items():
            if not _group_applies(group, obj):
                continue
            if group.get("activation") == "workspace" and group_id not in active_group_ids:
                continue
            requirements = []
            current = group
            seen: set[str] = set()
            while isinstance(current, dict):
                uid = str(current.get("uid") or "")
                if uid in seen:
                    break
                seen.add(uid)
                requirements.extend([item for item in (current.get("requirements") or []) if isinstance(item, dict)])
                parent = current.get("inherits")
                current = groups.get(str(parent)) if parent else None
            for requirement in requirements:
                if not _requirement_applies(requirement, obj):
                    continue
                requirement_id = str(requirement.get("id") or "")
                if requirement_exempted(obj, group_id, requirement_id):
                    continue
                for mechanism in requirement.get("canBeSatisfiedBy") or []:
                    if not isinstance(mechanism, dict) or mechanism.get("mechanism") != "deploymentConfiguration":
                        continue
                    quality = (mechanism.get("criteria") or {}).get("quality") if isinstance(mechanism.get("criteria"), dict) else None
                    if quality and quality in qualities:
                        key = (group_id, requirement_id)
                        already = key in effective
                        effective[key] = {
                            "requirementGroup": group_id,
                            "requirementId": requirement_id,
                            "status": "satisfied",
                            "evidence": f"deploymentConfiguration: addressesQualities {quality}",
                            "source": "quality",
                            "group": group,
                            "requirement": requirement,
                            "changed": "-" if already else "yes",
                        }
    removed: list[dict[str, Any]] = []
    for entry in setup.get("requirementImplementations") or []:
        if not isinstance(entry, dict):
            continue
        group_id = str(entry.get("requirementGroup") or "")
        requirement_id = str(entry.get("requirementId") or "")
        key = (group_id, requirement_id)
        group = groups.get(group_id) or {"uid": group_id, "name": group_id}
        requirement = _find_requirement(group, requirement_id, groups) if group_id in groups else None
        status = str(entry.get("status") or "")
        evidence = recorded_evidence_text(entry, catalog)
        if status == "satisfied":
            previous = effective.get(key)
            if previous and previous.get("status") == "satisfied" and previous.get("evidence") == evidence:
                changed = "-"
            else:
                changed = "yes"
            effective[key] = {
                "requirementGroup": group_id,
                "requirementId": requirement_id,
                "status": "satisfied",
                "evidence": evidence,
                "source": "setup",
                "group": group,
                "requirement": requirement,
                "changed": changed,
            }
        elif status in {"not-compliant", "not-applicable"}:
            effective.pop(key, None)
            removed.append(
                {
                    "requirementGroup": group_id,
                    "requirementId": requirement_id,
                    "status": status,
                    "evidence": evidence if evidence != "-" else "-",
                    "source": "setup",
                    "group": group,
                    "requirement": requirement,
                    "changed": "yes",
                }
            )
    rows = _sorted_rows({(row["requirementGroup"], row["requirementId"]): row for row in effective.values()}, groups)
    removed_sorted = _sorted_rows({(row["requirementGroup"], row["requirementId"]): row for row in removed}, groups)
    # Keep declared order across satisfied and removed rows.
    combined = rows + removed_sorted
    return _sorted_rows({(row["requirementGroup"], row["requirementId"]): row for row in combined}, groups)


def availability_requirement_ids(requirement: dict[str, Any]) -> bool:
    requirement_id = str(requirement.get("id") or "")
    if requirement_id in AVAILABILITY_IDS:
        return True
    for mechanism in requirement.get("canBeSatisfiedBy") or []:
        if not isinstance(mechanism, dict):
            continue
        if mechanism.get("mechanism") == "deploymentConfiguration":
            quality = (mechanism.get("criteria") or {}).get("quality") if isinstance(mechanism.get("criteria"), dict) else None
            if quality == "availability":
                return True
        if mechanism.get("mechanism") == "decisionRecord" and mechanism.get("key") in {"availabilityModel", "resilienceModel"}:
            return True
    return False


def setup_satisfies_requirement(
    obj: dict[str, Any],
    group_id: str,
    requirement: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
) -> bool:
    requirement_id = str(requirement.get("id") or "")
    for setup in current_setups(obj):
        rows = setup_effective_satisfactions(obj, setup, catalog, groups, active_group_ids, require_disposition)
        for row in rows:
            if row["requirementGroup"] == group_id and row["requirementId"] == requirement_id and row["status"] == "satisfied":
                return True
        qualities = setup.get("addressesQualities") or []
        if availability_requirement_ids(requirement) and isinstance(qualities, list) and "availability" in qualities:
            return True
    return False


def definition_requirement_satisfied_by_setups(
    obj: dict[str, Any],
    group_id: str,
    requirement: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
) -> bool:
    requirement_id = str(requirement.get("id") or "")
    recorded = None
    for entry in obj.get("requirementImplementations") or []:
        if isinstance(entry, dict) and str(entry.get("requirementGroup")) == group_id and str(entry.get("requirementId")) == requirement_id:
            recorded = entry
            break
    if recorded and recorded.get("status") in {"not-compliant", "not-applicable"}:
        return setup_satisfies_requirement(obj, group_id, requirement, catalog, groups, active_group_ids, require_disposition)
    if availability_requirement_ids(requirement) or requirement_id in FAILURE_DOMAIN_IDS:
        if setup_satisfies_requirement(obj, group_id, requirement, catalog, groups, active_group_ids, require_disposition):
            return True
        if requirement_id in FAILURE_DOMAIN_IDS:
            setups = current_setups(obj)
            if setups and all(
                any(
                    isinstance(entry, dict)
                    and str(entry.get("requirementId")) == requirement_id
                    and entry.get("status") == "satisfied"
                    for entry in (setup.get("requirementImplementations") or [])
                )
                for setup in setups
            ):
                return True
    return False


def validate_definition_fields(
    obj: dict[str, Any],
    path: Path,
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
    failures: list[str],
    warnings: list[str],
    *,
    workspace_config: dict[str, Any] | None = None,
    workspace_root: Path | None = None,
    service_role_fn: Any = None,
) -> None:
    object_type = obj.get("type")
    if object_type not in PATTERN_FIELD_TYPES:
        for field in ("deploymentPattern", "setups", "definitionVersion", "changelog"):
            if field in obj and obj.get(field) is not None:
                failures.append(f"{path}: ERROR {field} is allowed only on a service definition")
        return
    role = effective_service_role(obj, path, workspace_config, workspace_root, service_role_fn)
    is_definition = role == "definition" and object_type in DEFINITION_TYPES
    if object_type == "ai_gateway" and carries_deployment_pattern(obj):
        failures.append(f"{path}: ERROR deploymentPattern is not allowed on ai_gateway")
    if not is_definition:
        for field in ("deploymentPattern", "setups", "definitionVersion", "changelog"):
            if field in obj and obj.get(field) is not None:
                failures.append(f"{path}: ERROR {field} is allowed only on a service definition")
        return

    setup_ids = validate_setups_and_legacy(
        obj, path, catalog, groups, active_group_ids, require_disposition, failures, warnings, is_definition=True
    )
    validate_definition_version(
        obj, path, catalog, groups, active_group_ids, require_disposition, failures, is_definition=True
    )
    if carries_deployment_pattern(obj):
        validate_deployment_pattern(obj, path, catalog, setup_ids, failures)
        recorded_entries = list(obj.get("requirementImplementations") or [])
        for setup in current_setups(
            obj,
            path=path,
            workspace_config=workspace_config,
            workspace_root=workspace_root,
            service_role_fn=service_role_fn,
        ):
            recorded_entries.extend(setup.get("requirementImplementations") or [])
        for entry in recorded_entries:
            if not isinstance(entry, dict):
                continue
            group_id = str(entry.get("requirementGroup") or "")
            requirement_id = str(entry.get("requirementId") or "")
            if requirement_exempted(obj, group_id, requirement_id):
                message = (
                    f"{path}: ERROR requirement {requirement_id} is not applicable to a definition carrying deploymentPattern"
                )
                if message not in failures:
                    failures.append(message)


def _member_label(member: dict[str, Any], obj: dict[str, Any], catalog: dict[str, dict[str, Any]]) -> str:
    internals = _internal_index(obj)
    name = object_name(catalog, member.get("ref"), str(member.get("ref") or ""))
    role = _effective_role(member, internals)
    label = f"{name}: {role}" if role else name
    configuration = _effective_configuration(member, internals)
    if configuration:
        label += f" [configuration: {configuration}]"
    return label


def render_pattern_html(
    obj: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    pattern: dict[str, Any] | None,
    *,
    error_text: str | None = None,
) -> str:
    if error_text:
        return f'<div class="definition-pattern-error">{html.escape(error_text)}</div>'
    if pattern is None:
        return '<div class="definition-pattern-empty">No deployment pattern declared</div>'
    host_kind = pattern.get("hostKind")
    host_line = f"Host kind: {str(host_kind).replace('_', ' ')}" if non_empty(host_kind) else "Host kind: not stated"
    zones = [zone for zone in (pattern.get("networkZones") or []) if isinstance(zone, dict)]
    groups = [group for group in (pattern.get("serviceGroups") or []) if isinstance(group, dict)]
    interactions = [item for item in (pattern.get("externalInteractions") or []) if isinstance(item, dict)]
    parts = [f'<div class="definition-pattern"><div class="definition-host-kind">{html.escape(host_line)}</div>']
    members_by_zone: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {str(zone.get("id")): [] for zone in zones}
    unzoned: list[tuple[dict[str, Any], dict[str, Any]]] = []
    empty_groups: list[dict[str, Any]] = []
    for group in groups:
        members = [member for member in (group.get("members") or []) if isinstance(member, dict)]
        if not members:
            empty_groups.append(group)
            continue
        for member in members:
            zone_id = str(member.get("networkZone") or "")
            if zone_id and zone_id in members_by_zone:
                members_by_zone[zone_id].append((group, member))
            else:
                unzoned.append((group, member))
    inbound = [item for item in interactions if _interaction_direction(item) == "inbound"]
    outbound = [item for item in interactions if _interaction_direction(item) != "inbound"]
    if inbound:
        parts.append('<div class="definition-lane inbound"><div class="definition-lane-title">Inbound external interactions</div>')
        for item in inbound:
            parts.append(
                f'<div class="definition-interaction">{html.escape(str(item.get("purpose") or ""))} ({html.escape(str(item.get("protocol") or ""))})</div>'
            )
        parts.append("</div>")
    parts.append('<div class="definition-pattern-body">')
    for zone in zones:
        zone_id = str(zone.get("id") or "")
        title = str(zone.get("name") or zone_id)
        if non_empty(zone.get("tier")):
            title = f"{title} ({zone['tier']})"
        parts.append(f'<div class="definition-zone"><div class="definition-zone-title">{html.escape(title)}</div>')
        grouped: dict[str, list[dict[str, Any]]] = {}
        order: list[str] = []
        for group, member in members_by_zone.get(zone_id, []):
            name = str(group.get("name") or "")
            if name not in grouped:
                grouped[name] = []
                order.append(name)
            grouped[name].append(member)
        for name in order:
            group = next(item for item in groups if str(item.get("name")) == name)
            caption = name
            if non_empty(group.get("scalingUnit")):
                caption = f"{name} (scaling unit: {group['scalingUnit']})"
            parts.append(f'<div class="definition-group"><div class="definition-group-title">{html.escape(caption)}</div>')
            for member in grouped[name]:
                parts.append(f'<div class="definition-member">{html.escape(_member_label(member, obj, catalog))}</div>')
            parts.append("</div>")
        parts.append("</div>")
    if unzoned or empty_groups:
        parts.append('<div class="definition-zone no-zone"><div class="definition-zone-title">No zone</div>')
        grouped = {}
        order = []
        for group, member in unzoned:
            name = str(group.get("name") or "")
            if name not in grouped:
                grouped[name] = []
                order.append(name)
            grouped[name].append(member)
        for group in empty_groups:
            name = str(group.get("name") or "")
            if name not in grouped:
                grouped[name] = []
                order.append(name)
        for name in order:
            group = next((item for item in groups if str(item.get("name")) == name), {"name": name})
            caption = name
            if non_empty(group.get("scalingUnit")):
                caption = f"{name} (scaling unit: {group['scalingUnit']})"
            parts.append(f'<div class="definition-group"><div class="definition-group-title">{html.escape(caption)}</div>')
            for member in grouped[name]:
                parts.append(f'<div class="definition-member">{html.escape(_member_label(member, obj, catalog))}</div>')
            parts.append("</div>")
        parts.append("</div>")
    parts.append("</div>")
    if outbound:
        parts.append('<div class="definition-lane outbound"><div class="definition-lane-title">External interactions</div>')
        for item in outbound:
            parts.append(
                f'<div class="definition-interaction">{html.escape(str(item.get("purpose") or ""))} ({html.escape(str(item.get("protocol") or ""))})</div>'
            )
        parts.append("</div>")
    parts.append("</div>")
    return "".join(parts)


def _table_html(rows: list[dict[str, Any]], *, setup: bool) -> str:
    if not rows:
        return '<div class="definition-none">No requirements satisfied recorded</div>' if setup else ""
    headers = ["Requirement", "Status", "Evidence"] + (["Changed by this setup"] if setup else [])
    head = "".join(f"<th>{html.escape(header)}</th>" for header in headers)
    body = []
    for row in rows:
        label = requirement_row_label(row.get("group") or {}, row.get("requirement"), row["requirementId"])
        cells = [label, str(row.get("status") or ""), str(row.get("evidence") or "-")]
        if setup:
            cells.append(str(row.get("changed") or "-"))
        body.append("<tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in cells) + "</tr>")
    return f'<table class="conn-table definition-requirements"><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'


def _additional_setup_details(setup: dict[str, Any], catalog: dict[str, dict[str, Any]]) -> str:
    fields = []
    if setup.get("addressesQualities"):
        fields.append(("addressesQualities", ", ".join(str(item) for item in setup.get("addressesQualities") or [])))
    if setup.get("addsInternalComponents"):
        bits = []
        for entry in setup.get("addsInternalComponents") or []:
            if isinstance(entry, dict):
                name = object_name(catalog, entry.get("ref"))
                bits.append(f"{name} ({entry['role']})" if non_empty(entry.get("role")) else name)
        fields.append(("addsInternalComponents", ", ".join(bits)))
    if setup.get("addsExternalInteractions"):
        bits = []
        for entry in setup.get("addsExternalInteractions") or []:
            if isinstance(entry, dict):
                bits.append(f"{entry.get('purpose')} ({entry.get('protocol')})")
        fields.append(("addsExternalInteractions", ", ".join(bits)))
    nested = []
    for key in ("addsNotes", "notes"):
        if isinstance(setup.get(key), dict) and setup.get(key):
            nested.append((key, setup[key]))
    if not fields and not nested:
        return ""
    lines = ['<div class="definition-setup-details"><div class="definition-setup-details-title">Additional setup details</div>']
    for key, value in fields:
        lines.append(f"<div>{html.escape(key)}: {html.escape(value)}</div>")
    def render_map(mapping: dict[str, Any], indent: int) -> None:
        for key, value in mapping.items():
            pad = "  " * indent
            if isinstance(value, dict):
                lines.append(f"<div>{html.escape(pad + str(key) + ':')}</div>")
                render_map(value, indent + 1)
            elif isinstance(value, list):
                lines.append(f"<div>{html.escape(pad + str(key) + ': ' + ', '.join(str(item) for item in value))}</div>")
            else:
                lines.append(f"<div>{html.escape(pad + str(key) + ': ' + str(value))}</div>")
    for key, mapping in nested:
        lines.append(f"<div>{html.escape(key)}:</div>")
        render_map(mapping, 1)
    lines.append("</div>")
    return "".join(lines)


def pattern_errors_for_setup(failures: list[str], setup_id: str) -> bool:
    return any(setup_id in item and "patternVariants" in item or f"setup {setup_id}" in item for item in failures)


def collect_pattern_failures(obj: dict[str, Any], catalog: dict[str, dict[str, Any]]) -> list[str]:
    failures: list[str] = []
    if not carries_deployment_pattern(obj):
        return failures
    setup_ids = {
        str(setup.get("id"))
        for setup in current_setups(obj, path=object_source_path(obj))
        if non_empty(setup.get("id"))
    }
    validate_deployment_pattern(obj, Path("."), catalog, setup_ids, failures)
    return failures


def base_pattern_invalid(failures: list[str]) -> bool:
    return any(
        "deploymentPattern" in item and "patternVariants" not in item
        for item in failures
    )


def build_definition_page(
    obj: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
    failures: list[str] | None = None,
    *,
    path: Path | None = None,
    workspace_config: dict[str, Any] | None = None,
    workspace_root: Path | None = None,
    service_role_fn: Any = None,
) -> dict[str, Any] | None:
    if not is_definition_object(
        obj,
        path=path,
        workspace_config=workspace_config,
        workspace_root=workspace_root,
        service_role_fn=service_role_fn,
    ):
        return None
    has_pattern = carries_deployment_pattern(obj)
    setups = current_setups(
        obj,
        path=path,
        workspace_config=workspace_config,
        workspace_root=workspace_root,
        service_role_fn=service_role_fn,
    )
    has_setups = bool(setups) or (isinstance(obj.get("setups"), list))
    version = display_version(obj.get("definitionVersion")) if non_empty(obj.get("definitionVersion")) else ""
    if not has_pattern and not has_setups and not version and not obj.get("changelog"):
        rows = definition_satisfactions(obj, catalog, groups, active_group_ids, require_disposition)
        recorded = [row for row in rows if row.get("status") in SETUP_STATUSES]
        if not recorded:
            return None
    failures = list(failures or [])
    failures.extend(collect_pattern_failures(obj, catalog))
    base_invalid = base_pattern_invalid(failures)
    definition_rows = definition_satisfactions(obj, catalog, groups, active_group_ids, require_disposition)
    visible_definition_rows = [
        row for row in definition_rows if row.get("status") in SETUP_STATUSES
    ]
    pattern = obj.get("deploymentPattern") if has_pattern and isinstance(obj.get("deploymentPattern"), dict) else None
    if has_pattern and base_invalid:
        base_html = render_pattern_html(obj, catalog, pattern, error_text="Deployment pattern cannot be drawn: see validation errors")
    elif has_pattern:
        base_html = render_pattern_html(obj, catalog, pattern or {})
    elif has_setups:
        base_html = render_pattern_html(obj, catalog, None)
    else:
        base_html = ""

    variants = {}
    if isinstance(pattern, dict):
        for variant in pattern.get("patternVariants") or []:
            if isinstance(variant, dict) and non_empty(variant.get("setup")):
                variants[str(variant["setup"])] = variant

    setup_panels = []
    for setup in setups:
        setup_id = str(setup.get("id") or "")
        setup_name = str(setup.get("name") or setup_id)
        variant = variants.get(setup_id)
        variant_invalid = False
        if isinstance(pattern, dict) and variant:
            probe: list[str] = []
            validate_deployment_pattern(obj, Path("."), catalog, {str(item.get("id")) for item in setups if isinstance(item, dict)}, probe)
            variant_invalid = any(".patternVariants" in item for item in probe)
            # Only this setup's variant errors block its diagram.
            setup_index = None
            for index, item in enumerate(pattern.get("patternVariants") or []):
                if isinstance(item, dict) and str(item.get("setup")) == setup_id:
                    setup_index = index
                    break
            matching_indexes = [
                index
                for index, item in enumerate(pattern.get("patternVariants") or [])
                if isinstance(item, dict) and str(item.get("setup")) == setup_id
            ]
            if len(matching_indexes) > 1:
                variant_invalid = True
            elif matching_indexes:
                setup_index = matching_indexes[0]
                variant_invalid = any(
                    f".patternVariants[{setup_index}]" in item or f"unknown setup {setup_id}" in item
                    for item in probe
                )
        applied = (
            apply_pattern_variant(pattern, variant, _internal_index(obj))
            if isinstance(pattern, dict)
            else None
        )
        if has_pattern and base_invalid:
            diagram = render_pattern_html(
                obj, catalog, applied, error_text=f"Pattern for {setup_name} cannot be drawn: see validation errors"
            )
        elif has_pattern and variant_invalid:
            diagram = render_pattern_html(
                obj, catalog, applied, error_text=f"Pattern for {setup_name} cannot be drawn: see validation errors"
            )
        elif has_pattern:
            diagram = render_pattern_html(obj, catalog, applied or pattern or {})
        else:
            diagram = ""
        rows = setup_effective_satisfactions(
            obj, setup, catalog, groups, active_group_ids, require_disposition, definition_rows
        )
        setup_panels.append(
            {
                "id": setup_id,
                "name": setup_name,
                "description": str(setup.get("description") or ""),
                "diagramHtml": diagram,
                "tableHtml": _table_html(rows, setup=True),
                "detailsHtml": _additional_setup_details(setup, catalog),
            }
        )

    changelog_rows = []
    for entry in obj.get("changelog") or []:
        if isinstance(entry, dict):
            changelog_rows.append(
                {
                    "version": display_version(entry.get("version")),
                    "date": changelog_date_text(entry.get("date")),
                    "change": str(entry.get("change") or ""),
                    "summary": str(entry.get("summary") or ""),
                }
            )

    show_section = has_pattern or has_setups
    return {
        "version": version,
        "showDeploymentPattern": show_section,
        "showRequirementsTable": bool(visible_definition_rows),
        "basePatternHtml": base_html,
        "definitionTableHtml": _table_html(visible_definition_rows, setup=False) if visible_definition_rows else "",
        "setups": setup_panels,
        "changelog": changelog_rows,
    }


def render_definition_diagram_page(
    obj: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    failures: list[str] | None = None,
    *,
    path: Path | None = None,
    workspace_config: dict[str, Any] | None = None,
    workspace_root: Path | None = None,
) -> str:
    page = build_definition_page(
        obj,
        catalog,
        {},
        set(),
        False,
        failures,
        path=path,
        workspace_config=workspace_config,
        workspace_root=workspace_root,
    )
    title = str(obj.get("name") or obj.get("uid") or "definition")
    sections = [f"<h1>{html.escape(title)}: base pattern</h1>"]
    if page:
        sections.append(page.get("basePatternHtml") or "")
        for setup in page.get("setups") or []:
            sections.append(f"<h1>{html.escape(title)}: {html.escape(setup['name'])}</h1>")
            sections.append(setup.get("diagramHtml") or "")
    body = "\n".join(sections)
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)} deployment pattern</title>"
        "<style>body{font-family:sans-serif;padding:24px} .definition-zone,.definition-group,"
        ".definition-interaction{border:1px solid #ccc;padding:8px;margin:8px 0}</style>"
        f"</head><body>{body}</body></html>"
    )
