#!/usr/bin/env python3
"""Per-module registration identity, cache folders and load rules.

A module registration is a product_registration whose kind is service_definition
or reference_architecture. It is identified by repository plus sdpManifest.path,
the module's own .draft folder. Several registrations may share one repository.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

KIND_PRODUCT = "product"
KIND_SERVICE_DEFINITION = "service_definition"
KIND_REFERENCE_ARCHITECTURE = "reference_architecture"
MODULE_KINDS = (KIND_SERVICE_DEFINITION, KIND_REFERENCE_ARCHITECTURE)
KINDS = (KIND_PRODUCT, *MODULE_KINDS)
DEFINITION_TYPES = ("runtime_service", "data_store_service", "network_service", "host")
DEFINITION_FILE = "definition.yaml"
REFERENCE_ARCHITECTURE_FILE = "reference-architecture.yaml"
CACHE_ROOT = Path(".draft") / "external_sdps"
RESERVED_FIRST_FOLDERS = ("catalog", "sdp.yaml")
MISSING_PATH_MESSAGE = "kind {kind} requires sdpManifest.path, the module .draft folder"
EMPTY_HANDOVER_MESSAGE = "handover.uids must list exactly one uid"
REMOVED_MARKER = "removed"
HANDOVER_DIFFERS = (
    "HANDOVER {uid} synced copy differs from the central copy; the synced copy is now effective"
)
DRIFT_MESSAGE = "DRIFT {uid} central copy differs from the copy synced by {name}"
REMOVED_BY_OWNER = '{uid} was removed by its owning registration "{name}"'


def registration_kind(registration: Mapping[str, Any] | None) -> str:
    """product when kind is absent; otherwise the declared kind."""
    if not isinstance(registration, Mapping):
        return KIND_PRODUCT
    kind = registration.get("kind")
    if kind in (None, ""):
        return KIND_PRODUCT
    return str(kind)


def is_module_kind(kind: str) -> bool:
    return kind in MODULE_KINDS


def is_module_registration(registration: Mapping[str, Any] | None) -> bool:
    return is_module_kind(registration_kind(registration))


def manifest_path(registration: Mapping[str, Any] | None) -> str | None:
    if not isinstance(registration, Mapping):
        return None
    manifest = registration.get("sdpManifest")
    if not isinstance(manifest, Mapping):
        return None
    path = manifest.get("path")
    if path is None:
        return None
    text = str(path)
    return text if text else None


def cache_folder_name(module_path: str) -> str:
    """Replace only each '/' with '__'. Hyphens and every other character stay."""
    folder = module_path[: -len("/.draft")] if module_path.endswith("/.draft") else module_path
    return folder.replace("/", "__")


def module_manifest_name(kind: str) -> str:
    if kind == KIND_REFERENCE_ARCHITECTURE:
        return REFERENCE_ARCHITECTURE_FILE
    return DEFINITION_FILE


def module_manifest_repo_path(module_path: str, kind: str) -> str:
    return f"{module_path.rstrip('/')}/{module_manifest_name(kind)}"


def module_cache_dir(workspace: Path, repository_slug: str, module_path: str) -> Path:
    return workspace / CACHE_ROOT / repository_slug / cache_folder_name(module_path)


def module_cache_file(workspace: Path, repository_slug: str, module_path: str, kind: str) -> Path:
    return module_cache_dir(workspace, repository_slug, module_path) / module_manifest_name(kind)


def path_problem(path: Any) -> str | None:
    """Why a module sdpManifest.path is invalid, or None when it is a module .draft folder."""
    if not isinstance(path, str) or not path:
        return "sdpManifest.path must be a non-empty string"
    if "\\" in path:
        return "sdpManifest.path must be a POSIX path"
    if path.startswith("/") or path.endswith("/"):
        return "sdpManifest.path must not start or end with /"
    if path == ".draft":
        return "sdpManifest.path must be a module .draft folder, not the repository root .draft"
    if not path.endswith("/.draft"):
        return "sdpManifest.path must end in /.draft"
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return "sdpManifest.path must not contain empty, '.' or '..' segments"
    if parts[0] in RESERVED_FIRST_FOLDERS:
        return f"sdpManifest.path must not start with {parts[0]}"
    return None


def handover_uids(registration: Mapping[str, Any] | None) -> list[str] | None:
    """None when handover is absent. A list (possibly empty) when handover is present."""
    if not isinstance(registration, Mapping) or "handover" not in registration:
        return None
    handover = registration.get("handover")
    if not isinstance(handover, Mapping):
        return []
    uids = handover.get("uids")
    if not isinstance(uids, list):
        return []
    return [str(uid) for uid in uids]


def handover_uid(registration: Mapping[str, Any] | None) -> str | None:
    """The one handover uid when the record lists exactly one non-empty uid."""
    uids = handover_uids(registration)
    if uids is None or len(uids) != 1 or not uids[0]:
        return None
    return uids[0]


def load_registrations(workspace: Path) -> list[tuple[Path, dict[str, Any]]]:
    catalog = workspace / "catalog"
    if not catalog.exists():
        return []
    found: list[tuple[Path, dict[str, Any]]] = []
    for path in sorted(catalog.rglob("*")):
        if path.suffix not in (".yaml", ".yml") or not path.is_file():
            continue
        try:
            docs = list(yaml.safe_load_all(path.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            continue
        for data in docs:
            for doc in data if isinstance(data, list) else [data]:
                if isinstance(doc, dict) and doc.get("type") == "product_registration":
                    found.append((path, doc))
    return found


def github_url_key(url: Any) -> str | None:
    text = str(url or "").strip()
    lowered = text.lower()
    for prefix in ("https://github.com/", "http://github.com/", "https://www.github.com/",
                   "ssh://git@github.com/", "git@github.com:"):
        if lowered.startswith(prefix):
            rest = text[len(prefix):]
            rest = rest[:-4] if rest.lower().endswith(".git") else rest
            rest = rest.strip("/")
            if "/" in rest:
                owner, name = rest.split("/", 1)
                if owner and name and "/" not in name:
                    return f"{owner}/{name}".lower()
    return None


def registration_repository(registration: Mapping[str, Any]) -> str | None:
    repo = registration.get("repository") if isinstance(registration.get("repository"), Mapping) else {}
    return github_url_key(repo.get("url") if isinstance(repo, Mapping) else None)


def claimed_module_folders(workspace: Path) -> dict[tuple[str, str], dict[str, Any]]:
    """(repository slug, cache folder name) -> the module registration that owns it."""
    claimed: dict[tuple[str, str], dict[str, Any]] = {}
    for _, registration in load_registrations(workspace):
        if not is_module_registration(registration):
            continue
        repository = registration_repository(registration)
        path = manifest_path(registration)
        if not repository or not path or path_problem(path):
            continue
        slug = repository.replace("/", "__")
        claimed[(slug, cache_folder_name(path))] = registration
    return claimed


def cache_relative_parts(path: Path, workspace: Path) -> tuple[str, ...] | None:
    try:
        relative = path.resolve().relative_to((workspace / CACHE_ROOT).resolve())
    except ValueError:
        return None
    return relative.parts


def orphaned_module_cache_dirs(workspace: Path) -> list[Path]:
    cache = workspace / CACHE_ROOT
    if not cache.is_dir():
        return []
    claimed = claimed_module_folders(workspace)
    orphaned: list[Path] = []
    for repo_dir in sorted(p for p in cache.iterdir() if p.is_dir()):
        slug = repo_dir.name
        for child in sorted(p for p in repo_dir.iterdir() if p.is_dir()):
            if child.name == "catalog":
                continue
            if (slug, child.name) not in claimed:
                orphaned.append(child)
    return orphaned


def cache_file_is_loaded(path: Path, workspace: Path) -> bool:
    """False for files inside an orphaned module cache folder."""
    parts = cache_relative_parts(path, workspace)
    if not parts or len(parts) < 2:
        return True
    slug, second = parts[0], parts[1]
    if second in ("catalog",) or second.endswith(".yaml") or second.endswith(".yml"):
        return True
    claimed = claimed_module_folders(workspace)
    return (slug, second) in claimed


def filter_loaded_cache_files(files: Iterable[Path], workspace: Path) -> list[Path]:
    return [path for path in files if cache_file_is_loaded(path, workspace)]


def parse_single_mapping(path: str, text: str, noun: str) -> dict[str, Any]:
    """One YAML document whose root is a mapping. Lists, wrappers of several objects, empty files fail."""
    try:
        docs = list(yaml.safe_load_all(text))
    except yaml.YAMLError as exc:
        raise ValueError(f"{path} is not valid YAML: {exc}") from exc
    if len(docs) != 1 or not isinstance(docs[0], dict) or not docs[0]:
        raise ValueError(f"{path} must hold exactly one {noun}")
    data = docs[0]
    # A mapping that only wraps the object (no type of its own, one nested mapping) is refused.
    if "type" not in data:
        raise ValueError(f"{path} must hold exactly one {noun}")
    return data


def definition_refusal(path: str, data: Mapping[str, Any]) -> str | None:
    kind = data.get("type")
    if kind not in DEFINITION_TYPES:
        return f"{path} must hold exactly one service definition"
    if data.get("serviceRole") != "definition":
        return f"{path} must declare serviceRole: definition"
    if not data.get("uid"):
        return f"{path}: uid is required"
    return None


def reference_architecture_refusal(path: str, data: Mapping[str, Any]) -> str | None:
    if data.get("type") != "reference_architecture":
        return f"{path} must hold exactly one reference architecture"
    if not data.get("uid"):
        return f"{path}: uid is required"
    return None


def load_workspace_config(workspace: Path) -> dict[str, Any]:
    path = workspace / ".draft" / "workspace.yaml"
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def read_mapping(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return None
    return data if isinstance(data, dict) else None


def registration_cache_dir(workspace: Path, registration: Mapping[str, Any]) -> Path | None:
    repository = registration_repository(registration)
    path = manifest_path(registration)
    if not repository or not path or path_problem(path):
        return None
    return module_cache_dir(workspace, repository.replace("/", "__"), path)


def cached_module_object(workspace: Path, registration: Mapping[str, Any]) -> dict[str, Any] | None:
    folder = registration_cache_dir(workspace, registration)
    if folder is None or not folder.is_dir():
        return None
    kind = registration_kind(registration)
    expected = folder / module_manifest_name(kind)
    data = read_mapping(expected)
    if data and data.get("uid"):
        return data
    for path in sorted(folder.glob("*.y*ml")):
        loaded = read_mapping(path)
        if loaded and loaded.get("uid"):
            return loaded
    return None


def cached_module_uid(workspace: Path, registration: Mapping[str, Any]) -> str | None:
    obj = cached_module_object(workspace, registration)
    return str(obj["uid"]) if obj and obj.get("uid") else None


def removed_marker_path(workspace: Path, registration: Mapping[str, Any]) -> Path | None:
    folder = registration_cache_dir(workspace, registration)
    return None if folder is None else folder / REMOVED_MARKER


def removed_module_uid(workspace: Path, registration: Mapping[str, Any]) -> str | None:
    marker = removed_marker_path(workspace, registration)
    if marker is None or not marker.is_file():
        return None
    text = marker.read_text(encoding="utf-8").strip()
    return text or None


def write_removed_marker(workspace: Path, registration: Mapping[str, Any], uid: str) -> Path:
    folder = registration_cache_dir(workspace, registration)
    if folder is None:
        raise ValueError("registration has no module cache folder")
    folder.mkdir(parents=True, exist_ok=True)
    marker = folder / REMOVED_MARKER
    marker.write_text(uid + "\n", encoding="utf-8")
    return marker


def catalog_objects(workspace: Path) -> list[tuple[Path, dict[str, Any]]]:
    catalog = workspace / "catalog"
    if not catalog.exists():
        return []
    found: list[tuple[Path, dict[str, Any]]] = []
    for path in sorted(catalog.rglob("*")):
        if path.suffix not in (".yaml", ".yml") or not path.is_file():
            continue
        try:
            docs = list(yaml.safe_load_all(path.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            continue
        for data in docs:
            for doc in data if isinstance(data, list) else [data]:
                if isinstance(doc, dict):
                    found.append((path, doc))
    return found


def find_central_object(workspace: Path, uid: str) -> tuple[Path, dict[str, Any]] | None:
    matches = [(path, obj) for path, obj in catalog_objects(workspace) if str(obj.get("uid") or "") == uid]
    if not matches:
        return None
    return matches[0]


def central_files_for_uid(workspace: Path, uid: str) -> list[Path]:
    return [path for path, obj in catalog_objects(workspace) if str(obj.get("uid") or "") == uid]


def object_is_definition(obj: Mapping[str, Any], path: Path, workspace: Path) -> bool:
    import deployment_pattern

    return deployment_pattern.effective_service_role(
        dict(obj), path, load_workspace_config(workspace), workspace
    ) == "definition"


def normalize_for_handover_compare(
    obj: Mapping[str, Any],
    path: Path | None,
    workspace: Path,
    *,
    central: bool,
) -> dict[str, Any]:
    data = dict(obj)
    data.pop("_source", None)
    if central and path is not None and data.get("type") in DEFINITION_TYPES:
        if data.get("serviceRole") in (None, "") and object_is_definition(data, path, workspace):
            data["serviceRole"] = "definition"
    return data


def parsed_objects_differ(
    left: Mapping[str, Any],
    right: Mapping[str, Any],
    workspace: Path,
    left_path: Path | None = None,
    right_path: Path | None = None,
    *,
    left_central: bool = False,
    right_central: bool = False,
) -> bool:
    return normalize_for_handover_compare(left, left_path, workspace, central=left_central) != (
        normalize_for_handover_compare(right, right_path, workspace, central=right_central)
    )


def live_module_registrations(workspace: Path) -> list[tuple[Path, dict[str, Any]]]:
    found: list[tuple[Path, dict[str, Any]]] = []
    for path, registration in load_registrations(workspace):
        if is_module_registration(registration):
            found.append((path, registration))
    return found


def same_registration(left: Mapping[str, Any] | None, right: Mapping[str, Any] | None) -> bool:
    """True when two registrations are the same module, by uid or by repository plus path."""
    if not isinstance(left, Mapping) or not isinstance(right, Mapping):
        return False
    left_uid, right_uid = str(left.get("uid") or ""), str(right.get("uid") or "")
    if left_uid and right_uid and left_uid == right_uid:
        return True
    left_repo, right_repo = registration_repository(left), registration_repository(right)
    left_path, right_path = manifest_path(left), manifest_path(right)
    return bool(left_repo and left_path and left_repo == right_repo and left_path == right_path)


def registration_label(registration: Mapping[str, Any]) -> str:
    return str(registration.get("name") or registration.get("uid") or "")


def handover_owner_names(workspace: Path) -> dict[str, str]:
    """UID -> first registration name that lists it in handover.uids."""
    owners: dict[str, str] = {}
    for _, registration in live_module_registrations(workspace):
        uid = handover_uid(registration)
        if uid and uid not in owners:
            owners[uid] = registration_label(registration)
    return owners


def other_registration_owner(
    workspace: Path,
    uid: str,
    registration: Mapping[str, Any] | None,
) -> str | None:
    """Name of another live registration that already claims or holds ``uid``."""
    if not uid:
        return None
    for _, other in live_module_registrations(workspace):
        if same_registration(other, registration):
            continue
        if handover_uid(other) == uid:
            return registration_label(other)
        held = cached_module_uid(workspace, other) or removed_module_uid(workspace, other)
        if held == uid:
            return registration_label(other)
    return None


def held_module_uids(workspace: Path) -> dict[str, dict[str, Any]]:
    """UID -> registration that currently holds it in cache or as a removal tombstone."""
    held: dict[str, dict[str, Any]] = {}
    claimed = claimed_module_folders(workspace)
    for registration in claimed.values():
        uid = cached_module_uid(workspace, registration) or removed_module_uid(workspace, registration)
        if uid:
            held[uid] = registration
    return held


def superseded_central_uids(workspace: Path) -> set[str]:
    """Central catalog uids that must not load: a live module cache or tombstone holds them."""
    return set(held_module_uids(workspace))


def removed_uid_owners(workspace: Path) -> dict[str, str]:
    """UID -> registration name when the owning module explicitly deleted the definition."""
    owners: dict[str, str] = {}
    claimed = claimed_module_folders(workspace)
    for registration in claimed.values():
        if cached_module_uid(workspace, registration):
            continue
        uid = removed_module_uid(workspace, registration)
        if uid:
            owners[uid] = str(registration.get("name") or registration.get("uid"))
    return owners


def kept_handover_central_file(workspace: Path, path: Path, uid: str) -> bool:
    """True when this catalog file is the kept central copy of a handed-over or held uid.

    The central file stays in place after a successful sync, including after the
    handover record is removed while the registration still holds the cache.
    """
    handover = handover_owner_names(workspace)
    removed = removed_uid_owners(workspace)
    held = held_module_uids(workspace)
    if uid not in handover and uid not in removed and uid not in held:
        return False
    files = central_files_for_uid(workspace, uid)
    return len(files) == 1 and files[0].resolve() == path.resolve()


def catalog_file_uid(path: Path) -> str | None:
    data = read_mapping(path)
    if data and data.get("uid"):
        return str(data["uid"])
    return None


def is_superseded_central_file(path: Path, workspace: Path) -> bool:
    try:
        path.resolve().relative_to((workspace / "catalog").resolve())
    except ValueError:
        return False
    uid = catalog_file_uid(path)
    return bool(uid) and uid in superseded_central_uids(workspace)


def filter_loaded_workspace_files(files: Iterable[Path], workspace: Path) -> list[Path]:
    """Drop orphaned module caches and central files superseded by a module copy or tombstone."""
    loaded = filter_loaded_cache_files(files, workspace)
    superseded = superseded_central_uids(workspace)
    if not superseded:
        return loaded
    kept: list[Path] = []
    for path in loaded:
        if is_superseded_central_file(path, workspace):
            continue
        kept.append(path)
    return kept


def first_sync_after_handover(workspace: Path, registration: Mapping[str, Any]) -> bool:
    if not handover_uid(registration):
        return False
    if cached_module_uid(workspace, registration):
        return False
    if removed_module_uid(workspace, registration):
        return False
    return True


def handover_content_warning(
    workspace: Path,
    registration: Mapping[str, Any],
    synced: Mapping[str, Any],
) -> str | None:
    uid = handover_uid(registration)
    if not uid or str(synced.get("uid") or "") != uid:
        return None
    found = find_central_object(workspace, uid)
    if found is None:
        return None
    path, central = found
    if parsed_objects_differ(
        synced, central, workspace, None, path, left_central=False, right_central=True
    ):
        return HANDOVER_DIFFERS.format(uid=uid)
    return None


def handover_drift_warnings(
    workspace: Path,
    previous_centrals: Mapping[str, Mapping[str, Any] | None] | None = None,
) -> list[str]:
    """DRIFT warnings for handed-over uids whose central copy differs from the synced copy.

    ``previous_centrals`` maps uid to the central object before the change under review,
    or None when that uid had no central file. When it is given, a rename that keeps the
    same parsed content is not drift, and a change that does not touch the central copy
    is not drift.
    """
    warnings: list[str] = []
    for _, registration in live_module_registrations(workspace):
        uid = handover_uid(registration)
        if not uid:
            continue
        synced = cached_module_object(workspace, registration)
        if not synced or str(synced.get("uid") or "") != uid:
            continue
        if removed_module_uid(workspace, registration):
            continue
        found = find_central_object(workspace, uid)
        name = str(registration.get("name") or registration.get("uid"))
        current = None if found is None else found[1]
        current_path = None if found is None else found[0]
        differs = current is None or parsed_objects_differ(
            current, synced, workspace, current_path, None, left_central=True, right_central=False
        )
        if not differs:
            continue
        if previous_centrals is not None:
            if uid not in previous_centrals:
                continue
            previous = previous_centrals[uid]
            if previous is None and current is None:
                continue
            if previous is not None and current is not None and not parsed_objects_differ(
                current, previous, workspace, current_path, None, left_central=True, right_central=True
            ):
                continue
        warnings.append(DRIFT_MESSAGE.format(uid=uid, name=name))
    return warnings


def central_objects_by_uid(workspace: Path) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for _, obj in catalog_objects(workspace):
        uid = obj.get("uid")
        if uid and str(uid) not in found:
            found[str(uid)] = obj
    return found
