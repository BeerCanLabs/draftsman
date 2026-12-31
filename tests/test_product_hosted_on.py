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
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "product_hosted_on"
VALIDATE = REPO_ROOT / "framework" / "tools" / "validate.py"
BROWSER = REPO_ROOT / "framework" / "tools" / "generate_browser.py"
DIAGRAM = REPO_ROOT / "framework" / "tools" / "generate_diagram.py"
ORDERS = FIXTURE / "catalog" / "engineering" / "software-deployment-patterns" / "sdp-orders.yaml"


def run_validate(workspace: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(VALIDATE), "--workspace", str(workspace)],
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


class ProductHostedOnTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.workspace = Path(self._tmp.name) / "workspace"
        shutil.copytree(FIXTURE, self.workspace)

    def orders_path(self) -> Path:
        return self.workspace / "catalog" / "engineering" / "software-deployment-patterns" / "sdp-orders.yaml"

    def load_orders(self) -> dict:
        return yaml.safe_load(self.orders_path().read_text(encoding="utf-8"))

    def write_orders(self, data: dict) -> None:
        self.orders_path().write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    def example_rows(self, page: dict) -> list[dict]:
        return [row for row in page["requirements"] if row["label"].startswith("Example Product Requirements /")]

    def test_fixture_and_v129_examples_validate(self) -> None:
        fixture = run_validate(FIXTURE)
        self.assertEqual(fixture.returncode, 0, fixture.stdout + fixture.stderr)
        examples = run_validate(REPO_ROOT / "examples")
        self.assertEqual(examples.returncode, 0, examples.stdout + examples.stderr)

    def test_orders_and_billing_match_sample_marks(self) -> None:
        data = browser_payload(FIXTURE, Path(self._tmp.name) / "site" / "index.html")
        orders = next(item for item in data["objects"] if item["uid"] == "01JEXAMP00-SD01")
        page = orders["productPage"]
        self.assertIn("hosted on PostgreSQL Database", page["hostedOnHtml"])
        self.assertIn("product=01JEXAMP00-SD01", page["hostedOnHtml"])
        self.assertIn("setup=multi-az", page["hostedOnHtml"])
        self.assertIn('class="hosted-on"', page["hostedOnHtml"])
        self.assertIn("Host kind: container", page["diagramHtml"])
        self.assertIn("PostgreSQL engine: standby", page["diagramHtml"])
        self.assertIn("hosted on PostgreSQL Database", page["diagramHtml"])
        rows = {row["requirementId"]: row for row in self.example_rows(page)}
        self.assertEqual(rows["availability-target"]["status"], "Met by PostgreSQL Database 2.3.0, Multi-AZ")
        self.assertEqual(rows["availability-target"]["appliesTo"], "Orders")
        self.assertEqual(rows["encryption-at-rest"]["status"], "Met by itself")
        self.assertEqual(rows["data-retention"]["status"], "Gap")
        self.assertEqual(page["gapLine"], "1 gap")
        service = page["services"][0]
        self.assertEqual(service["name"], "PostgreSQL Database")
        self.assertEqual(service["versionPinned"], "2.3.0")
        self.assertEqual(service["currentVersion"], "2.3.0")
        self.assertEqual(service["setup"], "multi-az")
        self.assertEqual(service["requirementsMet"], 1)

        billing = next(item for item in data["objects"] if item["uid"] == "01JEXAMP00-SD02")
        billing_rows = {row["requirementId"]: row for row in self.example_rows(billing["productPage"])}
        self.assertEqual(billing_rows["availability-target"]["status"], "Gap")
        self.assertEqual(billing_rows["encryption-at-rest"]["status"], "Met by PostgreSQL Database 2.3.0, Single-zone")
        self.assertEqual(billing_rows["data-retention"]["status"], "Gap")
        self.assertEqual(billing["productPage"]["gapLine"], "2 gaps")

        postgres = next(item for item in data["objects"] if item["uid"] == "01JEXAMP00-PG01")
        view = postgres["definitionPage"]["consumerViews"]["01JEXAMP00-SD01"]
        self.assertTrue(view["highlight"])
        self.assertEqual(view["pinnedBy"], "Pinned by Orders")
        self.assertEqual(view["setup"], "multi-az")
        self.assertIn(
            "Gap: Example Product Requirements / data-retention: Data must be retained for 7 years. is met neither by Orders nor by PostgreSQL Database 2.3.0, Multi-AZ",
            view["gaps"],
        )
        missing = postgres["definitionPage"]["consumerViews"].get("01JEXAMP00-SD99")
        self.assertIsNone(missing)

    def test_inherited_load_balancer_can_be_pinned(self) -> None:
        data = browser_payload(FIXTURE, Path(self._tmp.name) / "site" / "index.html")
        storefront = next(item for item in data["objects"] if item["uid"] == "01JEXAMP00-SD03")
        names = [row["name"] for row in storefront["productPage"]["services"]]
        self.assertIn("Example Load Balancer", names)
        html = " ".join(line["html"] for line in storefront["productPage"]["groupLines"])
        self.assertIn("hosted on Example Load Balancer", html)
        self.assertIn("setup=standard", html)

    def test_orders_diagram_draws_pinned_pattern(self) -> None:
        output = Path(self._tmp.name) / "orders.html"
        result = subprocess.run(
            [sys.executable, str(DIAGRAM), "--workspace", str(FIXTURE), "--sdp", "01JEXAMP00-SD01", "--output", str(output)],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        text = output.read_text(encoding="utf-8")
        self.assertIn("hosted on PostgreSQL Database", text)
        self.assertIn('class="hosted-on"', text)
        self.assertRegex(text, r'<a class="hosted-on" href="[^"]+">\s*<text class="gl hosted-on-line"[^>]*>hosted on PostgreSQL Database</text>')
        self.assertIn("Host kind: container", text)
        self.assertIn("PostgreSQL engine: standby", text)
        component_at = text.find(">Orders data</text>")
        host_at = text.find("Host kind: container")
        self.assertGreater(component_at, 0)
        self.assertGreater(host_at, component_at)

    def test_product_component_runs_on_other_definition_draws_container(self) -> None:
        host_path = self.workspace / "catalog" / "shared-services" / "hosts" / "host-example-vm.yaml"
        host_path.write_text(
            yaml.safe_dump(
                {
                    "schemaVersion": "1.0",
                    "uid": "01JEXAMP00-HS02",
                    "type": "host",
                    "name": "Example VM host",
                    "serviceRole": "definition",
                    "catalogStatus": "incomplete",
                    "lifecycleStatus": "candidate",
                    "definitionVersion": "1.0.0",
                    "deploymentPattern": {"hostKind": "virtual_machine"},
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        component_path = self.workspace / "catalog" / "engineering" / "product-components" / "product-component-storefront.yaml"
        component = yaml.safe_load(component_path.read_text(encoding="utf-8"))
        component["runsOn"] = "01JEXAMP00-HS02"
        component_path.write_text(yaml.safe_dump(component, sort_keys=False), encoding="utf-8")
        storefront_path = self.workspace / "catalog" / "engineering" / "software-deployment-patterns" / "sdp-storefront.yaml"
        storefront = yaml.safe_load(storefront_path.read_text(encoding="utf-8"))
        storefront["serviceUses"].append({"definition": "01JEXAMP00-HS02", "version": "1.0.0"})
        storefront_path.write_text(yaml.safe_dump(storefront, sort_keys=False), encoding="utf-8")
        result = run_validate(self.workspace)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        output = Path(self._tmp.name) / "storefront-vm.html"
        diagram = subprocess.run(
            [sys.executable, str(DIAGRAM), "--workspace", str(self.workspace), "--sdp", "01JEXAMP00-SD03", "--output", str(output)],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(diagram.returncode, 0, diagram.stderr)
        text = output.read_text(encoding="utf-8")
        self.assertIn("Example VM host", text)
        self.assertRegex(text, r'<a class="hosted-on" href="[^"]+">\s*<text class="gl hosted-on-line"[^>]*>hosted on Example VM host</text>')
        self.assertIn("Host kind: virtual machine", text)
        storefront_at = text.find(">Storefront</text>")
        host_at = text.find("Host kind: virtual machine")
        vm_at = text.find("Example VM host")
        substrate_at = text.find("Example container host")
        self.assertGreater(storefront_at, 0)
        self.assertGreater(host_at, storefront_at)
        self.assertGreater(vm_at, 0)
        self.assertGreater(substrate_at, 0)

    def _drop_service_role(self, path: Path) -> dict:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        data.pop("serviceRole", None)
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return data

    def test_omitted_service_role_keeps_location_defined_pins(self) -> None:
        postgres_path = self.workspace / "catalog" / "shared-services" / "data-store-services" / "data-store-service-postgresql-database.yaml"
        self._drop_service_role(postgres_path)
        host_path = self.workspace / "catalog" / "shared-services" / "hosts" / "host-example-container.yaml"
        self._drop_service_role(host_path)
        result = run_validate(self.workspace)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("does not consume PostgreSQL Database", result.stdout)
        self.assertNotIn("does not consume Example container host", result.stdout)

        orders = Path(self._tmp.name) / "orders-location.html"
        orders_run = subprocess.run(
            [sys.executable, str(DIAGRAM), "--workspace", str(self.workspace), "--sdp", "01JEXAMP00-SD01", "--output", str(orders)],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(orders_run.returncode, 0, orders_run.stderr)
        orders_text = orders.read_text(encoding="utf-8")
        self.assertRegex(orders_text, r'<a class="hosted-on" href="[^"]+">\s*<text class="gl hosted-on-line"[^>]*>hosted on PostgreSQL Database</text>')
        self.assertIn("Host kind: container", orders_text)
        self.assertIn("PostgreSQL engine: standby", orders_text)

        storefront = Path(self._tmp.name) / "storefront-location.html"
        storefront_run = subprocess.run(
            [sys.executable, str(DIAGRAM), "--workspace", str(self.workspace), "--sdp", "01JEXAMP00-SD03", "--output", str(storefront)],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(storefront_run.returncode, 0, storefront_run.stderr)
        storefront_text = storefront.read_text(encoding="utf-8")
        self.assertRegex(storefront_text, r'<a class="hosted-on" href="[^"]+">\s*<text class="gc hosted-on-line"[^>]*>hosted on Example container host</text>')

    def test_omitted_service_role_vm_host_draws_nested_container(self) -> None:
        host_path = self.workspace / "catalog" / "shared-services" / "hosts" / "host-example-vm.yaml"
        host_path.write_text(
            yaml.safe_dump(
                {
                    "schemaVersion": "1.0",
                    "uid": "01JEXAMP00-HS02",
                    "type": "host",
                    "name": "Example VM host",
                    "catalogStatus": "incomplete",
                    "lifecycleStatus": "candidate",
                    "definitionVersion": "1.0.0",
                    "setups": [{"id": "standard", "name": "standard", "description": "One VM setup"}],
                    "deploymentPattern": {
                        "hostKind": "virtual_machine",
                        "networkZones": [{"id": "ops", "name": "Operations"}],
                        "serviceGroups": [{"name": "runtime", "members": []}],
                    },
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        component_path = self.workspace / "catalog" / "engineering" / "product-components" / "product-component-storefront.yaml"
        component = yaml.safe_load(component_path.read_text(encoding="utf-8"))
        component["runsOn"] = "01JEXAMP00-HS02"
        component_path.write_text(yaml.safe_dump(component, sort_keys=False), encoding="utf-8")
        storefront_path = self.workspace / "catalog" / "engineering" / "software-deployment-patterns" / "sdp-storefront.yaml"
        storefront = yaml.safe_load(storefront_path.read_text(encoding="utf-8"))
        storefront["serviceUses"].append({"definition": "01JEXAMP00-HS02", "version": "1.0.0", "setup": "standard"})
        storefront_path.write_text(yaml.safe_dump(storefront, sort_keys=False), encoding="utf-8")
        result = run_validate(self.workspace)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("does not consume Example VM host", result.stdout)
        output = Path(self._tmp.name) / "storefront-vm-location.html"
        diagram = subprocess.run(
            [sys.executable, str(DIAGRAM), "--workspace", str(self.workspace), "--sdp", "01JEXAMP00-SD03", "--output", str(output)],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(diagram.returncode, 0, diagram.stderr)
        self.assertNotIn("conflict: Storefront runsOn Example VM host", diagram.stderr)
        text = output.read_text(encoding="utf-8")
        self.assertRegex(text, r'<a class="hosted-on" href="[^"]+">\s*<text class="gl hosted-on-line"[^>]*>hosted on Example VM host</text>')
        self.assertIn("Host kind: virtual machine", text)
        self.assertIn("Operations", text)
        deployment = text.split('id="deployment"', 1)[1]
        self.assertRegex(
            deployment,
            r'<g class="group" data-id="01JEXAMP00-HS01"[^>]*>[\s\S]*data-id="01JEXAMP00-HS02:01JEXAMP00-PC01"',
        )
        self.assertRegex(
            deployment,
            r'<g class="group store" data-id="01JEXAMP00-HS02:01JEXAMP00-PC01"[^>]*>[\s\S]*<g class="node" data-id="01JEXAMP00-PC01">[\s\S]*?</g>\s*</g>',
        )
        self.assertNotIn("conflict: Storefront runsOn Example VM host", text)
        self.assertNotIn("Recorded conflicts", text)

    def test_standalone_diagram_page_links_to_catalog(self) -> None:
        site = Path(self._tmp.name) / "site" / "index.html"
        browser_payload(FIXTURE, site)
        pages = list((site.parent / "diagrams").glob("*.html"))
        self.assertTrue(pages)
        text = "\n".join(path.read_text(encoding="utf-8") for path in pages)
        self.assertIn('href="../index.html?', text)
        self.assertRegex(text, r'<a class="hosted-on" href="\.\./index\.html\?[^"]+">')

    def test_storefront_diagram_links_substrate_and_edge(self) -> None:
        output = Path(self._tmp.name) / "storefront.html"
        result = subprocess.run(
            [sys.executable, str(DIAGRAM), "--workspace", str(FIXTURE), "--sdp", "01JEXAMP00-SD03", "--output", str(output)],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        text = output.read_text(encoding="utf-8")
        self.assertRegex(text, r'<a class="hosted-on" href="[^"]+">\s*<text class="gc hosted-on-line"[^>]*>hosted on Example container host</text>')
        self.assertRegex(text, r'<a class="hosted-on" href="[^"]+setup=standard[^"]*">\s*<text class="gl hosted-on-line"[^>]*>hosted on Example Load Balancer</text>')

    def test_svg_dir_named_diagrams_keeps_html_hrefs_unprefixed(self) -> None:
        output = Path(self._tmp.name) / "storefront.html"
        svg_dir = Path(self._tmp.name) / "diagrams"
        result = subprocess.run(
            [
                sys.executable,
                str(DIAGRAM),
                "--workspace",
                str(FIXTURE),
                "--sdp",
                "01JEXAMP00-SD03",
                "--output",
                str(output),
                "--svg-dir",
                str(svg_dir),
            ],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        text = output.read_text(encoding="utf-8")
        self.assertRegex(text, r'<a class="hosted-on" href="index\.html\?[^"]+">')
        self.assertNotRegex(text, r'<a class="hosted-on" href="\.\./index\.html')

    def test_no_setup_earlier_pin_draws_stored_pattern(self) -> None:
        postgres_path = self.workspace / "catalog" / "shared-services" / "data-store-services" / "data-store-service-postgresql-database.yaml"
        postgres = yaml.safe_load(postgres_path.read_text(encoding="utf-8"))
        stored_pattern = postgres["deploymentPattern"]
        postgres["definitionVersion"] = "3.0.0"
        postgres["deploymentPattern"] = dict(stored_pattern)
        postgres["deploymentPattern"]["hostKind"] = "virtual_machine"
        postgres["changelog"] = [
            {"version": "3.0.0", "date": "2026-12-29", "change": "major", "summary": "Host kind changed"},
            {
                "version": "2.3.0",
                "date": "2026-12-15",
                "change": "minor",
                "summary": "Added the multi-az setup",
                "setups": postgres["setups"],
                "deploymentPattern": stored_pattern,
                "requirementImplementations": postgres["requirementImplementations"],
            },
            {"version": "2.2.0", "date": "2026-10-01", "change": "minor", "summary": "First versioned release"},
        ]
        postgres_path.write_text(yaml.safe_dump(postgres, sort_keys=False), encoding="utf-8")
        orders = self.load_orders()
        orders["serviceUses"] = [{"definition": "01JEXAMP00-PG01", "version": "2.3.0"}]
        self.write_orders(orders)
        payload = browser_payload(self.workspace, Path(self._tmp.name) / "site" / "index.html")
        page = next(item for item in payload["objects"] if item["uid"] == "01JEXAMP00-SD01")["productPage"]
        self.assertIn("Host kind: container", page["diagramHtml"])
        self.assertNotIn("Host kind: virtual machine", page["diagramHtml"])
        output = Path(self._tmp.name) / "orders-earlier.html"
        result = subprocess.run(
            [sys.executable, str(DIAGRAM), "--workspace", str(self.workspace), "--sdp", "01JEXAMP00-SD01", "--output", str(output)],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        diagram = output.read_text(encoding="utf-8")
        self.assertIn("Host kind: container", diagram)
        self.assertNotIn("Host kind: virtual machine", diagram)

    def test_unconsumed_service_uses_matches_technology_identity_sample(self) -> None:
        data = self.load_orders()
        data["serviceUses"] = [{"definition": "01JEXAMP00-NS01"}]
        self.write_orders(data)
        result = run_validate(self.workspace)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "ERROR serviceUses[0]: Orders does not consume Example Load Balancer (01JEXAMP00-NS01)",
            result.stdout,
        )

    def test_inherited_edge_pin_is_consumed(self) -> None:
        result = run_validate(FIXTURE)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("does not consume Example Load Balancer", result.stdout)

    def test_invalid_pins_fail_validation(self) -> None:
        data = self.load_orders()
        data["serviceUses"][0]["setup"] = "multi-region"
        self.write_orders(data)
        result = run_validate(self.workspace)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("serviceUses setup multi-region is not a setup of PostgreSQL Database (01JEXAMP00-PG01)", result.stdout)

        data = yaml.safe_load(ORDERS.read_text(encoding="utf-8"))
        data["serviceUses"][0]["version"] = "9.0.0"
        self.write_orders(data)
        result = run_validate(self.workspace)
        self.assertIn("newer than PostgreSQL Database (01JEXAMP00-PG01) current version 2.3.0", result.stdout)

        data = yaml.safe_load(ORDERS.read_text(encoding="utf-8"))
        data["serviceUses"][0]["version"] = "2.1.0"
        self.write_orders(data)
        result = run_validate(self.workspace)
        self.assertIn("pins version 2.1.0 that is not recorded on PostgreSQL Database (01JEXAMP00-PG01)", result.stdout)

        data = yaml.safe_load(ORDERS.read_text(encoding="utf-8"))
        data["serviceNeeds"] = []
        self.write_orders(data)
        result = run_validate(self.workspace)
        self.assertIn("ERROR serviceNeeds is not a supported field", result.stdout)

    def test_leading_v_is_the_same_version(self) -> None:
        data = self.load_orders()
        data["serviceUses"][0]["version"] = "v2.3.0"
        self.write_orders(data)
        result = run_validate(self.workspace)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_invalid_pin_still_renders_note(self) -> None:
        data = self.load_orders()
        data["serviceUses"][0]["version"] = "2.1.0"
        self.write_orders(data)
        payload = browser_payload(self.workspace, Path(self._tmp.name) / "site" / "index.html")
        orders = next(item for item in payload["objects"] if item["uid"] == "01JEXAMP00-SD01")
        self.assertIn("PostgreSQL Database: invalid service pin; run draft validate", orders["productPage"]["notes"])
        self.assertNotIn("setup=multi-az", orders["productPage"]["hostedOnHtml"])

    def test_missing_service_evidence_is_a_gap(self) -> None:
        data = self.load_orders()
        data["requirementImplementations"] = [
            entry for entry in data["requirementImplementations"] if entry.get("requirementId") != "availability-target"
        ]
        self.write_orders(data)
        payload = browser_payload(self.workspace, Path(self._tmp.name) / "site" / "index.html")
        orders = next(item for item in payload["objects"] if item["uid"] == "01JEXAMP00-SD01")
        rows = {row["requirementId"]: row for row in self.example_rows(orders["productPage"])}
        self.assertEqual(rows["availability-target"]["status"], "Gap")

    def test_deployment_configuration_ref_requires_consumption_and_setup_capability(self) -> None:
        data = self.load_orders()
        for entry in data["requirementImplementations"]:
            if entry.get("requirementId") == "availability-target":
                entry["ref"] = "01JEXAMP00-NS01"
        self.write_orders(data)
        unconsumed = run_validate(self.workspace)
        combined = unconsumed.stdout + unconsumed.stderr
        self.assertIn(
            "[Orders] Update requirementImplementation for Example Product Requirements / availability-target because mechanism 'deploymentConfiguration' does not resolve against the object",
            combined,
        )

        data = self.load_orders()
        data["serviceUses"][0]["setup"] = "single-zone"
        self.write_orders(data)
        missing_capability = run_validate(self.workspace)
        combined = missing_capability.stdout + missing_capability.stderr
        self.assertIn(
            "[Orders] Update requirementImplementation for Example Product Requirements / availability-target because mechanism 'deploymentConfiguration' does not resolve against the object",
            combined,
        )

        self.orders_path().write_text(ORDERS.read_text(encoding="utf-8"), encoding="utf-8")
        accepted = run_validate(self.workspace)
        self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
        self.assertNotIn(
            "[Orders] Update requirementImplementation for Example Product Requirements / availability-target because mechanism 'deploymentConfiguration' does not resolve against the object",
            accepted.stdout + accepted.stderr,
        )

    def test_not_compliant_service_evidence_keeps_the_suffix(self) -> None:
        data = self.load_orders()
        for entry in data["requirementImplementations"]:
            if entry.get("requirementId") == "availability-target":
                entry["status"] = "not-compliant"
        self.write_orders(data)
        payload = browser_payload(self.workspace, Path(self._tmp.name) / "site" / "index.html")
        orders = next(item for item in payload["objects"] if item["uid"] == "01JEXAMP00-SD01")
        rows = {row["requirementId"]: row for row in self.example_rows(orders["productPage"])}
        self.assertEqual(
            rows["availability-target"]["status"],
            "Met by PostgreSQL Database 2.3.0, Multi-AZ (product records not-compliant)",
        )

    def test_browser_wires_hosted_on_click_through(self) -> None:
        browser_js = (REPO_ROOT / "framework" / "browser" / "draft-browser.js").read_text(encoding="utf-8")
        self.assertIn("productHostedOnMarkup", browser_js)
        self.assertIn("pinnedBy", browser_js)
        self.assertIn("does not consume this definition", browser_js)
        hosted_fn = browser_js.split("function productHostedOnMarkup", 1)[1].split("function ", 1)[0]
        self.assertNotIn("page.diagramHtml", hosted_fn)
        self.assertIn("href.startsWith('../index.html')", browser_js)
        self.assertNotIn("Deployment diagram", hosted_fn)
        self.assertNotIn("confirmation", ORDERS.read_text(encoding="utf-8"))
