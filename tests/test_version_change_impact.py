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
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "version_change_impact"
VALIDATE = REPO_ROOT / "framework" / "tools" / "validate.py"
BROWSER = REPO_ROOT / "framework" / "tools" / "generate_browser.py"
DRAFT = REPO_ROOT / "framework" / "tools" / "draft.py"
POSTGRES = FIXTURE / "catalog" / "shared-services" / "data-store-services" / "data-store-service-postgresql-database.yaml"
ORDERS = FIXTURE / ".draft" / "external_sdps" / "example__orders" / "sdp.yaml"

SAMPLE_TABLE = """PRODUCT            OWNER          LINK                     VERSION PINNED       SETUP        RELIES ON
example/billing    billing-team   data component runsOn    2.3.0                single-zone  Example Product Requirements / encryption-at-rest
example/orders     orders-team    data component runsOn    2.3.0                multi-az     Example Product Requirements / availability-target (dropped in 3.0.0)
example/storefront web-team       data component runsOn    - (follows current)  -            Example Product Requirements / encryption-at-rest
3 consuming products
"""


def run_validate(workspace: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(VALIDATE), "--workspace", str(workspace)],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )


def run_impact(workspace: Path, uid: str, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(DRAFT), "impact", uid, "--workspace", str(workspace), *extra],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )


