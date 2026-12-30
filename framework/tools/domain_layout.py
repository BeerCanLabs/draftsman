"""Shared helpers for capability domain labels and pattern diagram order.

Domain objects and diagram_layout objects are deprecated. A capability carries
its domain as ``domainLabel``; a software deployment pattern carries box order
as ``diagramOrder``. Legacy objects still load. Inline values win when both
exist.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

UNASSIGNED_DOMAIN_ID = "domain.unassigned"
UNASSIGNED_DOMAIN_NAME = "Unassigned"
PICTOGRAM_KEYS = frozenset({
    "analytics", "compute", "data", "identity", "integration", "network",
    "observability", "security", "delivery", "ai", "testing", "generic",
})
IMAGE_SUFFIXES = (".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp")
DOMAIN_LABEL_KEYS = frozenset({"name", "icon"})
LAYOUT_VIEWS = ("logical", "deployment")


def trimmed_name(value: Any) -> str:
    return str(value or "").strip()


def domain_label_of(capability: dict[str, Any]) -> dict[str, Any] | None:
    label = capability.get("domainLabel")
    if not isinstance(label, dict):
        return None
    name = trimmed_name(label.get("name"))
    if not name:
        return None
    result: dict[str, Any] = {"name": name}
    icon = label.get("icon")
    if isinstance(icon, str) and icon.strip():
        result["icon"] = icon.strip()
    return result


def legacy_domain_uid(capability: dict[str, Any]) -> str:
    return str(capability.get("domain") or "").strip()


def resolved_domain_name(capability: dict[str, Any], registry: dict[str, dict[str, Any]]) -> str | None:
    """Inline domainLabel wins; otherwise the legacy domain object's name."""
    label = domain_label_of(capability)
    if label:
        return label["name"]
    domain_uid = legacy_domain_uid(capability)
    if not domain_uid:
        return None
    domain = registry.get(domain_uid) or {}
    name = trimmed_name(domain.get("name"))
    return name or domain_uid


def domain_label_disagrees(label: dict[str, Any], domain: dict[str, Any]) -> bool:
    """Exact comparison of name and icon; two absent icons agree."""
    if trimmed_name(label.get("name")) != trimmed_name(domain.get("name")):
        return True
    label_icon = label.get("icon")
    domain_icon = domain.get("icon")
    label_absent = label_icon is None or (isinstance(label_icon, str) and not label_icon.strip())
    domain_absent = domain_icon is None or (isinstance(domain_icon, str) and not str(domain_icon).strip())
    if label_absent and domain_absent:
        return False
    if label_absent or domain_absent:
        return True
    return str(label_icon) != str(domain_icon)


def looks_like_image_path(value: str) -> bool:
    lowered = value.lower()
    return "/" in value or "\\" in value or lowered.endswith(IMAGE_SUFFIXES)


def rewrite_icon_to_workspace(
    icon: Any,
    *,
    domain_file: Path,
    workspace_root: Path,
) -> Any:
    """Rewrite a folder-relative image path so it is relative to the workspace root."""
    if not isinstance(icon, str):
        return icon
    value = icon.strip()
    if not value or not looks_like_image_path(value):
        return icon
    folder_candidate = (domain_file.parent / value)
    try:
        folder_resolved = folder_candidate.resolve()
        workspace_resolved = workspace_root.resolve()
    except OSError:
        return icon
    if folder_candidate.is_file() and (
        folder_resolved == workspace_resolved or workspace_resolved in folder_resolved.parents
    ):
        try:
            return folder_resolved.relative_to(workspace_resolved).as_posix()
        except ValueError:
            return icon
    workspace_candidate = workspace_root / value
    if workspace_candidate.is_file():
        return Path(value).as_posix() if not Path(value).is_absolute() else icon
    return icon


def layout_entries(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    entries: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, dict) and item.get("ref") is not None and item.get("position") is not None:
            entries.append({"ref": item.get("ref"), "position": item.get("position")})
    return entries


def diagram_order_of(pattern: dict[str, Any]) -> dict[str, list[dict[str, Any]]] | None:
    order = pattern.get("diagramOrder")
    if not isinstance(order, dict):
        return None
    return {view: layout_entries(order.get(view)) for view in LAYOUT_VIEWS if view in order}


def layout_lists_of(layout: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    return {view: layout_entries(layout.get(view)) for view in LAYOUT_VIEWS}


def diagram_order_disagrees(order: dict[str, Any], layout: dict[str, Any]) -> bool:
    """True when the inline diagramOrder is not the same as the legacy layout lists."""
    inline = diagram_order_of({"diagramOrder": order}) or {}
    legacy = layout_lists_of(layout)
    for view in LAYOUT_VIEWS:
        if view in inline:
            if inline[view] != legacy.get(view, []):
                return True
        elif legacy.get(view):
            # Inline order replaces the whole legacy layout: a missing view is
            # not filled from the legacy file, so the two disagree.
            return True
    return False


def format_domain_label(label: dict[str, Any]) -> str:
    name = trimmed_name(label.get("name"))
    icon = label.get("icon")
    if isinstance(icon, str) and icon.strip():
        return f"{{name: {name}, icon: {icon.strip()}}}"
    return f"{{name: {name}}}"


def tile_id_for_name(name: str) -> str:
    return f"label:{name}"
