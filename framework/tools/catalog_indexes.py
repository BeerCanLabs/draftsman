from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

TOOLS_ROOT = Path(__file__).resolve().parent
if str(TOOLS_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT))

from domain_layout import resolved_domain_name, tile_id_for_name, UNASSIGNED_DOMAIN_ID  # noqa: E402


def build_domain_capability_index(registry: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Derive domain/capability relationships from domainLabel, then legacy capability.domain.

    The authored source of record is the capability object. Domain objects do not
    need to repeat capability membership; this function creates the optimized
    read model used by the browser, AI indexes, and future validators.
    """
    capabilities = {
        uid: obj
        for uid, obj in registry.items()
        if obj.get("type") == "capability"
    }

    domain_capabilities: dict[str, list[str]] = {}
    capability_domain: dict[str, str] = {}
    unassigned: list[str] = []

    for capability_uid, capability in capabilities.items():
        name = resolved_domain_name(capability, registry)
        if name:
            tile_id = tile_id_for_name(name)
            capability_domain[capability_uid] = tile_id
            domain_capabilities.setdefault(tile_id, []).append(capability_uid)
        else:
            unassigned.append(capability_uid)
            capability_domain[capability_uid] = UNASSIGNED_DOMAIN_ID

    def capability_sort_key(uid: str) -> tuple[str, str]:
        capability = capabilities.get(uid, {})
        return (str(capability.get("name") or "").lower(), uid)

    for capability_uids in domain_capabilities.values():
        capability_uids.sort(key=capability_sort_key)
    unassigned.sort(key=capability_sort_key)

    return {
        "domainCapabilities": domain_capabilities,
        "capabilityDomain": dict(sorted(capability_domain.items())),
        "unassignedCapabilities": unassigned,
    }
