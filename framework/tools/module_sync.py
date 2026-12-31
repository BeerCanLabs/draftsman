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


def is_module_cache_file(path: Path, workspace: Path) -> bool:
    parts = cache_relative_parts(path, workspace)
    if not parts or len(parts) < 3:
        return False
    # <slug>/<module-folder>/<file>
    return parts[1] not in ("catalog",) and parts[-1] in (DEFINITION_FILE, REFERENCE_ARCHITECTURE_FILE, *{
        DEFINITION_FILE.replace(".yaml", ".yml"), REFERENCE_ARCHITECTURE_FILE.replace(".yaml", ".yml")
    }) or (len(parts) >= 3 and parts[1] != "catalog" and parts[1] != "sdp.yaml")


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
