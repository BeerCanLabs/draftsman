#!/usr/bin/env python3
"""Product pins, hosted-on links, and requirement marks for consumed definitions.

A software deployment pattern may pin a consumed service definition with
serviceUses (definition, version, setup). The product page shows hosted-on
links, draws the pinned setup's pattern, and marks each applicable requirement
as met by itself, met by the pinned service, or a gap. Matching uses the
product's existing requirementImplementations evidence.
"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Any
from urllib.parse import quote

import deployment_pattern
import exposure

SERVICE_USES_KEYS = {"definition", "version", "setup"}
COMPONENT_TYPES = {"data_component", "product_component"}


def _validate():
    import validate

    return validate


def _text(value: Any) -> str:
    return str(value or "").strip()


def _uid_list(value: Any) -> list[str]:
    if value in (None, "", "none"):
        return []
    if isinstance(value, list):
        return [_text(item) for item in value if _text(item) and _text(item) != "none"]
    text = _text(value)
    return [text] if text else []


def versions_equal(left: Any, right: Any) -> bool:
    parsed_left = deployment_pattern.parse_semver(left)
    parsed_right = deployment_pattern.parse_semver(right)
    if parsed_left and parsed_right:
        return parsed_left == parsed_right
    return deployment_pattern.display_version(left) == deployment_pattern.display_version(right) and bool(
        deployment_pattern.display_version(left)
    )


def placed_components(sdp: dict[str, Any], catalog: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    placed: list[dict[str, Any]] = []
    seen: set[str] = set()
    for group in sdp.get("serviceGroups") or []:
        if not isinstance(group, dict):
            continue
        for entry in group.get("deployableObjects") or []:
            if not isinstance(entry, dict):
                continue
            uid = _text(entry.get("ref"))
            obj = catalog.get(uid)
            if not obj or obj.get("type") not in COMPONENT_TYPES or uid in seen:
                continue
            seen.add(uid)
            placed.append(obj)
    return placed


def consumption_links(
    sdp: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    *,
    workspace_config: dict[str, Any] | None = None,
    workspace_root: Path | None = None,
) -> dict[str, list[str]]:
    """Map definition uid to the consumption link labels used by this product."""
    links: dict[str, list[str]] = {}

    def add(uid: str, label: str) -> None:
        target = catalog.get(uid)
        if (
            not isinstance(target, dict)
            or target.get("type") not in deployment_pattern.PATTERN_FIELD_TYPES
            or deployment_pattern.effective_service_role(
                target,
                deployment_pattern.object_source_path(target),
                workspace_config,
                workspace_root,
            )
            != "definition"
        ):
            return
        bucket = links.setdefault(uid, [])
        if label not in bucket:
            bucket.append(label)

    chains = exposure.resolve_pattern_exposure(sdp, catalog)
    for index, group in enumerate(sdp.get("serviceGroups") or []):
        if not isinstance(group, dict):
            continue
        for uid in _uid_list(group.get("substrate")):
            add(uid, "service group substrate")
        listed = [
            _text(entry.get("ref"))
            for entry in group.get("deployableObjects") or []
            if isinstance(entry, dict) and _text(entry.get("ref"))
        ]
        for ref in listed:
            component = catalog.get(ref) or {}
            runs_on = _text(component.get("runsOn"))
            if component.get("type") == "data_component" and runs_on:
                add(runs_on, "data component runsOn")
            elif component.get("type") == "product_component" and runs_on:
                add(runs_on, "product component runsOn")
        own_exposure = group.get("exposedThrough")
        chain = chains[index] if index < len(chains) else []
        inherited = own_exposure in (None, "") and bool(chain)
        for uid in chain:
            add(uid, "inherited edge (follows RA)" if inherited else "service group exposedThrough")
    return links


def service_uses_entries(sdp: dict[str, Any]) -> list[dict[str, Any]]:
    entries = sdp.get("serviceUses")
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict)]


def pin_for(sdp: dict[str, Any], definition_uid: str) -> dict[str, Any] | None:
    for entry in service_uses_entries(sdp):
        if _text(entry.get("definition")) == definition_uid:
            return entry
    return None


def changelog_entry(definition: dict[str, Any], version: Any) -> dict[str, Any] | None:
    for entry in definition.get("changelog") or []:
        if isinstance(entry, dict) and versions_equal(entry.get("version"), version):
            return entry
    return None


def version_snapshot(
    definition: dict[str, Any],
    pinned_version: Any,
) -> dict[str, Any]:
    """Return the setups, requirements, pattern and notes a pin sees."""
    current = definition.get("definitionVersion")
    follows_current = not _text(pinned_version) or (current and versions_equal(pinned_version, current))
    snapshot = {
        "definition": definition,
        "setups": deployment_pattern.current_setups(definition, path=deployment_pattern.object_source_path(definition)),
        "requirementImplementations": definition.get("requirementImplementations"),
        "deploymentPattern": definition.get("deploymentPattern") if deployment_pattern.carries_deployment_pattern(definition) else None,
        "shownVersion": deployment_pattern.display_version(current) if _text(current) else "",
        "pinnedVersion": deployment_pattern.display_version(pinned_version) if _text(pinned_version) else "",
        "notes": [],
        "fallback": False,
        "earlier": False,
    }
    if follows_current or not _text(pinned_version):
        return snapshot
    entry = changelog_entry(definition, pinned_version)
    snapshot["earlier"] = True
    snapshot["pinnedVersion"] = deployment_pattern.display_version(pinned_version)
    if entry is None or "setups" not in entry:
        snapshot["fallback"] = True
        snapshot["notes"].append(
            f"Requirement satisfactions for version {snapshot['pinnedVersion']} are not stored; showing version {snapshot['shownVersion']}"
        )
        if deployment_pattern.carries_deployment_pattern(definition) and (entry is None or "deploymentPattern" not in entry):
            snapshot["notes"].append(
                f"Pattern for version {snapshot['pinnedVersion']} is not stored; showing version {snapshot['shownVersion']}"
            )
        return snapshot
    snapshot["setups"] = [item for item in entry.get("setups") or [] if isinstance(item, dict)]
    if "requirementImplementations" in entry:
        snapshot["requirementImplementations"] = entry.get("requirementImplementations")
    else:
        snapshot["notes"].append(
            f"Definition requirements for version {snapshot['pinnedVersion']} are not stored; showing the current ones"
        )
    if "deploymentPattern" in entry:
        snapshot["deploymentPattern"] = entry.get("deploymentPattern")
    elif deployment_pattern.carries_deployment_pattern(definition):
        snapshot["notes"].append(
            f"Pattern for version {snapshot['pinnedVersion']} is not stored; showing version {snapshot['shownVersion']}"
        )
    snapshot["shownVersion"] = snapshot["pinnedVersion"]
    return snapshot


def snapshot_object(definition: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    copied = dict(definition)
    copied["setups"] = snapshot.get("setups") or []
    if snapshot.get("requirementImplementations") is not None:
        copied["requirementImplementations"] = snapshot.get("requirementImplementations")
    if snapshot.get("deploymentPattern") is not None:
        copied["deploymentPattern"] = snapshot.get("deploymentPattern")
    elif "deploymentPattern" in copied and snapshot.get("deploymentPattern") is None and not snapshot.get("fallback"):
        copied.pop("deploymentPattern", None)
    return copied


def pin_is_valid(
    sdp: dict[str, Any],
    definition: dict[str, Any],
    pin: dict[str, Any] | None,
    consumed: set[str],
) -> bool:
    if pin is None:
        return True
    uid = _text(definition.get("uid"))
    if uid not in consumed:
        return False
    version = pin.get("version")
    setup = pin.get("setup")
    if _text(version):
        if deployment_pattern.parse_semver(version) is None:
            return False
        current = definition.get("definitionVersion")
        if not _text(current):
            return False
        parsed_pin = deployment_pattern.parse_semver(version)
        parsed_current = deployment_pattern.parse_semver(current)
        if parsed_pin and parsed_current and parsed_pin > parsed_current:
            return False
        if not versions_equal(version, current) and changelog_entry(definition, version) is None:
            return False
    if _text(setup):
        snapshot = version_snapshot(definition, version if _text(version) else definition.get("definitionVersion"))
        ids = {_text(item.get("id")) for item in snapshot.get("setups") or []}
        if _text(setup) not in ids:
            return False
    return True


def validate_service_uses(
    obj: dict[str, Any],
    path: Path,
    catalog: dict[str, dict[str, Any]],
    failures: list[str],
    *,
    workspace_config: dict[str, Any] | None = None,
    workspace_root: Path | None = None,
) -> None:
    if "serviceNeeds" in obj:
        failures.append(f"{path}: ERROR serviceNeeds is not a supported field")
    if obj.get("type") != "software_deployment_pattern":
        if "serviceUses" in obj and obj.get("serviceUses") is not None:
            failures.append(f"{path}: ERROR serviceUses is allowed only on a software deployment pattern")
        return
    if "serviceUses" not in obj or obj.get("serviceUses") is None:
        return
    entries = obj.get("serviceUses")
    if not isinstance(entries, list):
        failures.append(f"{path}: ERROR serviceUses must be a list")
        return
    consumed = set(consumption_links(obj, catalog, workspace_config=workspace_config, workspace_root=workspace_root))
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        context = f"{path}: serviceUses[{index}]"
        if not isinstance(entry, dict):
            failures.append(f"{context}: ERROR serviceUses entry must be a mapping")
            continue
        for key in sorted(str(item) for item in entry if str(item) not in SERVICE_USES_KEYS):
            failures.append(f"{context}: ERROR unknown key {key}")
        definition_uid = _text(entry.get("definition"))
        if not definition_uid:
            failures.append(f"{context}: ERROR serviceUses entry requires definition")
            continue
        if definition_uid in seen:
            failures.append(f"{context}: ERROR duplicate serviceUses definition {definition_uid}")
        seen.add(definition_uid)
        definition = catalog.get(definition_uid)
        name = deployment_pattern.object_name(catalog, definition_uid, definition_uid)
        product_name = _text(obj.get("name")) or _text(obj.get("uid")) or "product"
        if definition_uid not in consumed:
            failures.append(
                f"{path}: ERROR serviceUses[{index}]: {product_name} does not consume {name} ({definition_uid})"
            )
            continue
        if (
            not isinstance(definition, dict)
            or definition.get("type") not in deployment_pattern.PATTERN_FIELD_TYPES
            or deployment_pattern.effective_service_role(
                definition,
                deployment_pattern.object_source_path(definition),
                workspace_config,
                workspace_root,
            )
            != "definition"
        ):
            failures.append(
                f"{path}: ERROR serviceUses[{index}]: {product_name} does not consume {name} ({definition_uid})"
            )
            continue
        version = entry.get("version")
        setup = entry.get("setup")
        if version is not None and _text(version):
            if deployment_pattern.parse_semver(version) is None:
                failures.append(f"{context}: ERROR serviceUses version must be MAJOR.MINOR.PATCH")
            else:
                current = definition.get("definitionVersion") if isinstance(definition, dict) else None
                if not _text(current):
                    failures.append(
                        f"{context}: ERROR serviceUses pins version {deployment_pattern.display_version(version)} but {name} ({definition_uid}) has no definitionVersion"
                    )
                else:
                    parsed_pin = deployment_pattern.parse_semver(version)
                    parsed_current = deployment_pattern.parse_semver(current)
                    shown_pin = deployment_pattern.display_version(version)
                    shown_current = deployment_pattern.display_version(current)
                    if parsed_pin and parsed_current and parsed_pin > parsed_current:
                        failures.append(
                            f"{context}: ERROR serviceUses pins version {shown_pin} newer than {name} ({definition_uid}) current version {shown_current}"
                        )
                    elif not versions_equal(version, current) and changelog_entry(definition, version) is None:
                        failures.append(
                            f"{context}: ERROR serviceUses pins version {shown_pin} that is not recorded on {name} ({definition_uid})"
                        )
        if setup is not None and _text(setup):
            pinned_version = version if _text(version) else (definition.get("definitionVersion") if isinstance(definition, dict) else None)
            snapshot = version_snapshot(definition, pinned_version) if isinstance(definition, dict) else {"setups": []}
            ids = {_text(item.get("id")) for item in snapshot.get("setups") or []}
            if _text(setup) not in ids:
                failures.append(
                    f"{context}: ERROR serviceUses setup {_text(setup)} is not a setup of {name} ({definition_uid})"
                )


def _recorded_entry(obj: dict[str, Any], group_id: str, requirement_id: str) -> dict[str, Any] | None:
    for entry in obj.get("requirementImplementations") or []:
        if (
            isinstance(entry, dict)
            and _text(entry.get("requirementGroup")) == group_id
            and _text(entry.get("requirementId")) == requirement_id
        ):
            return entry
    return None


def _allowed_mechanisms(requirement: dict[str, Any]) -> set[str]:
    allowed = {str(item) for item in (requirement.get("validAnswerTypes") or []) if item}
    for mechanism in requirement.get("canBeSatisfiedBy") or []:
        if isinstance(mechanism, dict) and mechanism.get("mechanism"):
            allowed.add(str(mechanism["mechanism"]))
    return allowed


def _mechanism_allowed(requirement: dict[str, Any], mechanism: Any) -> bool:
    if not mechanism:
        return True
    allowed_answers = {str(item) for item in (requirement.get("validAnswerTypes") or []) if item}
    allowed_satisfy = {
        str(item.get("mechanism"))
        for item in (requirement.get("canBeSatisfiedBy") or [])
        if isinstance(item, dict) and item.get("mechanism")
    }
    name = str(mechanism)
    if allowed_answers and name not in allowed_answers:
        return False
    if allowed_satisfy and name not in allowed_satisfy:
        return False
    return True


def _field_holds(obj: dict[str, Any], key: str, definition_uid: str, ref: Any) -> bool:
    validate = _validate()
    value = validate.get_nested_value(obj, key) if "." in key or "[]" in key else obj.get(key)
    held = _uid_list(value)
    if definition_uid not in held:
        return False
    if _text(ref) and _text(ref) not in held:
        return False
    if _text(ref) and _text(ref) != definition_uid:
        return False
    return True


def referenced_definitions(
    obj: dict[str, Any],
    entry: dict[str, Any],
    requirement: dict[str, Any],
    consumed: set[str],
    catalog: dict[str, dict[str, Any]],
    sdp: dict[str, Any],
) -> list[str]:
    """Definitions this evidence entry references through an allowed mechanism."""
    mechanism = entry.get("mechanism")
    if mechanism and not _mechanism_allowed(requirement, mechanism):
        return []
    found: list[str] = []
    if mechanism == "deploymentConfiguration":
        ref = _text(entry.get("ref"))
        if ref in consumed:
            found.append(ref)
    elif mechanism == "field":
        key = _text(entry.get("key"))
        field_keys = {
            str(item.get("key"))
            for item in (requirement.get("canBeSatisfiedBy") or [])
            if isinstance(item, dict) and item.get("mechanism") == "field" and item.get("key")
        }
        if key and key in field_keys:
            candidates = []
            if key == "runsOn":
                candidates = [_text(obj.get("runsOn"))]
            elif key in {"substrate", "serviceGroups[].substrate", "exposedThrough", "serviceGroups[].exposedThrough"}:
                source = sdp if obj.get("type") == "software_deployment_pattern" else obj
                field = "substrate" if "substrate" in key else "exposedThrough"
                for group in source.get("serviceGroups") or []:
                    if isinstance(group, dict):
                        candidates.extend(_uid_list(group.get(field)))
            else:
                candidates = _uid_list(obj.get(key))
            ref = _text(entry.get("ref"))
            for uid in candidates:
                if uid in consumed and (not ref or ref == uid):
                    found.append(uid)
    elif mechanism == "relationship":
        return []
    return list(dict.fromkeys(found))


def requirement_capability(requirement: dict[str, Any], entry: dict[str, Any] | None) -> str:
    related = _text(requirement.get("relatedCapability"))
    if related:
        return related
    mechanism = _text((entry or {}).get("mechanism"))
    named: list[str] = []
    for item in requirement.get("canBeSatisfiedBy") or []:
        if not isinstance(item, dict):
            continue
        if mechanism and item.get("mechanism") != mechanism:
            continue
        criteria = item.get("criteria") if isinstance(item.get("criteria"), dict) else {}
        capability = _text(criteria.get("capability") or criteria.get("concern"))
        if capability:
            named.append(capability)
    unique = list(dict.fromkeys(named))
    if len(unique) == 1:
        return unique[0]
    entry_criteria = (entry or {}).get("criteria") if isinstance((entry or {}).get("criteria"), dict) else {}
    selected = _text(entry_criteria.get("capability") or entry_criteria.get("concern"))
    if selected and selected in unique:
        return selected
    return ""


def _satisfaction_capability(row: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    requirement = row.get("requirement") if isinstance(row.get("requirement"), dict) else {}
    related = _text(requirement.get("relatedCapability"))
    if related:
        found.add(related)
    else:
        for item in requirement.get("canBeSatisfiedBy") or []:
            if isinstance(item, dict) and isinstance(item.get("criteria"), dict):
                capability = _text(item["criteria"].get("capability") or item["criteria"].get("concern"))
                if capability:
                    found.add(capability)
    entry = row.get("entry") if isinstance(row.get("entry"), dict) else {}
    criteria = entry.get("criteria") if isinstance(entry.get("criteria"), dict) else {}
    capability = _text(criteria.get("capability") or criteria.get("concern"))
    if capability:
        found.add(capability)
    return found


def setup_provides_capability(rows: list[dict[str, Any]], capability: str) -> bool:
    if not capability:
        return False
    for row in rows:
        if row.get("status") != "satisfied":
            continue
        if capability in _satisfaction_capability(row):
            return True
    return False


def consumed_definition_provides_capability(
    sdp: dict[str, Any],
    definition: dict[str, Any],
    capability: str,
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
    consumed: set[str],
) -> bool:
    """True when a consumed definition's current or pinned setup provides the capability.

    A missing pin follows the current definition, the same way the product page does.
    An unconsumed definition or an invalid pin does not resolve.
    """
    uid = _text(definition.get("uid"))
    if not capability or not uid or uid not in consumed:
        return False
    pin = pin_for(sdp, uid)
    if not pin_is_valid(sdp, definition, pin, consumed):
        return False
    recorded_version = _text((pin or {}).get("version"))
    recorded_setup = _text((pin or {}).get("setup"))
    snapshot = version_snapshot(definition, recorded_version or None)
    rows = effective_rows_for_pin(
        definition,
        snapshot,
        recorded_setup,
        catalog,
        groups,
        active_group_ids,
        require_disposition,
    )
    return setup_provides_capability(rows, capability)


def effective_rows_for_pin(
    definition: dict[str, Any],
    snapshot: dict[str, Any],
    setup_id: str,
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
) -> list[dict[str, Any]]:
    view = snapshot_object(definition, snapshot)
    definition_rows = deployment_pattern.definition_satisfactions(
        view, catalog, groups, active_group_ids, require_disposition
    )
    if not setup_id:
        return [row for row in definition_rows if row.get("status") == "satisfied"]
    setup = next((item for item in snapshot.get("setups") or [] if _text(item.get("id")) == setup_id), None)
    if setup is None:
        return [row for row in definition_rows if row.get("status") == "satisfied"]
    return deployment_pattern.setup_effective_satisfactions(
        view, setup, catalog, groups, active_group_ids, require_disposition, definition_rows
    )


def _own_mechanism_resolves(
    obj: dict[str, Any],
    requirement: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    consumed: set[str],
) -> bool:
    validate = _validate()
    satisfied = []
    for mechanism in requirement.get("canBeSatisfiedBy") or []:
        if not isinstance(mechanism, dict):
            continue
        if mechanism.get("mechanism") == "field" and _text(mechanism.get("key")) in {
            "runsOn",
            "substrate",
            "exposedThrough",
        }:
            value = obj.get(_text(mechanism.get("key")))
            held = set(_uid_list(value))
            if held & consumed:
                continue
        if validate.mechanism_satisfied(obj, mechanism, catalog):
            satisfied.append(mechanism)
    minimum = int(requirement.get("minimumSatisfactions", 1) or 1)
    return len(satisfied) >= minimum


def _entry_resolves_own(
    obj: dict[str, Any],
    entry: dict[str, Any],
    requirement: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
) -> bool:
    validate = _validate()
    mechanism = entry.get("mechanism")
    if not mechanism:
        return entry.get("status") == "satisfied"
    if not _mechanism_allowed(requirement, mechanism):
        return False
    if mechanism == "deploymentConfiguration" and _text(entry.get("ref")):
        target = catalog.get(_text(entry.get("ref")))
        if target and target.get("type") in deployment_pattern.DEFINITION_TYPES:
            return False
    return bool(
        validate.implementation_resolves(obj, entry, catalog)
        and not validate.field_implementation_excluded(obj, entry, requirement)
        and not validate.decision_implementation_uncommitted(obj, entry, requirement, catalog)
    )


def product_applicable_requirements(
    sdp: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
) -> list[tuple[dict[str, Any], str, dict[str, Any], dict[str, Any]]]:
    """(object, group id, group, requirement) in SDP then placed-component order."""
    validate = _validate()
    rows: list[tuple[dict[str, Any], str, dict[str, Any], dict[str, Any]]] = []
    objects = [sdp, *placed_components(sdp, catalog)]
    group_ids = list(groups)
    for obj in objects:
        for group_id in group_ids:
            group = groups[group_id]
            if not validate.requirement_group_applies_to_object(group, obj):
                continue
            if group.get("activation") == "workspace" and group_id not in active_group_ids:
                continue
            if group.get("activation") not in {"always", "workspace"}:
                continue
            try:
                requirements = validate.resolve_requirement_group_requirements(group_id, groups)
            except (KeyError, ValueError):
                requirements = [item for item in (group.get("requirements") or []) if isinstance(item, dict)]
            for requirement in requirements:
                if not isinstance(requirement, dict) or not validate.requirement_applies_to_object(requirement, obj):
                    continue
                recorded = _recorded_entry(obj, group_id, _text(requirement.get("id")))
                if (
                    recorded
                    and recorded.get("status") == "not-applicable"
                    and requirement.get("naAllowed") is True
                ):
                    continue
                rows.append((obj, group_id, group, requirement))
    return rows


def _met_status_text(
    definition: dict[str, Any],
    shown_version: str,
    setup_name: str,
    not_compliant: bool,
) -> str:
    name = _text(definition.get("name")) or _text(definition.get("uid"))
    if shown_version and setup_name:
        text = f"Met by {name} {shown_version}, {setup_name}"
    elif shown_version:
        text = f"Met by {name} {shown_version}"
    elif setup_name:
        text = f"Met by {name}, {setup_name}"
    else:
        text = f"Met by {name}"
    if not_compliant:
        text += " (product records not-compliant)"
    return text


def evaluate_product_requirements(
    sdp: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
    *,
    workspace_config: dict[str, Any] | None = None,
    workspace_root: Path | None = None,
) -> dict[str, Any]:
    consumed_map = consumption_links(sdp, catalog, workspace_config=workspace_config, workspace_root=workspace_root)
    consumed = set(consumed_map)
    services = []
    pin_state: dict[str, dict[str, Any]] = {}
    for uid in consumed:
        definition = catalog[uid]
        pin = pin_for(sdp, uid)
        valid = pin_is_valid(sdp, definition, pin, consumed)
        recorded_version = _text((pin or {}).get("version"))
        recorded_setup = _text((pin or {}).get("setup"))
        if not valid:
            snapshot = version_snapshot(definition, definition.get("definitionVersion"))
            setup_id = ""
            invalid = True
        else:
            snapshot = version_snapshot(definition, recorded_version or None)
            setup_id = recorded_setup
            invalid = False
        setup = next((item for item in snapshot.get("setups") or [] if _text(item.get("id")) == setup_id), None)
        rows = effective_rows_for_pin(
            definition, snapshot, setup_id if not invalid else "", catalog, groups, active_group_ids, require_disposition
        )
        pin_state[uid] = {
            "definition": definition,
            "pin": pin,
            "valid": valid,
            "invalid": invalid,
            "snapshot": snapshot,
            "setupId": setup_id,
            "setup": setup,
            "rows": rows,
            "recordedVersion": recorded_version,
            "recordedSetup": recorded_setup,
        }
        services.append(uid)

    requirement_rows = []
    for obj, group_id, group, requirement in product_applicable_requirements(sdp, catalog, groups, active_group_ids):
        requirement_id = _text(requirement.get("id"))
        entry = _recorded_entry(obj, group_id, requirement_id)
        label = deployment_pattern.requirement_row_label(group, requirement, requirement_id)
        applies_to = _text(obj.get("name")) or _text(obj.get("uid"))
        status = "Gap"
        met_by: list[str] = []
        not_compliant = bool(entry and entry.get("status") == "not-compliant")
        own = False
        if entry and entry.get("status") == "satisfied" and not referenced_definitions(obj, entry, requirement, consumed, catalog, sdp):
            own = _entry_resolves_own(obj, entry, requirement, catalog)
        elif not not_compliant and not (entry and referenced_definitions(obj, entry or {}, requirement, consumed, catalog, sdp)):
            own = _own_mechanism_resolves(obj, requirement, catalog, consumed)
        if own and not not_compliant:
            status = "Met by itself"
        else:
            capability = requirement_capability(requirement, entry)
            resolved_services: list[str] = []
            if entry and entry.get("status") in {"satisfied", "not-compliant"}:
                for uid in referenced_definitions(obj, entry, requirement, consumed, catalog, sdp):
                    definition = catalog.get(uid)
                    if not isinstance(definition, dict):
                        continue
                    if capability and consumed_definition_provides_capability(
                        sdp,
                        definition,
                        capability,
                        catalog,
                        groups,
                        active_group_ids,
                        require_disposition,
                        consumed,
                    ):
                        resolved_services.append(uid)
            minimum = int(requirement.get("minimumSatisfactions", 1) or 1)
            own_count = 0
            if entry and entry.get("status") == "satisfied" and not referenced_definitions(obj, entry, requirement, consumed, catalog, sdp):
                own_count = 1 if _entry_resolves_own(obj, entry, requirement, catalog) else 0
            service_count = len(resolved_services)
            if resolved_services and (own_count + service_count) >= minimum:
                resolved_services.sort(key=lambda uid: _text(catalog[uid].get("name")).casefold())
                parts = []
                for uid in resolved_services:
                    state = pin_state[uid]
                    definition = state["definition"]
                    shown = state["snapshot"].get("shownVersion") or ""
                    setup_name = _text((state.get("setup") or {}).get("name")) if state.get("setupId") else ""
                    if state.get("invalid"):
                        shown = deployment_pattern.display_version(definition.get("definitionVersion")) if definition.get("definitionVersion") else ""
                        setup_name = ""
                    parts.append(_met_status_text(definition, shown, setup_name, not_compliant and entry.get("status") == "not-compliant"))
                    met_by.append(uid)
                status = "; ".join(parts)
            else:
                status = "Gap"
        requirement_rows.append(
            {
                "requirementGroup": group_id,
                "requirementId": requirement_id,
                "label": label,
                "appliesTo": applies_to,
                "appliesToUid": _text(obj.get("uid")),
                "status": status,
                "metBy": met_by,
            }
        )

    gap_count = sum(1 for row in requirement_rows if row["status"] == "Gap")
    if not requirement_rows:
        gap_line = "No gaps"
    elif gap_count == 0:
        gap_line = "No gaps"
    elif gap_count == 1:
        gap_line = "1 gap"
    else:
        gap_line = f"{gap_count} gaps"

    service_rows = []
    notes = []
    for uid in sorted(consumed, key=lambda item: _text(catalog[item].get("name")).casefold()):
        state = pin_state[uid]
        definition = state["definition"]
        current = deployment_pattern.display_version(definition.get("definitionVersion")) if definition.get("definitionVersion") else "-"
        if state["recordedVersion"]:
            version_pinned = deployment_pattern.display_version(state["recordedVersion"])
        elif state["pin"] is None or not state["recordedVersion"]:
            version_pinned = "- (follows current)" if not state["recordedVersion"] else deployment_pattern.display_version(state["recordedVersion"])
        else:
            version_pinned = "- (follows current)"
        if state["pin"] is None or not state["recordedVersion"]:
            version_pinned = "- (follows current)"
        setup_text = state["recordedSetup"] if state["recordedSetup"] else "- (base pattern)"
        met = sum(1 for row in requirement_rows if uid in row["metBy"])
        service_rows.append(
            {
                "uid": uid,
                "name": _text(definition.get("name")) or uid,
                "versionPinned": version_pinned,
                "currentVersion": current,
                "setup": setup_text,
                "requirementsMet": met,
                "invalid": state["invalid"],
            }
        )
        if state["invalid"]:
            notes.append(f"{_text(definition.get('name')) or uid}: invalid service pin; run draft validate")
        elif state["snapshot"].get("notes"):
            for note in state["snapshot"]["notes"]:
                notes.append(f"{_text(definition.get('name')) or uid}: {note}")

    return {
        "consumed": consumed_map,
        "requirements": requirement_rows,
        "gapCount": gap_count,
        "gapLine": gap_line,
        "services": service_rows,
        "notes": notes,
        "pins": pin_state,
        "showRequirements": bool(consumed),
    }


def hosted_on_href(
    definition_uid: str,
    sdp_uid: str,
    setup_id: str,
    pinned_version: str,
    current_version: str,
    *,
    invalid: bool,
) -> str:
    if invalid or not setup_id:
        query = []
        fragment = [f"view=detail", f"id={quote(definition_uid)}"]
        if pinned_version and current_version and not versions_equal(pinned_version, current_version):
            query.append(f"version={quote(deployment_pattern.display_version(pinned_version))}")
            fragment.append(f"version={quote(deployment_pattern.display_version(pinned_version))}")
        href = "index.html"
        if query:
            href += "?" + "&".join(query)
        return href + "#" + "&".join(fragment)
    version_q = ""
    if pinned_version and current_version and not versions_equal(pinned_version, current_version):
        version_q = f"&version={quote(deployment_pattern.display_version(pinned_version))}"
    return (
        f"index.html?product={quote(sdp_uid)}{version_q}"
        f"#view=detail&id={quote(definition_uid)}&product={quote(sdp_uid)}&setup={quote(setup_id)}"
        + (f"&version={quote(deployment_pattern.display_version(pinned_version))}" if version_q else "")
    )


def pattern_for_pin(
    definition: dict[str, Any],
    snapshot: dict[str, Any],
    setup_id: str,
    catalog: dict[str, dict[str, Any]],
    *,
    invalid: bool,
) -> str:
    view = snapshot_object(definition, snapshot if not invalid else version_snapshot(definition, definition.get("definitionVersion")))
    if not deployment_pattern.carries_deployment_pattern(view):
        return ""
    pattern = view.get("deploymentPattern") if isinstance(view.get("deploymentPattern"), dict) else {}
    failures = deployment_pattern.collect_pattern_failures(view, catalog)
    setup_name = ""
    if setup_id and not invalid:
        setup = next((item for item in snapshot.get("setups") or [] if _text(item.get("id")) == setup_id), None)
        setup_name = _text((setup or {}).get("name")) or setup_id
        variant = None
        for item in pattern.get("patternVariants") or []:
            if isinstance(item, dict) and _text(item.get("setup")) == setup_id:
                variant = item
        if deployment_pattern.base_pattern_invalid(failures):
            return deployment_pattern.render_pattern_html(
                view, catalog, pattern, error_text=f"Pattern for {setup_name} cannot be drawn: see validation errors"
            )
        applied = deployment_pattern.apply_pattern_variant(pattern, variant, deployment_pattern._internal_index(view))
        return deployment_pattern.render_pattern_html(view, catalog, applied)
    if deployment_pattern.base_pattern_invalid(failures):
        return deployment_pattern.render_pattern_html(
            view, catalog, pattern, error_text="Deployment pattern cannot be drawn: see validation errors"
        )
    return deployment_pattern.render_pattern_html(view, catalog, pattern)


def _requirements_table(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return '<div class="product-none">No applicable requirements</div>'
    body = []
    for row in rows:
        body.append(
            "<tr>"
            f"<td>{html.escape(row['label'])}</td>"
            f"<td>{html.escape(row['appliesTo'])}</td>"
            f"<td>{html.escape(row['status'])}</td>"
            "</tr>"
        )
    return (
        '<table class="conn-table product-requirements"><thead><tr>'
        "<th>Requirement</th><th>Applies to</th><th>Status</th>"
        f"</tr></thead><tbody>{''.join(body)}</tbody></table>"
    )


def _services_table(rows: list[dict[str, Any]]) -> str:
    body = []
    for row in rows:
        body.append(
            "<tr>"
            f"<td>{html.escape(row['name'])}</td>"
            f"<td>{html.escape(row['versionPinned'])}</td>"
            f"<td>{html.escape(str(row['currentVersion']))}</td>"
            f"<td>{html.escape(row['setup'])}</td>"
            f"<td>{html.escape(str(row['requirementsMet']))}</td>"
            "</tr>"
        )
    return (
        '<table class="conn-table product-services"><thead><tr>'
        "<th>Definition</th><th>Version pinned</th><th>Current version</th><th>Setup</th><th>Requirements met</th>"
        f"</tr></thead><tbody>{''.join(body)}</tbody></table>"
    )


def build_product_page(
    sdp: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
    *,
    workspace_config: dict[str, Any] | None = None,
    workspace_root: Path | None = None,
) -> dict[str, Any] | None:
    if sdp.get("type") != "software_deployment_pattern":
        return None
    evaluated = evaluate_product_requirements(
        sdp,
        catalog,
        groups,
        active_group_ids,
        require_disposition,
        workspace_config=workspace_config,
        workspace_root=workspace_root,
    )
    if not evaluated["consumed"]:
        return None
    sdp_uid = _text(sdp.get("uid"))
    components = []
    diagram_parts = []
    for component in placed_components(sdp, catalog):
        runs_on = _text(component.get("runsOn"))
        if runs_on not in evaluated["consumed"]:
            components.append({"uid": _text(component.get("uid")), "name": _text(component.get("name")), "hostedOnHtml": ""})
            continue
        state = evaluated["pins"][runs_on]
        definition = state["definition"]
        current = deployment_pattern.display_version(definition.get("definitionVersion")) if definition.get("definitionVersion") else ""
        href = hosted_on_href(
            runs_on,
            sdp_uid,
            state["setupId"] if state["valid"] else "",
            state["recordedVersion"],
            current,
            invalid=state["invalid"],
        )
        line = f"hosted on {_text(definition.get('name')) or runs_on}"
        link = f'<a class="hosted-on" href="{html.escape(href)}">{html.escape(line)}</a>'
        components.append(
            {
                "uid": _text(component.get("uid")),
                "name": _text(component.get("name")),
                "hostedOnHtml": link,
                "definitionUid": runs_on,
            }
        )
        pattern_html = pattern_for_pin(
            definition,
            state["snapshot"],
            state["setupId"] if state["valid"] else "",
            catalog,
            invalid=state["invalid"],
        )
        diagram_parts.append(
            '<div class="consumer-definition">'
            f'<div class="consumer-definition-name">{html.escape(_text(definition.get("name")) or runs_on)}</div>'
            f"{link}"
            f'<div class="consumer-component">{html.escape(_text(component.get("name")))}</div>'
            f"{pattern_html}"
            "</div>"
        )

    # Service group substrate and exposedThrough lines.
    group_lines = []
    chains = exposure.resolve_pattern_exposure(sdp, catalog)
    for index, group in enumerate(sdp.get("serviceGroups") or []):
        if not isinstance(group, dict):
            continue
        for uid in _uid_list(group.get("substrate")):
            if uid not in evaluated["pins"]:
                continue
            state = evaluated["pins"][uid]
            definition = state["definition"]
            current = deployment_pattern.display_version(definition.get("definitionVersion")) if definition.get("definitionVersion") else ""
            href = hosted_on_href(uid, sdp_uid, state["setupId"] if state["valid"] else "", state["recordedVersion"], current, invalid=state["invalid"])
            line = f"hosted on {_text(definition.get('name')) or uid}"
            group_lines.append(
                {
                    "group": _text(group.get("name")),
                    "kind": "substrate",
                    "html": f'<a class="hosted-on" href="{html.escape(href)}">{html.escape(line)}</a>',
                }
            )
        chain = chains[index] if index < len(chains) else []
        for uid in chain:
            if uid not in evaluated["pins"]:
                continue
            state = evaluated["pins"][uid]
            definition = state["definition"]
            current = deployment_pattern.display_version(definition.get("definitionVersion")) if definition.get("definitionVersion") else ""
            href = hosted_on_href(uid, sdp_uid, state["setupId"] if state["valid"] else "", state["recordedVersion"], current, invalid=state["invalid"])
            line = f"hosted on {_text(definition.get('name')) or uid}"
            link = f'<a class="hosted-on" href="{html.escape(href)}">{html.escape(line)}</a>'
            group_lines.append({"group": _text(group.get("name")), "kind": "exposedThrough", "html": link})
            pattern_html = pattern_for_pin(
                definition, state["snapshot"], state["setupId"] if state["valid"] else "", catalog, invalid=state["invalid"]
            )
            diagram_parts.append(
                '<div class="consumer-definition edge">'
                f'<div class="consumer-definition-name">{html.escape(_text(definition.get("name")) or uid)}</div>'
                f"{link}{pattern_html}</div>"
            )

    requirements_html = ""
    if evaluated["showRequirements"]:
        requirements_html = (
            '<section class="section-card product-requirements-section"><h3>Requirements</h3>'
            + _requirements_table(evaluated["requirements"])
            + f'<div class="product-gap-count">{html.escape(evaluated["gapLine"])}</div></section>'
        )
    services_html = (
        '<section class="section-card product-services-section"><h3>Services used</h3>'
        + _services_table(evaluated["services"])
        + "".join(f'<div class="product-pin-note">{html.escape(note)}</div>' for note in evaluated["notes"])
        + "</section>"
    )
    hosted_html = "".join(
        f'<div class="hosted-on-row"><div>{html.escape(item["name"])}</div>{item["hostedOnHtml"]}</div>'
        for item in components
        if item.get("hostedOnHtml")
    )
    return {
        "components": components,
        "hostedOnHtml": hosted_html,
        "diagramHtml": '<div class="consumer-diagram">' + "".join(diagram_parts) + "</div>",
        "groupLines": group_lines,
        "requirementsHtml": requirements_html,
        "servicesHtml": services_html,
        "requirements": evaluated["requirements"],
        "gapLine": evaluated["gapLine"],
        "services": evaluated["services"],
        "notes": evaluated["notes"],
    }


def build_consumer_view(
    definition: dict[str, Any],
    sdp: dict[str, Any],
    product_page: dict[str, Any] | None,
) -> dict[str, Any]:
    uid = _text(definition.get("uid"))
    product_uid = _text(sdp.get("uid"))
    if not product_page:
        return {"consumes": False, "note": f"Product {product_uid} does not consume this definition"}
    consumed = any(row.get("uid") == uid for row in product_page.get("services") or [])
    if not consumed:
        return {"consumes": False, "note": f"Product {product_uid} does not consume this definition"}
    pin = pin_for(sdp, uid)
    setup_id = _text((pin or {}).get("setup"))
    if not setup_id:
        return {"consumes": True, "setup": "", "highlight": False}
    product_name = _text(sdp.get("name"))
    shown_version = ""
    setup_name = setup_id
    for row in product_page.get("services") or []:
        if row.get("uid") != uid:
            continue
        pinned = row.get("versionPinned")
        shown_version = row.get("currentVersion") if pinned == "- (follows current)" else pinned
        if shown_version == "-":
            shown_version = ""
    pin_version = _text((pin or {}).get("version"))
    snapshot = version_snapshot(definition, pin_version or None)
    for setup in snapshot.get("setups") or []:
        if _text(setup.get("id")) == setup_id:
            setup_name = _text(setup.get("name")) or setup_id
    if snapshot.get("shownVersion"):
        shown_version = snapshot["shownVersion"]
    gaps = []
    definition_name = _text(definition.get("name")) or uid
    for row in product_page.get("requirements") or []:
        if row.get("status") != "Gap":
            continue
        target = f"{definition_name} {shown_version}, {setup_name}".replace("  ", " ").strip()
        if not shown_version:
            target = f"{definition_name}, {setup_name}"
        gaps.append(f"Gap: {row['label']} is met neither by {product_name} nor by {target}")
    return {
        "consumes": True,
        "highlight": True,
        "setup": setup_id,
        "productName": product_name,
        "productUid": product_uid,
        "pinnedBy": f"Pinned by {product_name}",
        "requirementsTitle": f"Requirements of {product_name}",
        "requirementsHtml": _requirements_table(product_page.get("requirements") or []),
        "gaps": gaps,
        "savedSetup": setup_id,
        "savedVersion": pin_version,
        "earlier": bool(snapshot.get("earlier") and not snapshot.get("fallback")),
        "currentVersion": deployment_pattern.display_version(definition.get("definitionVersion"))
        if definition.get("definitionVersion")
        else "",
        "shownVersion": snapshot.get("shownVersion") or "",
        "notes": list(snapshot.get("notes") or []),
    }


def version_views_for_definition(
    definition: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    groups: dict[str, dict[str, Any]],
    active_group_ids: set[str],
    require_disposition: bool,
    *,
    path: Path | None = None,
    workspace_config: dict[str, Any] | None = None,
    workspace_root: Path | None = None,
) -> dict[str, Any]:
    """Earlier changelog versions as definition-page snapshots for click-through."""
    views: dict[str, Any] = {}
    current = definition.get("definitionVersion")
    for entry in definition.get("changelog") or []:
        if not isinstance(entry, dict) or not _text(entry.get("version")):
            continue
        version = deployment_pattern.display_version(entry.get("version"))
        if current and versions_equal(version, current):
            continue
        snapshot = version_snapshot(definition, version)
        view = snapshot_object(definition, snapshot)
        page = deployment_pattern.build_definition_page(
            view,
            catalog,
            groups,
            active_group_ids,
            require_disposition,
            path=path,
            workspace_config=workspace_config,
            workspace_root=workspace_root,
        )
        views[version] = {
            "fallback": bool(snapshot.get("fallback")),
            "shownVersion": snapshot.get("shownVersion") or version,
            "notes": list(snapshot.get("notes") or []),
            "page": page,
        }
    return views


def consumer_diagram_content(
    sdp: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    definition_uid: str,
    *,
    workspace_config: dict[str, Any] | None = None,
    workspace_root: Path | None = None,
) -> dict[str, Any] | None:
    """Hosted-on link and pattern lines for one consumed definition in a product diagram."""
    definition = catalog.get(definition_uid)
    consumed = consumption_links(sdp, catalog, workspace_config=workspace_config, workspace_root=workspace_root)
    if definition_uid not in consumed or not isinstance(definition, dict):
        return None
    pin = pin_for(sdp, definition_uid)
    valid = pin_is_valid(sdp, definition, pin, set(consumed))
    recorded_version = _text((pin or {}).get("version"))
    recorded_setup = _text((pin or {}).get("setup"))
    current = deployment_pattern.display_version(definition.get("definitionVersion")) if definition.get("definitionVersion") else ""
    if not valid:
        snapshot = version_snapshot(definition, definition.get("definitionVersion"))
        setup_id = ""
    else:
        snapshot = version_snapshot(definition, recorded_version or None)
        setup_id = recorded_setup
    href = hosted_on_href(
        definition_uid,
        _text(sdp.get("uid")),
        setup_id if valid else "",
        recorded_version,
        current,
        invalid=not valid,
    )
    view = snapshot_object(definition, snapshot)
    lines: list[str] = []
    if deployment_pattern.carries_deployment_pattern(view):
        pattern = view.get("deploymentPattern") if isinstance(view.get("deploymentPattern"), dict) else {}
        if setup_id and valid:
            variant = None
            for item in pattern.get("patternVariants") or []:
                if isinstance(item, dict) and _text(item.get("setup")) == setup_id:
                    variant = item
            pattern = deployment_pattern.apply_pattern_variant(pattern, variant, deployment_pattern._internal_index(view))
        host_kind = pattern.get("hostKind")
        lines.append(f"Host kind: {str(host_kind).replace('_', ' ')}" if host_kind else "Host kind: not stated")
        zones = [zone for zone in (pattern.get("networkZones") or []) if isinstance(zone, dict)]
        members_by_zone: dict[str, list[str]] = {str(zone.get("id")): [] for zone in zones}
        unzoned: list[str] = []
        for group in pattern.get("serviceGroups") or []:
            if not isinstance(group, dict):
                continue
            labels = []
            zone_for_group = ""
            for member in group.get("members") or []:
                if not isinstance(member, dict):
                    continue
                labels.append(deployment_pattern._member_label(member, view, catalog))
                zone_for_group = str(member.get("networkZone") or zone_for_group)
            text = f"{group.get('name')}: {' | '.join(labels)}" if labels else str(group.get("name") or "")
            if zone_for_group and zone_for_group in members_by_zone:
                members_by_zone[zone_for_group].append(text)
            else:
                unzoned.append(text)
        for zone in zones:
            title = str(zone.get("name") or zone.get("id") or "")
            if zone.get("tier"):
                title = f"{title} ({zone['tier']})"
            lines.append(title)
            lines.extend(members_by_zone.get(str(zone.get("id"))) or [])
        if unzoned:
            lines.append("No zone")
            lines.extend(unzoned)
        for item in pattern.get("externalInteractions") or []:
            if isinstance(item, dict):
                lines.append(f"{item.get('purpose')} ({item.get('protocol')})")
    return {
        "href": href,
        "line": f"hosted on {_text(definition.get('name')) or definition_uid}",
        "patternLines": lines,
    }
