"""Technology identity: one service definition per technology release.

Synthetic catalog only. Sample-map UIDs that use excluded Crockford letters or
five-character suffixes are replaced with valid UIDs; names, versions, and
display text follow the approved sample.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import yaml

from tests.test_browser_pages_ia import PILLARS, REPO_ROOT, HarnessMixin, browser_payload, obj
from tests.test_browser_technology_standards import domain_capability_index

VALIDATE = REPO_ROOT / "framework" / "tools" / "validate.py"
GENERATE_BROWSER = REPO_ROOT / "framework" / "tools" / "generate_browser.py"

SQL_2016 = "01JEXAMP00-SS16"
SQL_2019 = "01JEXAMP00-SS19"
CAP_UID = "01JEXAMP00-CAP1"
DATA_UID = "01JEXAMP00-DC01"
SDP_UID = "01JEXAMP00-SD01"
HOST_UID = "01JEXAMP00-HS01"
HOST_CAP_UID = "01JEXAMP00-CAP2"


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(content).strip() + "\n", encoding="utf-8")


def dump(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(obj, sort_keys=False), encoding="utf-8")


def write_identity_workspace(
    workspace: Path,
    *,
    sql2016_lifecycle: str | None = None,
    runs_on: str = SQL_2016,
    service_uses: str | None = SQL_2016,
    include_definition_versions: bool = True,
) -> None:
    sql_2016 = {
        "schemaVersion": "1.0",
        "uid": SQL_2016,
        "type": "data_store_service",
        "name": "SQL Server 2016",
        "deliveryModel": "paas",
        "catalogStatus": "stub",
        "serviceRole": "definition",
        "vendor": "Example Vendor",
        "productName": "SQL Server",
        "productVersion": "2016",
    }
    sql_2019 = {
        "schemaVersion": "1.0",
        "uid": SQL_2019,
        "type": "data_store_service",
        "name": "SQL Server 2019",
        "deliveryModel": "paas",
        "catalogStatus": "stub",
        "serviceRole": "definition",
        "vendor": "Example Vendor",
        "productName": "SQL Server",
        "productVersion": "2019",
    }
    if include_definition_versions:
        sql_2016["definitionVersion"] = "3.0.0"
        sql_2019["definitionVersion"] = "1.2.0"
    if sql2016_lifecycle:
        sql_2016["lifecycleStatus"] = sql2016_lifecycle
    dump(workspace / "catalog" / "shared-services" / "data-store-services" / "sql-2016.yaml", sql_2016)
    dump(workspace / "catalog" / "shared-services" / "data-store-services" / "sql-2019.yaml", sql_2019)
    write(
        workspace / "configurations" / "capabilities" / "capability-relational-database.yaml",
        f"""
        schemaVersion: "1.0"
        uid: {CAP_UID}
        type: capability
        name: Relational database
        description: Structured application data is stored in a relational database.
        catalogStatus: incomplete
        definitionOwner:
          provider: local-workspace
          team: data-platform
        owner:
          team: data-platform
        domainLabel:
          name: Data
        implementations:
          - ref: {SQL_2019}
            lifecycleStatus: preferred
          - ref: {SQL_2016}
            lifecycleStatus: existing-only
        """,
    )
    write(
        workspace / "catalog" / "engineering" / "data-components" / "orders-data.yaml",
        f"""
        schemaVersion: "1.0"
        uid: {DATA_UID}
        type: data_component
        name: Orders data
        repoUrl: https://example.invalid/orders
        owner:
          team: orders-team
        runsOn: {runs_on}
        targetEngine: mssql
        dataClassification: internal
        containsPII: false
        catalogStatus: stub
        """,
    )
    sdp = {
        "schemaVersion": "1.0",
        "uid": SDP_UID,
        "type": "software_deployment_pattern",
        "name": "Orders",
        "catalogStatus": "stub",
        "lifecycleStatus": "candidate",
        "owner": {"team": "orders-team"},
        "networkZones": [{"id": "data", "name": "Data", "tier": "data"}],
        "serviceGroups": [
            {
                "name": "orders",
                "deploymentTarget": "example-region",
                "deployableObjects": [
                    {"ref": DATA_UID, "diagramTier": "data", "networkZone": "data"}
                ],
            }
        ],
        "notes": {
            "availabilityRequirement": "Orders targets the availability of its pinned data store.",
            "dataClassification": "internal",
            "failureDomain": {"scope": "orders", "description": "Orders data stays in one service."},
            "patternDeviations": "none",
            "deploymentTargets": "example-region",
            "reference_architecture_conformance": "No applicable pattern for this synthetic fixture.",
            "interServiceConnections": "No cross-boundary connections in this fixture.",
        },
        "decisionRecords": [
            {"ref": "01JEXAMP00-DR01", "key": "noApplicablePattern"},
            {"ref": "01JEXAMP00-DR02", "key": "deploymentTargets"},
            {"ref": "01JEXAMP00-DR03", "key": "availabilityRequirement"},
            {"ref": "01JEXAMP00-DR04", "key": "dataClassification"},
            {"ref": "01JEXAMP00-DR05", "key": "failureDomain"},
            {"ref": "01JEXAMP00-DR06", "key": "noPatternDeviations"},
            {"ref": "01JEXAMP00-DR07", "key": "noAdditionalInteractions"},
            {"ref": "01JEXAMP00-DR08", "key": "noCrossBoundaryConnections"},
        ],
    }
    if service_uses:
        sdp["serviceUses"] = [{"definition": service_uses}]
    dump(workspace / "catalog" / "engineering" / "software-deployment-patterns" / "orders.yaml", sdp)
    for uid, key in (
        ("01JEXAMP00-DR01", "noApplicablePattern"),
        ("01JEXAMP00-DR02", "deploymentTargets"),
        ("01JEXAMP00-DR03", "availabilityRequirement"),
        ("01JEXAMP00-DR04", "dataClassification"),
        ("01JEXAMP00-DR05", "failureDomain"),
        ("01JEXAMP00-DR06", "noPatternDeviations"),
        ("01JEXAMP00-DR07", "noAdditionalInteractions"),
        ("01JEXAMP00-DR08", "noCrossBoundaryConnections"),
    ):
        dump(
            workspace / "catalog" / "governance" / "decision-records" / f"{key}.yaml",
            {
                "schemaVersion": "1.0",
                "uid": uid,
                "type": "decision_record",
                "name": f"Decision for {key}",
                "category": "decision",
                "status": "accepted",
                "catalogStatus": "complete",
                "lifecycleStatus": "preferred",
                "decisionRationale": "Synthetic fixture decision.",
            },
        )


def run_validate(workspace: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(VALIDATE), "--workspace", str(workspace)],
        capture_output=True,
        text=True,
        check=False,
    )


class TechnologyIdentityValidationTests(unittest.TestCase):
    def test_two_releases_with_independent_definition_versions_validate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            write_identity_workspace(workspace)
            result = run_validate(workspace)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Validated", result.stdout)

    def test_existing_definitions_without_new_fields_still_validate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            write_identity_workspace(
                workspace,
                include_definition_versions=False,
                service_uses=None,
            )
            result = run_validate(workspace)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_deprecated_definition_warns_and_still_validates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            write_identity_workspace(workspace, sql2016_lifecycle="deprecated")
            result = run_validate(workspace)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            f"WARNING Orders uses SQL Server 2016 ({SQL_2016}), whose lifecycleStatus is deprecated",
            result.stdout,
        )

    def test_capability_deprecated_does_not_warn_when_definition_status_differs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            write_identity_workspace(workspace, sql2016_lifecycle="preferred")
            capability = workspace / "configurations" / "capabilities" / "capability-relational-database.yaml"
            text = capability.read_text(encoding="utf-8").replace(
                "lifecycleStatus: existing-only",
                "lifecycleStatus: deprecated",
            )
            capability.write_text(text, encoding="utf-8")
            result = run_validate(workspace)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("whose lifecycleStatus is", result.stdout)

    def test_moving_release_without_updating_service_uses_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            write_identity_workspace(workspace, runs_on=SQL_2019, service_uses=SQL_2016)
            result = run_validate(workspace)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            f"ERROR serviceUses[0]: Orders does not consume SQL Server 2016 ({SQL_2016})",
            result.stdout,
        )

    def test_moving_release_and_updating_runs_on_validates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            write_identity_workspace(workspace, runs_on=SQL_2019, service_uses=SQL_2019)
            result = run_validate(workspace)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_host_definition_may_be_a_capability_implementation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            write_identity_workspace(workspace)
            dump(
                workspace / "catalog" / "shared-services" / "hosts" / "linux-host.yaml",
                {
                    "schemaVersion": "1.0",
                    "uid": HOST_UID,
                    "type": "host",
                    "name": "Example Linux Host",
                    "catalogStatus": "stub",
                    "serviceRole": "definition",
                },
            )
            dump(
                workspace / "configurations" / "capabilities" / "capability-compute-host.yaml",
                {
                    "schemaVersion": "1.0",
                    "uid": HOST_CAP_UID,
                    "type": "capability",
                    "name": "Compute host",
                    "description": "A managed host platform runs workloads.",
                    "catalogStatus": "incomplete",
                    "definitionOwner": {"provider": "local-workspace", "team": "platform"},
                    "owner": {"team": "platform"},
                    "domainLabel": {"name": "Compute"},
                    "implementations": [{"ref": HOST_UID, "lifecycleStatus": "preferred"}],
                },
            )
            result = run_validate(workspace)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Set ref to an existing TechnologyComponent or service definition UID", result.stdout)

    def test_definition_version_accepts_semver_with_optional_leading_v(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            write_identity_workspace(workspace)
            path = workspace / "catalog" / "shared-services" / "data-store-services" / "sql-2019.yaml"
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            data["definitionVersion"] = "v1.2.0"
            dump(path, data)
            result = run_validate(workspace)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_definition_version_rejects_two_part_and_non_semver_values(self) -> None:
        for invalid in ("2.3", "banana"):
            with self.subTest(invalid=invalid):
                with tempfile.TemporaryDirectory() as directory:
                    workspace = Path(directory)
                    write_identity_workspace(workspace)
                    path = workspace / "catalog" / "shared-services" / "data-store-services" / "sql-2019.yaml"
                    data = yaml.safe_load(path.read_text(encoding="utf-8"))
                    data["definitionVersion"] = invalid
                    dump(path, data)
                    result = run_validate(workspace)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("definitionVersion must be MAJOR.MINOR.PATCH", result.stdout)

    def test_example_catalog_still_validates(self) -> None:
        result = subprocess.run(
            [sys.executable, str(VALIDATE), "--summary-only"],
            capture_output=True,
            text=True,
            check=False,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class TechnologyIdentityBrowserTests(HarnessMixin, unittest.TestCase):
    def identity_objects(self, *, sql2016_lifecycle: str = "") -> list[dict]:
        return [
            obj(
                SQL_2016,
                "data_store_service",
                "SQL Server 2016",
                lifecycleStatus=sql2016_lifecycle,
                productName="SQL Server",
                productVersion="2016",
                definitionVersion="3.0.0",
            ),
            obj(
                SQL_2019,
                "data_store_service",
                "SQL Server 2019",
                lifecycleStatus="",
                productName="SQL Server",
                productVersion="2019",
                definitionVersion="1.2.0",
            ),
            obj(
                CAP_UID,
                "capability",
                "Relational database",
                domainLabel={"name": "Data"},
                owner={"team": "data-platform"},
                implementations=[
                    {"ref": SQL_2019, "lifecycleStatus": "preferred"},
                    {"ref": SQL_2016, "lifecycleStatus": "existing-only"},
                ],
            ),
        ]

    def test_technology_standards_lists_releases_separately_with_meanings(self) -> None:
        objects = self.identity_objects()
        data = browser_payload(objects, PILLARS, indexes={"domainCapability": domain_capability_index(objects)})
        page = self.render(
            data,
            "#view=technology-standards&domain=label:Data&capability=" + CAP_UID,
        )["page"]
        self.assertIn("SQL Server 2019", page)
        self.assertIn("SQL Server 2016", page)
        self.assertIn("service definition", page)
        self.assertIn("preferred (invested in and maintained)", page)
        self.assertIn("existing-only (maintained for existing use only)", page)
        self.assertLess(page.index("SQL Server 2019"), page.index("SQL Server 2016"))
        self.assertIn(f'href="#view=detail&amp;id={SQL_2019}"', page)

    def test_definition_status_is_appended_when_it_differs(self) -> None:
        objects = self.identity_objects(sql2016_lifecycle="deprecated")
        data = browser_payload(objects, PILLARS, indexes={"domainCapability": domain_capability_index(objects)})
        page = self.render(
            data,
            "#view=technology-standards&domain=label:Data&capability=" + CAP_UID,
        )["page"]
        self.assertIn(
            "existing-only (maintained for existing use only); definition: deprecated (being phased out)",
            page,
        )

    def test_definition_header_shows_version_and_omits_absent_status(self) -> None:
        objects = self.identity_objects()
        page = self.render(browser_payload(objects, PILLARS), f"#view=detail&id={SQL_2019}")["page"]
        self.assertIn("SQL Server 2019", page)
        self.assertIn("Version 1.2.0", page)
        self.assertEqual(page.count("Version 1.2.0"), 1)
        self.assertNotIn("Status:", page)

    def test_definition_header_shows_own_status_when_present(self) -> None:
        objects = self.identity_objects(sql2016_lifecycle="deprecated")
        page = self.render(browser_payload(objects, PILLARS), f"#view=detail&id={SQL_2016}")["page"]
        self.assertIn("Version 3.0.0", page)
        self.assertIn("Status: deprecated (being phased out)", page)


class TechnologyIdentityGeneratedBrowserTests(HarnessMixin, unittest.TestCase):
    def test_generated_technology_standards_keeps_declared_sample_order(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            write_identity_workspace(workspace)
            out = Path(directory) / "site"
            result = subprocess.run(
                [
                    sys.executable,
                    str(GENERATE_BROWSER),
                    "--workspace",
                    str(workspace),
                    "--output",
                    str(out / "index.html"),
                    "--skip-validation",
                    "--skip-user-manual",
                ],
                capture_output=True,
                text=True,
                check=False,
                cwd=str(REPO_ROOT),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            payload_text = (out / "assets" / "browser-data.js").read_text(encoding="utf-8")
            payload = json.loads(payload_text[payload_text.index("{") : payload_text.rindex("}") + 1])
        domains = payload["indexes"]["domainCapability"]["domains"]
        capability = next(
            item
            for domain in domains
            for item in domain.get("capabilities") or []
            if item.get("uid") == CAP_UID or item.get("id") == CAP_UID
        )
        self.assertEqual(
            [entry.get("ref") for entry in capability.get("implementations") or []],
            [SQL_2019, SQL_2016],
        )
        page = self.render(
            payload,
            "#view=technology-standards&domain=label:Data&capability=" + CAP_UID,
        )["page"]
        self.assertLess(page.index("SQL Server 2019"), page.index("SQL Server 2016"))
        self.assertNotIn('<ul class="tech-component-list">', page)


class TechnologyIdentityDocsTests(unittest.TestCase):
    def test_docs_and_authoring_skill_state_the_identity_rule(self) -> None:
        docs = (REPO_ROOT / "framework" / "docs" / "technology-identity.md").read_text(encoding="utf-8")
        skill = (REPO_ROOT / "framework" / "skills" / "draftsman-author" / "SKILL.md").read_text(encoding="utf-8")
        draftsman = (REPO_ROOT / "framework" / "docs" / "draftsman.md").read_text(encoding="utf-8")
        for text in (docs, skill, draftsman):
            self.assertIn("definitionVersion", text)
            self.assertRegex(text, r"separate (service )?definition")
        self.assertIn("not the technology", docs)
        self.assertIn("versions the definition, not the technology", skill)


if __name__ == "__main__":
    unittest.main()
