from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "pattern_and_setups"
VALIDATE = REPO_ROOT / "framework" / "tools" / "validate.py"
BROWSER = REPO_ROOT / "framework" / "tools" / "generate_browser.py"
DIAGRAM = REPO_ROOT / "framework" / "tools" / "generate_diagram.py"
POSTGRES = FIXTURE / "catalog" / "shared-services" / "data-store-services" / "data-store-service-postgresql-database.yaml"


def run_validate(workspace: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(VALIDATE), "--workspace", str(workspace)],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )


class PatternAndSetupsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.workspace = Path(self._tmp.name) / "workspace"
        shutil.copytree(FIXTURE, self.workspace)

    def postgres_path(self) -> Path:
        return self.workspace / "catalog" / "shared-services" / "data-store-services" / "data-store-service-postgresql-database.yaml"

    def load_postgres(self) -> dict:
        return yaml.safe_load(self.postgres_path().read_text(encoding="utf-8"))

    def write_postgres(self, data: dict) -> None:
        self.postgres_path().write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    def test_fixture_and_v129_examples_validate(self) -> None:
        fixture = run_validate(FIXTURE)
        self.assertEqual(fixture.returncode, 0, fixture.stdout + fixture.stderr)
        examples = run_validate(REPO_ROOT / "examples")
        self.assertEqual(examples.returncode, 0, examples.stdout + examples.stderr)

    def test_legacy_deployment_configurations_warn(self) -> None:
        result = run_validate(FIXTURE)
        self.assertIn(
            "WARNING deprecated field deploymentConfigurations on 01JEXAMP00-PG04: use setups",
            result.stdout,
        )

    def test_unknown_setup_requirement_and_missing_evidence(self) -> None:
        data = self.load_postgres()
        data["setups"][1]["requirementImplementations"][0]["requirementId"] = "availabilty-target"
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERROR setup multi-az: unknown requirement availabilty-target in 01JEXAMP00-RG01", result.stdout)

        data = yaml.safe_load(POSTGRES.read_text(encoding="utf-8"))
        data["setups"][0]["requirementImplementations"] = [
            {
                "requirementGroup": "01JEXAMP00-RG01",
                "requirementId": "encryption-at-rest",
                "status": "satisfied",
            }
        ]
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertIn("ERROR setup single-zone: satisfied requirement encryption-at-rest must carry evidence", result.stdout)

    def test_unknown_variant_setup_and_bad_version(self) -> None:
        data = self.load_postgres()
        data["deploymentPattern"]["patternVariants"][0]["setup"] = "multi-region"
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertIn("ERROR patternVariants: unknown setup multi-region", result.stdout)

        data = yaml.safe_load(POSTGRES.read_text(encoding="utf-8"))
        data["definitionVersion"] = "2.3"
        data["changelog"][0]["version"] = "2.3"
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertIn("ERROR definitionVersion must be MAJOR.MINOR.PATCH", result.stdout)

    def test_inactive_workspace_requirement_is_not_applicable(self) -> None:
        data = self.load_postgres()
        data["setups"][0]["requirementImplementations"] = [
            {
                "requirementGroup": "01JEXAMP00-RG02",
                "requirementId": "inactive-control",
                "status": "satisfied",
                "notes": "should not apply",
            }
        ]
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertIn(
            "ERROR setup single-zone: requirement inactive-control in 01JEXAMP00-RG02 is not applicable",
            result.stdout,
        )

    def test_both_setups_and_legacy_configurations_fail(self) -> None:
        data = self.load_postgres()
        data["deploymentConfigurations"] = [
            {"id": "legacy", "name": "Legacy", "description": "Legacy entry"}
        ]
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertIn("ERROR definition has both setups and deploymentConfigurations", result.stdout)

    def test_data_store_pattern_definition_is_exempt_from_runtime_substrate(self) -> None:
        result = run_validate(FIXTURE)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("DRAFT DataStoreService / runtime-substrate", result.stdout)

        data = self.load_postgres()
        data["catalogStatus"] = "complete"
        data["owner"] = {"team": "platform-engineering"}
        self.write_postgres(data)
        complete = run_validate(self.workspace)
        self.assertNotIn("runtime-substrate", complete.stdout)

    def test_exempted_requirement_on_pattern_definition_fails(self) -> None:
        data = self.load_postgres()
        data["requirementImplementations"].append(
            {
                "requirementGroup": "01KQQ4Q027-K5DR",
                "requirementId": "runtime-substrate",
                "status": "satisfied",
                "mechanism": "field",
                "key": "host",
            }
        )
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertIn(
            "ERROR requirement runtime-substrate is not applicable to a definition carrying deploymentPattern",
            result.stdout,
        )

        data = yaml.safe_load(POSTGRES.read_text(encoding="utf-8"))
        data["requirementImplementations"].append(
            {
                "requirementGroup": "01KQQ4Q027-VBF0",
                "requirementId": "runtime-substrate",
                "status": "satisfied",
                "mechanism": "field",
                "key": "host",
            }
        )
        self.write_postgres(data)
        inherited = run_validate(self.workspace)
        self.assertIn(
            "ERROR requirement runtime-substrate is not applicable to a definition carrying deploymentPattern",
            inherited.stdout,
        )

    def test_pattern_member_must_be_internal_component(self) -> None:
        data = self.load_postgres()
        data["deploymentPattern"]["serviceGroups"][0]["members"][0]["ref"] = "01JEXAMP00-SY01"
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertIn("is not listed in internalComponents", result.stdout)

    def test_definition_page_matches_sample_structure(self) -> None:
        out = Path(self._tmp.name) / "site"
        result = subprocess.run(
            [
                sys.executable,
                str(BROWSER),
                "--workspace",
                str(FIXTURE),
                "--output",
                str(out / "index.html"),
                "--skip-validation",
                "--skip-user-manual",
                "--refresh-shell",
            ],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = (out / "assets" / "browser-data.js").read_text(encoding="utf-8")
        data = json.loads(payload[payload.index("{") : payload.rindex("}") + 1])
        postgres = next(item for item in data["objects"] if item["uid"] == "01JEXAMP00-PG01")
        page = postgres["definitionPage"]
        self.assertEqual(postgres["definitionVersion"], "2.3.0")
        self.assertIn("Host kind: container", page["basePatternHtml"])
        self.assertIn("Data tier (data)", page["basePatternHtml"])
        self.assertIn("Operations", page["basePatternHtml"])
        self.assertIn("backup storage (S3)", page["basePatternHtml"])
        self.assertIn("metrics and logs (HTTPS)", page["basePatternHtml"])
        self.assertIn("Example Product Requirements / encryption-at-rest: Data must be encrypted at rest.", page["definitionTableHtml"])
        self.assertIn("decisionRecord: encryption.atRest; Storage volumes and backups are encrypted with managed keys", page["definitionTableHtml"])

        single = next(item for item in page["setups"] if item["id"] == "single-zone")
        multi = next(item for item in page["setups"] if item["id"] == "multi-az")
        self.assertIn("Example Product Requirements / encryption-at-rest", single["tableHtml"])
        self.assertNotIn("availability-target", single["tableHtml"])
        self.assertIn("Example Product Requirements / encryption-at-rest", multi["tableHtml"])
        self.assertIn("Example Product Requirements / availability-target", multi["tableHtml"])
        self.assertIn("PostgreSQL engine: database engine", multi["diagramHtml"])
        self.assertIn("PostgreSQL engine: standby", multi["diagramHtml"])
        self.assertIn(">yes</td>", multi["tableHtml"])
        self.assertIn("addressesQualities: availability", multi["detailsHtml"])
        self.assertEqual(page["changelog"][0]["version"], "2.3.0")
        self.assertEqual(page["changelog"][1]["summary"], "First versioned release")

        setups_only = next(item for item in data["objects"] if item["uid"] == "01JEXAMP00-PG03")
        self.assertIn("No deployment pattern declared", setups_only["definitionPage"]["basePatternHtml"])
        self.assertEqual([item["name"] for item in setups_only["definitionPage"]["setups"]], ["Single-zone", "Multi-AZ"])

        browser_js = (REPO_ROOT / "framework" / "browser" / "draft-browser.js").read_text(encoding="utf-8")
        self.assertIn("definitionPatternMarkup", browser_js)
        self.assertIn("Version ${escapeHtml(object.definitionVersion)}", browser_js)

    def test_invalid_variant_is_not_drawn(self) -> None:
        data = self.load_postgres()
        data["deploymentPattern"]["patternVariants"][0]["addsMembers"].append(
            {
                "ref": "01JEXAMP00-TC01",
                "role": "standby",
                "networkZone": "data",
                "serviceGroup": "database",
            }
        )
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertNotEqual(result.returncode, 0)
        out = Path(self._tmp.name) / "site"
        subprocess.run(
            [
                sys.executable,
                str(BROWSER),
                "--workspace",
                str(self.workspace),
                "--output",
                str(out / "index.html"),
                "--skip-validation",
                "--skip-user-manual",
                "--refresh-shell",
            ],
            check=True,
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        payload = (out / "assets" / "browser-data.js").read_text(encoding="utf-8")
        browser = json.loads(payload[payload.index("{") : payload.rindex("}") + 1])
        postgres = next(item for item in browser["objects"] if item["uid"] == "01JEXAMP00-PG01")
        multi = next(item for item in postgres["definitionPage"]["setups"] if item["id"] == "multi-az")
        self.assertIn("Pattern for Multi-AZ cannot be drawn: see validation errors", multi["diagramHtml"])
        self.assertIn("definition-requirements", multi["tableHtml"])
        self.assertIn("availability-target", multi["tableHtml"])
        self.assertNotIn("PostgreSQL engine: standby", multi["diagramHtml"])
        browser_js = (REPO_ROOT / "framework" / "browser" / "draft-browser.js").read_text(encoding="utf-8")
        self.assertIn("<h4>Requirements satisfied</h4>", browser_js)

    def test_removed_zone_leaves_member_unzoned(self) -> None:
        data = self.load_postgres()
        data["deploymentPattern"]["patternVariants"][0] = {
            "setup": "multi-az",
            "removesZones": ["data"],
        }
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertEqual(result.returncode, 0, result.stdout)
        out = Path(self._tmp.name) / "site"
        subprocess.run(
            [
                sys.executable,
                str(BROWSER),
                "--workspace",
                str(self.workspace),
                "--output",
                str(out / "index.html"),
                "--skip-validation",
                "--skip-user-manual",
                "--refresh-shell",
            ],
            check=True,
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        payload = (out / "assets" / "browser-data.js").read_text(encoding="utf-8")
        browser = json.loads(payload[payload.index("{") : payload.rindex("}") + 1])
        postgres = next(item for item in browser["objects"] if item["uid"] == "01JEXAMP00-PG01")
        multi = next(item for item in postgres["definitionPage"]["setups"] if item["id"] == "multi-az")
        self.assertIn("No zone", multi["diagramHtml"])
        self.assertIn("PostgreSQL engine: database engine", multi["diagramHtml"])

    def test_invalid_base_pattern_is_not_drawn(self) -> None:
        data = self.load_postgres()
        data["deploymentPattern"]["serviceGroups"][0]["members"][0]["networkZone"] = "missing-zone"
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertNotEqual(result.returncode, 0)

        out = Path(self._tmp.name) / "site"
        subprocess.run(
            [
                sys.executable,
                str(BROWSER),
                "--workspace",
                str(self.workspace),
                "--output",
                str(out / "index.html"),
                "--skip-validation",
                "--skip-user-manual",
                "--refresh-shell",
            ],
            check=True,
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        payload = (out / "assets" / "browser-data.js").read_text(encoding="utf-8")
        browser = json.loads(payload[payload.index("{") : payload.rindex("}") + 1])
        postgres = next(item for item in browser["objects"] if item["uid"] == "01JEXAMP00-PG01")
        page = postgres["definitionPage"]
        self.assertIn("Deployment pattern cannot be drawn: see validation errors", page["basePatternHtml"])
        self.assertNotIn("Host kind: container", page["basePatternHtml"])
        for setup in page["setups"]:
            self.assertIn(
                f"Pattern for {setup['name']} cannot be drawn: see validation errors",
                setup["diagramHtml"],
            )
            self.assertIn("definition-requirements", setup["tableHtml"])
            self.assertTrue(setup["tableHtml"])

        diagram = Path(self._tmp.name) / "invalid.html"
        rendered = subprocess.run(
            [
                sys.executable,
                str(DIAGRAM),
                "--workspace",
                str(self.workspace),
                "--definition",
                "PostgreSQL Database",
                "--output",
                str(diagram),
            ],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        text = diagram.read_text(encoding="utf-8")
        self.assertIn("Deployment pattern cannot be drawn: see validation errors", text)
        self.assertIn("Pattern for Single-zone cannot be drawn: see validation errors", text)
        self.assertIn("Pattern for Multi-AZ cannot be drawn: see validation errors", text)
        self.assertNotIn("Host kind: container", text)

    def test_removes_members_matches_inherited_role(self) -> None:
        data = self.load_postgres()
        data["deploymentPattern"]["patternVariants"][0] = {
            "setup": "multi-az",
            "removesMembers": [{"ref": "01JEXAMP00-TC01", "role": "database engine"}],
            "addsMembers": [
                {
                    "ref": "01JEXAMP00-TC01",
                    "role": "standby",
                    "networkZone": "data",
                    "serviceGroup": "database",
                }
            ],
        }
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("removesMembers matches nothing", result.stdout)

        out = Path(self._tmp.name) / "site"
        subprocess.run(
            [
                sys.executable,
                str(BROWSER),
                "--workspace",
                str(self.workspace),
                "--output",
                str(out / "index.html"),
                "--skip-validation",
                "--skip-user-manual",
                "--refresh-shell",
            ],
            check=True,
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        payload = (out / "assets" / "browser-data.js").read_text(encoding="utf-8")
        browser = json.loads(payload[payload.index("{") : payload.rindex("}") + 1])
        postgres = next(item for item in browser["objects"] if item["uid"] == "01JEXAMP00-PG01")
        multi = next(item for item in postgres["definitionPage"]["setups"] if item["id"] == "multi-az")
        self.assertIn("PostgreSQL engine: standby", multi["diagramHtml"])
        self.assertNotIn("PostgreSQL engine: database engine", multi["diagramHtml"])

    def test_pattern_variant_configuration_key_is_rejected(self) -> None:
        data = self.load_postgres()
        data["deploymentPattern"]["patternVariants"][0]["configuration"] = "multi-az"
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown key configuration", result.stdout)

    def render_browser(self, workspace: Path) -> dict:
        out = Path(self._tmp.name) / f"site-{workspace.name}"
        subprocess.run(
            [
                sys.executable,
                str(BROWSER),
                "--workspace",
                str(workspace),
                "--output",
                str(out / "index.html"),
                "--skip-validation",
                "--skip-user-manual",
                "--refresh-shell",
            ],
            check=True,
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        payload = (out / "assets" / "browser-data.js").read_text(encoding="utf-8")
        return json.loads(payload[payload.index("{") : payload.rindex("}") + 1])

    def test_duplicate_variant_does_not_hide_base_or_other_setups(self) -> None:
        data = self.load_postgres()
        data["deploymentPattern"]["patternVariants"].append(
            {
                "setup": "multi-az",
                "addsMembers": [
                    {
                        "ref": "01JEXAMP00-TC01",
                        "role": "standby",
                        "networkZone": "data",
                        "serviceGroup": "database",
                    }
                ],
            }
        )
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("two variants for setup multi-az", result.stdout)
        self.assertIn(".patternVariants", result.stdout)

        browser = self.render_browser(self.workspace)
        postgres = next(item for item in browser["objects"] if item["uid"] == "01JEXAMP00-PG01")
        page = postgres["definitionPage"]
        self.assertIn("Host kind: container", page["basePatternHtml"])
        self.assertNotIn("Deployment pattern cannot be drawn: see validation errors", page["basePatternHtml"])
        single = next(item for item in page["setups"] if item["id"] == "single-zone")
        multi = next(item for item in page["setups"] if item["id"] == "multi-az")
        self.assertIn("Host kind: container", single["diagramHtml"])
        self.assertNotIn("cannot be drawn", single["diagramHtml"])
        self.assertIn("Pattern for Multi-AZ cannot be drawn: see validation errors", multi["diagramHtml"])

        diagram = Path(self._tmp.name) / "duplicate-variant.html"
        rendered = subprocess.run(
            [
                sys.executable,
                str(DIAGRAM),
                "--workspace",
                str(self.workspace),
                "--definition",
                "PostgreSQL Database",
                "--output",
                str(diagram),
            ],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        text = diagram.read_text(encoding="utf-8")
        self.assertIn("Host kind: container", text)
        self.assertNotIn("Deployment pattern cannot be drawn: see validation errors", text)
        self.assertIn("Pattern for Multi-AZ cannot be drawn: see validation errors", text)

    def test_instances_do_not_get_definition_pages(self) -> None:
        browser = self.render_browser(FIXTURE)
        declared = next(item for item in browser["objects"] if item["uid"] == "01JEXAMP00-PG06")
        inferred = next(item for item in browser["objects"] if item["uid"] == "01JEXAMP00-PG07")
        self.assertIsNone(declared["definitionPage"])
        self.assertIsNone(inferred["definitionPage"])
        self.assertEqual(declared["definitionVersion"], "")
        browser_js = (REPO_ROOT / "framework" / "browser" / "draft-browser.js").read_text(encoding="utf-8")
        self.assertIn("object.definitionPage ? '' : deploymentConfigurationsMarkup(object)", browser_js)

        result = run_validate(FIXTURE)
        self.assertNotIn("deprecated field deploymentConfigurations on 01JEXAMP00-PG07", result.stdout)

    def test_definition_without_pattern_or_setups_shows_table_only(self) -> None:
        browser = self.render_browser(FIXTURE)
        definition = next(item for item in browser["objects"] if item["uid"] == "01JEXAMP00-PG05")
        page = definition["definitionPage"]
        self.assertFalse(page["showDeploymentPattern"])
        self.assertTrue(page["showRequirementsTable"])
        self.assertEqual(page["basePatternHtml"], "")
        self.assertIn("encryption-at-rest", page["definitionTableHtml"])
        self.assertEqual(page["setups"], [])
        browser_js = (REPO_ROOT / "framework" / "browser" / "draft-browser.js").read_text(encoding="utf-8")
        self.assertIn("<h3>Requirements satisfied</h3>", browser_js)

    def test_inferred_definition_in_default_folder_accepts_pattern_fields(self) -> None:
        data = self.load_postgres()
        data.pop("serviceRole", None)
        self.write_postgres(data)
        result = run_validate(self.workspace)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("allowed only on a service definition", result.stdout)

        browser = self.render_browser(self.workspace)
        postgres = next(item for item in browser["objects"] if item["uid"] == "01JEXAMP00-PG01")
        self.assertIsNotNone(postgres["definitionPage"])
        self.assertEqual(postgres["definitionVersion"], "2.3.0")

        legacy = self.workspace / "catalog" / "shared-services" / "data-store-services" / "data-store-service-legacy-configurations.yaml"
        legacy_data = yaml.safe_load(legacy.read_text(encoding="utf-8"))
        legacy_data.pop("serviceRole", None)
        legacy.write_text(yaml.safe_dump(legacy_data, sort_keys=False), encoding="utf-8")
        warned = run_validate(self.workspace)
        self.assertIn("WARNING deprecated field deploymentConfigurations on 01JEXAMP00-PG04: use setups", warned.stdout)

    def test_inferred_definition_in_configured_service_definitions_folder(self) -> None:
        workspace_yaml = self.workspace / ".draft" / "workspace.yaml"
        config = yaml.safe_load(workspace_yaml.read_text(encoding="utf-8"))
        config["paths"] = {"serviceDefinitionsFolder": "catalog/platform-services"}
        workspace_yaml.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

        source = self.postgres_path()
        data = yaml.safe_load(source.read_text(encoding="utf-8"))
        data.pop("serviceRole", None)
        target_dir = self.workspace / "catalog" / "platform-services" / "data-store-services"
        target_dir.mkdir(parents=True)
        target = target_dir / source.name
        target.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        source.unlink()

        result = run_validate(self.workspace)
        self.assertEqual(result.returncode, 0, result.stdout)
        browser = self.render_browser(self.workspace)
        postgres = next(item for item in browser["objects"] if item["uid"] == "01JEXAMP00-PG01")
        self.assertIsNotNone(postgres["definitionPage"])
        self.assertIn("Host kind: container", postgres["definitionPage"]["basePatternHtml"])

    def test_inferred_instance_is_not_a_definition(self) -> None:
        result = run_validate(FIXTURE)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("deprecated field deploymentConfigurations on 01JEXAMP00-PG07", result.stdout)

        browser = self.render_browser(FIXTURE)
        inferred = next(item for item in browser["objects"] if item["uid"] == "01JEXAMP00-PG07")
        self.assertIsNone(inferred["definitionPage"])

        diagram = Path(self._tmp.name) / "instance.html"
        rendered = subprocess.run(
            [
                sys.executable,
                str(DIAGRAM),
                "--workspace",
                str(FIXTURE),
                "--definition",
                "PostgreSQL inferred instance",
                "--output",
                str(diagram),
            ],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertNotEqual(rendered.returncode, 0)
        self.assertIn("expected one service definition", rendered.stderr)
        self.assertFalse(diagram.exists())

    def test_generate_diagram_writes_base_and_setup_diagrams(self) -> None:
        output = Path(self._tmp.name) / "postgres.html"
        result = subprocess.run(
            [
                sys.executable,
                str(DIAGRAM),
                "--workspace",
                str(FIXTURE),
                "--definition",
                "PostgreSQL Database",
                "--output",
                str(output),
            ],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        text = output.read_text(encoding="utf-8")
        self.assertIn("PostgreSQL Database: base pattern", text)
        self.assertIn("PostgreSQL Database: Single-zone", text)
        self.assertIn("PostgreSQL Database: Multi-AZ", text)
        self.assertIn("Host kind: container", text)
        self.assertIn("PostgreSQL engine: standby", text)


if __name__ == "__main__":
    unittest.main()
