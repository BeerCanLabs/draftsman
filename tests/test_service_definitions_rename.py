"""Demo 4: rename the shared services category to service definitions.

Old identifiers stay aliases. Synthetic workspaces only.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
VALIDATE = REPO_ROOT / "framework" / "tools" / "validate.py"
NOTE = "NOTE shared-services is an alias for service definitions"
HARNESS = REPO_ROOT / "tests" / "browser_harness.js"
BROWSER_JS = REPO_ROOT / "framework" / "browser" / "draft-browser.js"

RUNTIME_UID = "01SDDEF001-RT01"
TECH_UID = "01SDDEF002-TC02"
RA_UID = "01SDDEF003-RA03"
HOST_UID = "01SDDEF004-HS04"
OWNER_UID = "01SDDEF005-PC05"


def _write(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


def runtime_service(uid: str = RUNTIME_UID, **extra) -> dict:
    doc = {
        "schemaVersion": "1.0",
        "uid": uid,
        "type": "runtime_service",
        "name": "Example Runtime",
        "deliveryModel": "paas",
        "catalogStatus": "stub",
        "lifecycleStatus": "candidate",
    }
    doc.update(extra)
    return doc


def technology_component(uid: str = TECH_UID, **extra) -> dict:
    doc = {
        "schemaVersion": "1.0",
        "uid": uid,
        "type": "technology_component",
        "name": "Example nginx",
        "vendor": "Example Vendor",
        "productName": "nginx",
        "productVersion": "1.26",
        "classification": "software",
        "catalogStatus": "stub",
    }
    doc.update(extra)
    return doc


def reference_architecture(uid: str = RA_UID, **extra) -> dict:
    doc = {
        "schemaVersion": "1.0",
        "uid": uid,
        "type": "reference_architecture",
        "name": "Example Pattern",
        "catalogStatus": "stub",
        "lifecycleStatus": "candidate",
    }
    doc.update(extra)
    return doc


def product_component(uid: str = OWNER_UID, **extra) -> dict:
    doc = {
        "schemaVersion": "1.0",
        "uid": uid,
        "type": "product_component",
        "name": "example-api",
        "catalogStatus": "stub",
    }
    doc.update(extra)
    return doc


class WorkspaceMixin:
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name)
        (self.ws / "catalog").mkdir()

    def workspace_config(self, paths: dict | None = None) -> None:
        (self.ws / ".draft").mkdir(exist_ok=True)
        payload = {"workspace": {"name": "fx"}}
        if paths is not None:
            payload["paths"] = paths
        (self.ws / ".draft" / "workspace.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")

    def run_validate(self, *flags: str) -> tuple[int, str]:
        proc = subprocess.run(
            [sys.executable, str(VALIDATE), "--workspace", str(self.ws), *flags],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode, proc.stdout + proc.stderr

    def note_count(self, output: str) -> int:
        return sum(1 for line in output.splitlines() if line.strip() == NOTE)


class DisplayNameTests(unittest.TestCase):
    def test_docs_skills_browser_and_schemas_use_service_definitions(self) -> None:
        docs = [
            REPO_ROOT / "framework" / "docs" / "object-types.md",
            REPO_ROOT / "framework" / "docs" / "overview.md",
            REPO_ROOT / "framework" / "docs" / "user-manual.md",
            REPO_ROOT / "framework" / "docs" / "shared-services-onboarding.md",
        ]
        for path in docs:
            text = path.read_text(encoding="utf-8")
            self.assertIn("service definition", text.lower(), path)
            self.assertNotIn("Shared Services Objects", text, path)
            self.assertNotIn("shared services objects", text, path)

        skill = (REPO_ROOT / "framework" / "skills" / "draftsman-author" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("service definition", skill)
        self.assertIn("shared-services catalog folder alias", skill)

        browser = BROWSER_JS.read_text(encoding="utf-8")
        self.assertIn("label: 'Service Definitions'", browser)
        self.assertIn("id: 'service-definitions'", browser)
        self.assertNotIn("Shared Services Objects", browser)

        manual = (REPO_ROOT / "framework" / "browser" / "user-manual.html").read_text(encoding="utf-8")
        self.assertIn("Service definitions", manual)
        self.assertIn('href="#shared-services-objects"', manual)
        self.assertNotIn("Shared Services Object", manual)

        for schema_name in (
            "host.schema.yaml",
            "runtime-service.schema.yaml",
            "data-store-service.schema.yaml",
            "network-service.schema.yaml",
        ):
            text = (REPO_ROOT / "framework" / "schemas" / schema_name).read_text(encoding="utf-8")
            self.assertIn("service definition", text, schema_name)
            self.assertIn("defaultOwnerRole: shared-services", text, schema_name)

        sample = (
            "A service definition (formerly shared service) describes a reusable service that "
            "products instantiate, such as a runtime, data store, network service or host."
        )
        overview = (REPO_ROOT / "framework" / "docs" / "overview.md").read_text(encoding="utf-8")
        self.assertIn("A service definition (formerly shared service) describes a reusable service that", overview)
        self.assertIn(sample.split("that ")[0], overview)

    def test_technology_component_and_reference_architecture_are_not_service_definitions(self) -> None:
        object_types = (REPO_ROOT / "framework" / "docs" / "object-types.md").read_text(encoding="utf-8")
        self.assertIn("## Technology Components", object_types)
        self.assertIn("is not a service definition", object_types)
        self.assertIn("`catalog/governance/reference-architectures/`", object_types)
        self.assertIn("It is not a service definition.", object_types)

        tech_schema = (REPO_ROOT / "framework" / "schemas" / "technology-component.schema.yaml").read_text(encoding="utf-8")
        self.assertIn("technology component", tech_schema)
        self.assertIn("It is not a service definition.", tech_schema)
        self.assertIn("defaultOwnerRole: shared-services", tech_schema)
        self.assertNotIn("A TechnologyComponent is a service definition", tech_schema)

        ra_schema = (REPO_ROOT / "framework" / "schemas" / "reference-architecture.schema.yaml").read_text(encoding="utf-8")
        self.assertIn("type: reference_architecture", ra_schema)
        self.assertIn("It is not a service definition.", ra_schema)
        self.assertTrue((REPO_ROOT / "templates" / "workspace" / "catalog" / "governance" / "reference-architectures").is_dir())
        self.assertTrue((REPO_ROOT / "templates" / "workspace" / "catalog" / "shared-services" / "technology-components").is_dir())
        self.assertFalse((REPO_ROOT / "templates" / "workspace" / "catalog" / "service-definitions").exists())

    def test_identifiers_are_not_renamed_and_no_new_identifiers_exist(self) -> None:
        self.assertTrue((REPO_ROOT / "templates" / "workspace" / "catalog" / "shared-services").is_dir())
        self.assertTrue((REPO_ROOT / "examples" / "catalog" / "shared-services").is_dir())
        self.assertFalse((REPO_ROOT / "examples" / "catalog" / "service-definitions").exists())
        validate = VALIDATE.read_text(encoding="utf-8")
        self.assertIn('SERVICE_DEFINITIONS_FOLDER_NAME = "shared-services"', validate)
        self.assertNotIn('SERVICE_DEFINITIONS_FOLDER_NAME = "service-definitions"', validate)
        host = (REPO_ROOT / "framework" / "schemas" / "host.schema.yaml").read_text(encoding="utf-8")
        self.assertIn("defaultOwnerRole: shared-services", host)
        self.assertNotIn("defaultOwnerRole: service-definitions", host)
        readme = (REPO_ROOT / "framework" / "schemas" / "README.md").read_text(encoding="utf-8")
        self.assertIn("paths.serviceDefinitionsFolder", readme)
        self.assertIn("shared-services", readme)

    def test_platform_and_shared_services_home_grouping_keeps_its_name(self) -> None:
        browser = BROWSER_JS.read_text(encoding="utf-8")
        self.assertIn("Platform & Shared Services", browser)

    def test_literal_paths_anchors_and_historical_changelog_stay(self) -> None:
        how_to = (REPO_ROOT / "framework" / "docs" / "how-to-add-objects.md").read_text(encoding="utf-8")
        self.assertIn("`catalog/shared-services/technology-components/`", how_to)
        manual = (REPO_ROOT / "framework" / "docs" / "user-manual.md").read_text(encoding="utf-8")
        self.assertIn("{#shared-services-objects}", manual)
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("Shared Services Objects", changelog)
        self.assertTrue((REPO_ROOT / "framework" / "docs" / "shared-services-onboarding.md").is_file())
        object_model = (REPO_ROOT / "framework" / "configurations" / "object-model.yaml").read_text(encoding="utf-8")
        self.assertIn("label: SERVICE DEFINITIONS", object_model)
        self.assertNotIn("SHARED SERVICES OBJECTS", object_model)
        svg = (REPO_ROOT / "docs" / "assets" / "draft-object-model.svg").read_text(encoding="utf-8")
        self.assertIn("SERVICE DEFINITIONS", svg)
        self.assertNotIn("SHARED SERVICES OBJECTS", svg)
        self.assertIn("TECHNOLOGY COMPONENTS", svg)
        manual = (REPO_ROOT / "framework" / "docs" / "user-manual.md").read_text(encoding="utf-8")
        governance = manual.split("#### 3a.4 Governance objects", 1)[1].split("#### 3a.5", 1)[0]
        self.assertNotIn("TechnologyComponent", governance)
        proposal = (REPO_ROOT / "framework" / "docs" / "proposals" / "sdp-return-path.md").read_text(encoding="utf-8")
        self.assertNotIn("Shared-service", proposal)
        self.assertNotIn("shared-service", proposal)
        self.assertIn("Service-definition updates", proposal)


class AliasValidationTests(WorkspaceMixin, unittest.TestCase):
    def test_examples_catalog_still_validates_and_prints_the_note_once(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(VALIDATE)],
            capture_output=True,
            text=True,
            check=False,
            cwd=str(REPO_ROOT),
        )
        output = proc.stdout + proc.stderr
        self.assertEqual(0, proc.returncode, output)
        self.assertEqual(1, output.count(NOTE), output)

    def test_shared_services_folder_prints_note_once_without_changing_exit_code(self) -> None:
        _write(self.ws / "catalog" / "shared-services" / "runtime-services" / "runtime.yaml", runtime_service())
        code, out = self.run_validate()
        self.assertEqual(1, self.note_count(out), out)
        # NOTE is informational; a second object in the same folder still prints it once.
        _write(self.ws / "catalog" / "shared-services" / "hosts" / "host.yaml", {
            "schemaVersion": "1.0",
            "uid": HOST_UID,
            "type": "host",
            "name": "Example Host",
            "catalogStatus": "stub",
            "lifecycleStatus": "candidate",
        })
        code2, out2 = self.run_validate()
        self.assertEqual(code, code2)
        self.assertEqual(1, self.note_count(out2), out2)

    def test_explicit_shared_services_owner_role_prints_note(self) -> None:
        _write(
            self.ws / "catalog" / "engineering" / "product-components" / "api.yaml",
            product_component(ownerRole="shared-services"),
        )
        _, out = self.run_validate()
        self.assertEqual(1, self.note_count(out), out)

    def test_no_note_without_alias_folder_or_owner_role(self) -> None:
        _write(
            self.ws / "catalog" / "engineering" / "product-components" / "api.yaml",
            product_component(),
        )
        _, out = self.run_validate()
        self.assertEqual(0, self.note_count(out), out)

    def test_service_definitions_folder_is_not_an_automatic_alias(self) -> None:
        _write(
            self.ws / "catalog" / "service-definitions" / "runtime-services" / "runtime.yaml",
            runtime_service(),
        )
        _, out = self.run_validate()
        self.assertEqual(0, self.note_count(out), out)
        self.workspace_config({"catalogFolders": ["engineering", "service-definitions"]})
        _, out = self.run_validate()
        self.assertEqual(0, self.note_count(out), out)

    def test_explicit_service_definitions_folder_override_still_works(self) -> None:
        self.workspace_config({
            "catalogFolders": ["engineering", "platform"],
            "serviceDefinitionsFolder": "catalog/platform",
        })
        _write(self.ws / "catalog" / "platform" / "runtime.yaml", runtime_service())
        sys.path.insert(0, str(REPO_ROOT / "framework" / "tools"))
        import validate  # noqa: E402

        config = {"paths": {"serviceDefinitionsFolder": "catalog/platform"}}
        path = self.ws / "catalog" / "platform" / "runtime.yaml"
        self.assertEqual("definition", validate.service_role(runtime_service(), path, config, self.ws))
        other = self.ws / "catalog" / "service-definitions" / "runtime.yaml"
        self.assertEqual("instance", validate.service_role(runtime_service(), other, config, self.ws))

    def test_omitted_service_definitions_folder_falls_back_to_shared_services(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "framework" / "tools"))
        import validate  # noqa: E402

        config = {"paths": {"catalogFolders": ["engineering", "shared-services"]}}
        path = self.ws / "catalog" / "shared-services" / "runtime.yaml"
        self.assertEqual(["shared-services"], validate.service_definition_folders(config))
        self.assertEqual("definition", validate.service_role(runtime_service(), path, config, self.ws))

    def test_technology_component_keeps_folder_type_and_owner_role_alias(self) -> None:
        path = self.ws / "catalog" / "shared-services" / "technology-components" / "nginx.yaml"
        _write(path, technology_component(ownerRole="shared-services"))
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.assertEqual("technology_component", loaded["type"])
        self.assertEqual("shared-services", loaded["ownerRole"])
        _, out = self.run_validate()
        self.assertEqual(1, self.note_count(out), out)
        schema = yaml.safe_load((REPO_ROOT / "framework" / "schemas" / "technology-component.schema.yaml").read_text())
        self.assertEqual("technology_component", schema["type"])
        self.assertEqual("shared-services", schema["defaultOwnerRole"])

    def test_reference_architecture_keeps_type_and_governance_folder(self) -> None:
        path = self.ws / "catalog" / "governance" / "reference-architectures" / "pattern.yaml"
        _write(path, reference_architecture())
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.assertEqual("reference_architecture", loaded["type"])
        _, out = self.run_validate()
        self.assertEqual(0, self.note_count(out), out)
        schema = yaml.safe_load((REPO_ROOT / "framework" / "schemas" / "reference-architecture.schema.yaml").read_text())
        self.assertEqual("reference_architecture", schema["type"])

    def test_parent_folder_named_shared_services_does_not_mark_instances(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "framework" / "tools"))
        import deployment_pattern  # noqa: E402
        import validate  # noqa: E402

        parent = Path(self._tmp.name) / "shared-services"
        workspace = parent / "workspace"
        instance_path = workspace / "catalog" / "engineering" / "runtime.yaml"
        definition_path = workspace / "catalog" / "shared-services" / "runtime.yaml"
        _write(instance_path, runtime_service())
        _write(definition_path, runtime_service(uid="01SDDEF001-RT02"))
        config = {"paths": {"catalogFolders": ["engineering", "shared-services"]}}
        self.assertEqual(
            "instance",
            deployment_pattern.effective_service_role(runtime_service(), instance_path, config, workspace),
        )
        self.assertEqual(
            "definition",
            deployment_pattern.effective_service_role(runtime_service(), definition_path, config, workspace),
        )
        self.assertEqual("instance", validate.service_role(runtime_service(), instance_path, config, workspace))
        self.assertEqual("definition", validate.service_role(runtime_service(), definition_path, config, workspace))

    def test_service_definitions_folder_counts_only_when_configured(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "framework" / "tools"))
        import deployment_pattern  # noqa: E402

        path = self.ws / "catalog" / "service-definitions" / "runtime.yaml"
        _write(path, runtime_service())
        self.assertEqual(
            "instance",
            deployment_pattern.effective_service_role(runtime_service(), path, {}, self.ws),
        )
        self.assertEqual(
            "instance",
            deployment_pattern.effective_service_role(
                runtime_service(),
                path,
                {"paths": {"catalogFolders": ["engineering", "service-definitions"]}},
                self.ws,
            ),
        )
        self.assertEqual(
            "definition",
            deployment_pattern.effective_service_role(
                runtime_service(),
                path,
                {"paths": {"serviceDefinitionsFolder": "catalog/service-definitions"}},
                self.ws,
            ),
        )

    def test_service_role_and_placement_rules_are_unchanged(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "framework" / "tools"))
        import validate  # noqa: E402

        config = {"paths": {"catalogFolders": ["engineering", "shared-services"]}}
        definition_path = self.ws / "catalog" / "shared-services" / "runtime.yaml"
        instance_path = self.ws / "catalog" / "engineering" / "runtime.yaml"
        self.assertEqual("definition", validate.service_role(runtime_service(), definition_path, config, self.ws))
        self.assertEqual("instance", validate.service_role(runtime_service(), instance_path, config, self.ws))
        self.assertEqual(
            "instance",
            validate.service_role(runtime_service(serviceRole="instance"), definition_path, config, self.ws),
        )
        self.assertEqual(
            "definition",
            validate.service_role(runtime_service(serviceRole="definition"), instance_path, config, self.ws),
        )

    def test_adopter_without_migration_still_loads_shared_services_identifiers(self) -> None:
        _write(self.ws / "catalog" / "shared-services" / "runtime-services" / "runtime.yaml", runtime_service())
        _write(
            self.ws / "catalog" / "shared-services" / "technology-components" / "nginx.yaml",
            technology_component(),
        )
        _write(
            self.ws / "catalog" / "governance" / "reference-architectures" / "pattern.yaml",
            reference_architecture(),
        )
        code, out = self.run_validate()
        self.assertIn("PASS", out)
        self.assertEqual(1, self.note_count(out), out)
        self.assertNotIn("catalog/service-definitions", out)
        # Exit code stays whatever validation already decided; the NOTE does not force failure.
        self.assertIn(code, (0, 1))


class BrowserRenameTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("node is not on PATH; cannot render the browser")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def render(self, hash_: str) -> dict:
        objects = [
            {
                "id": RUNTIME_UID,
                "uid": RUNTIME_UID,
                "type": "runtime_service",
                "name": "Example Runtime",
                "typeLabel": "RuntimeService / Paas",
                "catalogStatus": "approved",
                "lifecycleStatus": "",
                "referencedBy": [],
                "outboundRefs": [],
                "description": "",
                "detail": "{}",
                "owner": {},
                "existsInCatalog": True,
            },
            {
                "id": TECH_UID,
                "uid": TECH_UID,
                "type": "technology_component",
                "name": "Example nginx",
                "typeLabel": "TechnologyComponent / Software",
                "catalogStatus": "approved",
                "lifecycleStatus": "",
                "referencedBy": [],
                "outboundRefs": [],
                "description": "",
                "detail": "{}",
                "owner": {},
                "existsInCatalog": True,
            },
        ]
        data = {
            "objects": objects,
            "lookup": {o["uid"]: o for o in objects},
            "lifecycleColors": {},
            "filterValues": ["runtime_service", "technology_component"],
            "indexes": {},
            "warnings": [],
            "requirements": {"groups": []},
            "vocabulary": {},
            "businessTaxonomy": {"pillars": [], "hierarchy": []},
            "browserConfig": {},
            "catalogName": "example-drafting-table",
            "logoDataUri": "",
            "topologyEdges": [],
        }
        tmp = Path(self._tmp.name)
        data_path = tmp / "data.json"
        data_path.write_text(json.dumps(data), encoding="utf-8")
        result = subprocess.run(
            ["node", str(HARNESS), str(data_path), hash_],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
            env={**os.environ},
        )
        self.assertEqual(0, result.returncode, result.stderr)
        return json.loads(result.stdout)

    def test_browser_navigation_uses_service_definitions(self) -> None:
        out = self.render("#category=service-definitions&filter=runtime_service")
        page = out["page"]
        self.assertIn("Service Definitions", page)
        self.assertIn("Runtime Services", page)
        self.assertIn("Example Runtime", page)
        self.assertNotIn("Shared Services Objects", page)

    def test_old_shared_services_category_hash_still_resolves(self) -> None:
        out = self.render("#category=shared-services&filter=runtime_service")
        self.assertIn("Service Definitions", out["page"])
        self.assertIn("Example Runtime", out["page"])

    def test_technology_components_stay_under_supporting_content(self) -> None:
        out = self.render("#category=supporting&filter=technology_component")
        page = out["page"]
        self.assertIn("Supporting Content", page)
        self.assertIn("Technology Components", page)
        self.assertIn("TechnologyComponent / Software", page)
        self.assertNotIn("Example Runtime", page)
        service_page = self.render("#category=service-definitions")["page"]
        self.assertNotIn("Example nginx", service_page)


if __name__ == "__main__":
    unittest.main()