def browser_payload(workspace: Path, output: Path) -> dict:
    result = subprocess.run(
        [
            sys.executable,
            str(BROWSER),
            "--workspace",
            str(workspace),
            "--output",
            str(output),
            "--skip-validation",
            "--skip-user-manual",
            "--refresh-shell",
        ],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    payload = (output.parent / "assets" / "browser-data.js").read_text(encoding="utf-8")
    return json.loads(payload[payload.index("{") : payload.rindex("}") + 1])


class VersionChangeImpactTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.workspace = Path(self._tmp.name) / "workspace"
        shutil.copytree(FIXTURE, self.workspace)

    def postgres_path(self) -> Path:
        return self.workspace / "catalog" / "shared-services" / "data-store-services" / "data-store-service-postgresql-database.yaml"

    def orders_path(self) -> Path:
        return self.workspace / ".draft" / "external_sdps" / "example__orders" / "sdp.yaml"

    def storefront_path(self) -> Path:
        return self.workspace / ".draft" / "external_sdps" / "example__storefront" / "sdp.yaml"

    def load_yaml(self, path: Path) -> dict:
        return yaml.safe_load(path.read_text(encoding="utf-8"))

    def write_yaml(self, path: Path, data: dict) -> None:
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    def example_rows(self, page: dict) -> dict[str, dict]:
        return {
            row["requirementId"]: row
            for row in page["requirements"]
            if row["label"].startswith("Example Product Requirements /")
        }

    def test_fixture_and_v129_examples_validate(self) -> None:
        fixture = run_validate(FIXTURE)
        self.assertEqual(fixture.returncode, 0, fixture.stdout + fixture.stderr)
        examples = run_validate(REPO_ROOT / "examples")
        self.assertEqual(examples.returncode, 0, examples.stdout + examples.stderr)

    def test_sample_table_and_json_match_the_demo(self) -> None:
        table = run_impact(FIXTURE, "01JEXAMP00-PG01")
        self.assertEqual(table.returncode, 0, table.stderr)
        self.assertEqual(table.stdout, SAMPLE_TABLE)
        self.assertEqual(table.stderr, "")
        payload = json.loads(run_impact(FIXTURE, "01JEXAMP00-PG01", "--format", "json").stdout)
        self.assertEqual(payload["definition"], "01JEXAMP00-PG01")
        self.assertEqual(payload["definitionVersion"], "3.0.0")
        products = [item["product"] for item in payload["consumers"]]
        self.assertEqual(products, ["example/billing", "example/orders", "example/storefront"])
        orders = payload["consumers"][1]
        self.assertEqual(orders["owner"], "orders-team")
        self.assertEqual(orders["links"], ["data component runsOn"])
        self.assertEqual(orders["version"], "2.3.0")
        self.assertEqual(orders["setup"], "multi-az")
        self.assertEqual(
            orders["reliesOn"],
            [{
                "requirementGroup": "01JEXAMP00-RG01",
                "requirementId": "availability-target",
                "appliesToUid": "01JEXAMP00-SD01",
                "droppedIn": "3.0.0",
            }],
        )
        storefront = payload["consumers"][2]
        self.assertIsNone(storefront["version"])
        self.assertIsNone(storefront["setup"])
        self.assertIsNone(storefront["reliesOn"][0]["droppedIn"])

    def test_pinned_orders_keeps_stored_satisfactions_until_it_adopts(self) -> None:
        before = ORDERS.read_bytes()
        data = browser_payload(FIXTURE, Path(self._tmp.name) / "site" / "index.html")
        orders = next(item for item in data["objects"] if item["uid"] == "01JEXAMP00-SD01")
        page = orders["productPage"]
        self.assertEqual(page["services"][0]["versionPinned"], "2.3.0")
        self.assertEqual(page["services"][0]["currentVersion"], "3.0.0")
        self.assertEqual(page["services"][0]["setup"], "multi-az")
        rows = self.example_rows(page)
        self.assertEqual(rows["availability-target"]["status"], "Met by PostgreSQL Database 2.3.0, Multi-AZ")
        self.assertEqual(rows["encryption-at-rest"]["status"], "Met by itself")
        self.assertEqual(rows["data-retention"]["status"], "Gap")
        postgres = next(item for item in data["objects"] if item["uid"] == "01JEXAMP00-PG01")
        stored = postgres["definitionPage"]["versionViews"]["2.3.0"]
        self.assertFalse(stored["fallback"])
        multi = next(item for item in stored["page"]["setups"] if item["id"] == "multi-az")
        self.assertIn("availability-target", multi["tableHtml"])
        self.assertEqual(ORDERS.read_bytes(), before)

        adopted = self.load_yaml(self.orders_path())
        adopted["serviceUses"][0]["version"] = "3.0.0"
        self.write_yaml(self.orders_path(), adopted)
        after = browser_payload(self.workspace, Path(self._tmp.name) / "adopted" / "index.html")
        adopted_page = next(item for item in after["objects"] if item["uid"] == "01JEXAMP00-SD01")["productPage"]
        adopted_rows = self.example_rows(adopted_page)
        self.assertEqual(adopted_rows["availability-target"]["status"], "Gap")
        self.assertEqual(adopted_page["gapLine"], "2 gaps")

    def test_browser_consuming_products_matches_the_command(self) -> None:
        data = browser_payload(FIXTURE, Path(self._tmp.name) / "site" / "index.html")
        postgres = next(item for item in data["objects"] if item["uid"] == "01JEXAMP00-PG01")
        block = postgres["consumingProducts"]
        self.assertEqual(block["countLine"], "3 consuming products")
        self.assertEqual(
            [row["product"] for row in block["rows"]],
            ["example/billing", "example/orders", "example/storefront"],
        )
        self.assertIn("dropped in 3.0.0", block["rows"][1]["reliesOn"])
        browser_js = (REPO_ROOT / "framework" / "browser" / "draft-browser.js").read_text(encoding="utf-8")
        self.assertIn("Consuming products", browser_js)
        self.assertIn("consumingProductsMarkup", browser_js)

    def test_fallback_when_earlier_setups_were_not_stored(self) -> None:
        postgres = self.load_yaml(self.postgres_path())
        for entry in postgres["changelog"]:
            if entry.get("version") == "2.3.0":
                entry.pop("setups", None)
                entry.pop("requirementImplementations", None)
                entry.pop("deploymentPattern", None)
        self.write_yaml(self.postgres_path(), postgres)
        table = run_impact(self.workspace, "01JEXAMP00-PG01")
        self.assertEqual(table.returncode, 0, table.stderr)
        self.assertNotIn("dropped in", table.stdout)
        data = browser_payload(self.workspace, Path(self._tmp.name) / "site" / "index.html")
        orders = next(item for item in data["objects"] if item["uid"] == "01JEXAMP00-SD01")
        self.assertIn(
            "PostgreSQL Database: Requirement satisfactions for version 2.3.0 are not stored; showing version 3.0.0",
            orders["productPage"]["notes"],
        )

    def test_invalid_pin_is_listed_with_a_warning(self) -> None:
        orders = self.load_yaml(self.orders_path())
        orders["serviceUses"][0]["version"] = "2.1.0"
        self.write_yaml(self.orders_path(), orders)
        failed = run_validate(self.workspace)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("pins version 2.1.0 that is not recorded on PostgreSQL Database (01JEXAMP00-PG01)", failed.stdout)
        table = run_impact(self.workspace, "01JEXAMP00-PG01")
        self.assertEqual(table.returncode, 0, table.stderr)
        self.assertIn("example/orders", table.stdout)
        self.assertIn("2.1.0", table.stdout)
        self.assertIn("WARNING 01JEXAMP00-PG01: example/orders has an invalid service pin; run draft validate", table.stderr)
        self.assertNotIn("dropped in", table.stdout)

    def test_unknown_uid_and_non_definition_exit_one(self) -> None:
        missing = run_impact(FIXTURE, "01JEXAMP00-ZZZZ")
        self.assertEqual(missing.returncode, 1)
        self.assertIn("ERROR unknown uid 01JEXAMP00-ZZZZ", missing.stderr)
        component = run_impact(FIXTURE, "01JEXAMP00-TC01")
        self.assertEqual(component.returncode, 1)
        self.assertIn("ERROR 01JEXAMP00-TC01 is not a service definition", component.stderr)

    def test_zero_consumers_prints_the_header_and_count(self) -> None:
        result = run_impact(FIXTURE, "01JEXAMP00-NS01")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith("PRODUCT"))
        self.assertTrue(result.stdout.endswith("0 consuming products\n"))

    def test_capability_still_provided_is_not_flagged(self) -> None:
        postgres = self.load_yaml(self.postgres_path())
        postgres["setups"][1]["requirementImplementations"] = [
            {
                "requirementGroup": "01JEXAMP00-RG01",
                "requirementId": "availability-target",
                "status": "not-compliant",
                "notes": "Standby now runs in the same zone",
            },
            {
                "requirementGroup": "01JEXAMP00-RG01",
                "requirementId": "encryption-at-rest",
                "status": "satisfied",
                "mechanism": "deploymentConfiguration",
                "criteria": {"capability": "01JEXAMP00-CA02"},
                "notes": "Availability capability remains through encryption evidence",
            },
        ]
        self.write_yaml(self.postgres_path(), postgres)
        table = run_impact(self.workspace, "01JEXAMP00-PG01")
        self.assertEqual(table.returncode, 0, table.stderr + table.stdout)
        self.assertIn("Example Product Requirements / availability-target", table.stdout)
        self.assertNotIn("availability-target (dropped in 3.0.0)", table.stdout)

    def test_removed_setup_flags_every_relied_on_requirement(self) -> None:
        postgres = self.load_yaml(self.postgres_path())
        postgres["setups"] = [item for item in postgres["setups"] if item.get("id") != "multi-az"]
        postgres["deploymentPattern"]["patternVariants"] = []
        self.write_yaml(self.postgres_path(), postgres)
        table = run_impact(self.workspace, "01JEXAMP00-PG01")
        self.assertEqual(table.returncode, 0, table.stderr)
        self.assertIn("availability-target (dropped in 3.0.0)", table.stdout)

    def test_centrally_authored_product_uses_the_sdp_name(self) -> None:
        source = self.workspace / ".draft" / "external_sdps" / "example__orders"
        target = self.workspace / "catalog" / "engineering" / "software-deployment-patterns"
        target.mkdir(parents=True)
        shutil.copy(source / "sdp.yaml", target / "sdp-orders.yaml")
        components = self.workspace / "catalog" / "engineering" / "data-components"
        components.mkdir(parents=True)
        shutil.copy(
            source / "catalog" / "data-components" / "data-component-orders-data.yaml",
            components / "data-component-orders-data.yaml",
        )
        shutil.rmtree(source)
        table = run_impact(self.workspace, "01JEXAMP00-PG01")
        self.assertEqual(table.returncode, 0, table.stderr)
        self.assertIn("Orders", table.stdout)
        self.assertNotIn("example/orders", table.stdout)

    def test_definition_level_drop_is_flagged(self) -> None:
        postgres = self.load_yaml(self.postgres_path())
        postgres["requirementImplementations"] = []
        postgres["decisionRecords"] = [
            item for item in postgres.get("decisionRecords") or [] if item.get("key") != "encryption.atRest"
        ]
        self.write_yaml(self.postgres_path(), postgres)
        table = run_impact(self.workspace, "01JEXAMP00-PG01")
        self.assertEqual(table.returncode, 0, table.stderr)
        self.assertIn("example/billing", table.stdout)
        self.assertIn("encryption-at-rest (dropped in 3.0.0)", table.stdout)
        payload = json.loads(run_impact(self.workspace, "01JEXAMP00-PG01", "--format", "json").stdout)
        billing = next(item for item in payload["consumers"] if item["product"] == "example/billing")
        dropped = [row for row in billing["reliesOn"] if row["requirementId"] == "encryption-at-rest"]
        self.assertEqual(len(dropped), 1)
        self.assertEqual(dropped[0]["droppedIn"], "3.0.0")

    def test_version_pin_without_setup_is_listed(self) -> None:
        orders = self.load_yaml(self.orders_path())
        orders["serviceUses"] = [{"definition": "01JEXAMP00-PG01", "version": "2.3.0"}]
        self.write_yaml(self.orders_path(), orders)
        table = run_impact(self.workspace, "01JEXAMP00-PG01")
        self.assertEqual(table.returncode, 0, table.stderr)
        orders_line = next(line for line in table.stdout.splitlines() if line.startswith("example/orders"))
        self.assertIn("2.3.0", orders_line)
        self.assertNotIn("multi-az", orders_line)
        payload = json.loads(run_impact(self.workspace, "01JEXAMP00-PG01", "--format", "json").stdout)
        pinned = next(item for item in payload["consumers"] if item["product"] == "example/orders")
        self.assertEqual(pinned["version"], "2.3.0")
        self.assertIsNone(pinned["setup"])

    def test_setup_pin_without_version_follows_current(self) -> None:
        orders = self.load_yaml(self.orders_path())
        orders["serviceUses"] = [{"definition": "01JEXAMP00-PG01", "setup": "multi-az"}]
        self.write_yaml(self.orders_path(), orders)
        table = run_impact(self.workspace, "01JEXAMP00-PG01")
        self.assertEqual(table.returncode, 0, table.stderr)
        orders_line = next(line for line in table.stdout.splitlines() if line.startswith("example/orders"))
        self.assertIn("follows current", orders_line)
        self.assertIn("multi-az", orders_line)
        self.assertNotIn("dropped in", orders_line)
        payload = json.loads(run_impact(self.workspace, "01JEXAMP00-PG01", "--format", "json").stdout)
        pinned = next(item for item in payload["consumers"] if item["product"] == "example/orders")
        self.assertIsNone(pinned["version"])
        self.assertEqual(pinned["setup"], "multi-az")
        self.assertTrue(all(row["droppedIn"] is None for row in pinned["reliesOn"]))

    def test_relied_on_rows_keep_each_satisfying_object(self) -> None:
        group_path = self.workspace / "configurations" / "requirement-groups" / "requirement-group-example-product.yaml"
        group = self.load_yaml(group_path)
        group["appliesTo"].append("data_component")
        self.write_yaml(group_path, group)
        component_dir = self.orders_path().parent / "catalog" / "data-components"
        first = self.load_yaml(component_dir / "data-component-orders-data.yaml")
        encryption = {
            "requirementGroup": "01JEXAMP00-RG01",
            "requirementId": "encryption-at-rest",
            "status": "satisfied",
            "mechanism": "deploymentConfiguration",
            "ref": "01JEXAMP00-PG01",
            "criteria": {"capability": "01JEXAMP00-CA03"},
        }
        first["requirementImplementations"] = [encryption]
        self.write_yaml(component_dir / "data-component-orders-data.yaml", first)
        second = dict(first)
        second["uid"] = "01JEXAMP00-DC11"
        second["name"] = "Orders archive"
        self.write_yaml(component_dir / "data-component-orders-archive.yaml", second)
        orders = self.load_yaml(self.orders_path())
        orders["serviceGroups"][0]["deployableObjects"].append(
            {"ref": "01JEXAMP00-DC11", "diagramTier": "data", "networkZone": "data"}
        )
        self.write_yaml(self.orders_path(), orders)
        payload = json.loads(run_impact(self.workspace, "01JEXAMP00-PG01", "--format", "json").stdout)
        pinned = next(item for item in payload["consumers"] if item["product"] == "example/orders")
        encryption_rows = [row for row in pinned["reliesOn"] if row["requirementId"] == "encryption-at-rest"]
        applies = {row["appliesToUid"] for row in encryption_rows}
        self.assertEqual(applies, {"01JEXAMP00-DC01", "01JEXAMP00-DC11"})
        self.assertEqual(len(encryption_rows), 2)

    def test_ai_gateway_instance_is_not_an_impact_definition(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "framework" / "tools"))
        import version_change_impact  # noqa: E402

        gateway = {
            "uid": "01JEXAMP00-AG01",
            "type": "ai_gateway",
            "name": "Example gateway instance",
            "serviceRole": "",
            "_source": str(self.workspace / "catalog" / "engineering" / "ai-gateway-instance.yaml"),
        }
        self.assertFalse(
            version_change_impact.is_impact_definition(
                gateway,
                workspace_config={"paths": {"catalogFolders": ["engineering", "shared-services"]}},
                workspace_root=self.workspace,
            )
        )
        gateway["serviceRole"] = "definition"
        self.assertTrue(version_change_impact.is_impact_definition(gateway))

    def test_unpinned_storefront_citation_follows_the_current_definition(self) -> None:
        warning = (
            "[Storefront] Update requirementImplementation for Example Product Requirements / "
            "encryption-at-rest because mechanism 'deploymentConfiguration' does not resolve against the object"
        )
        incomplete = run_validate(self.workspace)
        self.assertEqual(incomplete.returncode, 0, incomplete.stdout + incomplete.stderr)
        self.assertNotIn(warning, incomplete.stdout + incomplete.stderr)
        page = next(
            item for item in browser_payload(self.workspace, Path(self._tmp.name) / "storefront" / "index.html")["objects"]
            if item["uid"] == "01JEXAMP00-SD03"
        )["productPage"]
        self.assertEqual(self.example_rows(page)["encryption-at-rest"]["status"], "Met by PostgreSQL Database 3.0.0")

        storefront = self.load_yaml(self.storefront_path())
        self.assertNotIn("serviceUses", storefront)
        storefront["catalogStatus"] = "complete"
        self.write_yaml(self.storefront_path(), storefront)
        complete = run_validate(self.workspace)
        combined = complete.stdout + complete.stderr
        self.assertNotIn(warning, combined)
        complete_page = next(
            item for item in browser_payload(self.workspace, Path(self._tmp.name) / "storefront-complete" / "index.html")["objects"]
            if item["uid"] == "01JEXAMP00-SD03"
        )["productPage"]
        self.assertEqual(self.example_rows(complete_page)["encryption-at-rest"]["status"], "Met by PostgreSQL Database 3.0.0")

    def test_docs_state_list_only_and_no_notices(self) -> None:
        docs = (REPO_ROOT / "framework" / "docs" / "deployment-patterns.md").read_text(encoding="utf-8")
        skill = (REPO_ROOT / "framework" / "skills" / "draftsman-author" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("draft impact", docs)
        self.assertIn("sends no notices", docs)
        self.assertIn("draft impact", skill)
        self.assertIn("own channels", skill)
        self.assertNotIn("send a notification", docs.lower())


if __name__ == "__main__":
    unittest.main()
