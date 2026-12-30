"""Demo 1: AI gateway becomes a network service (ai-gateway-consolidated)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS = REPO_ROOT / "framework" / "tools"
sys.path.insert(0, str(TOOLS))

import validate  # noqa: E402

VALIDATE = TOOLS / "validate.py"
DRAFT = TOOLS / "draft.py"
BROWSER = TOOLS / "generate_browser.py"
DIAGRAM = TOOLS / "generate_diagram.py"
AI_CAP = "01KTWS3D6T-5TAZ"
AI_GROUP = REPO_ROOT / "framework" / "configurations" / "requirement-groups" / "requirement-group-ai-gateway.yaml"
NET_GROUP = REPO_ROOT / "framework" / "configurations" / "requirement-groups" / "requirement-group-network-service.yaml"
NET_SCHEMA = REPO_ROOT / "framework" / "schemas" / "network-service.schema.yaml"
AI_SCHEMA = REPO_ROOT / "framework" / "schemas" / "ai-gateway.schema.yaml"
RG_SCHEMA = REPO_ROOT / "framework" / "schemas" / "requirement-group.schema.yaml"
RA_FILE = REPO_ROOT / "community" / "reference-architectures" / "ra-ai-enabled-application.yaml"

AI_REQS = ("model-routing", "token-rate-limiting", "pii-masking", "audit-logging")
NET_REQS = ("network-function", "network-topology-definition", "protocol-governance")


def load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def gateway(**overrides) -> dict:
    obj = {
        "schemaVersion": "1.0",
        "uid": "01JEXAMP10-A1G1",
        "type": "ai_gateway",
        "name": "Enterprise AI Gateway",
        "deliveryModel": "paas",
        "catalogStatus": "incomplete",
        "lifecycleStatus": "candidate",
        "vendor": "ExampleVendor",
        "productName": "Example Gateway",
        "productVersion": "1.0",
        "capabilities": [],
    }
    obj.update(overrides)
    return obj


def network_service(**overrides) -> dict:
    obj = {
        "schemaVersion": "1.0",
        "uid": "01JEXAMP10-NET1",
        "type": "network_service",
        "name": "Edge Load Balancer",
        "deliveryModel": "paas",
        "catalogStatus": "incomplete",
        "lifecycleStatus": "candidate",
        "vendor": "ExampleVendor",
        "productName": "Example LB",
        "productVersion": "1.0",
        "capabilities": [],
    }
    obj.update(overrides)
    return obj


def applied_requirement_ids(group: dict, obj: dict) -> list[str]:
    if not validate.requirement_group_applies_to_object(group, obj):
        return []
    return [
        str(requirement["id"])
        for requirement in group.get("requirements") or []
        if isinstance(requirement, dict) and validate.requirement_applies_to_object(requirement, obj)
    ]


class AiGatewayConsolidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ai_group = load_yaml(AI_GROUP)
        self.net_group = load_yaml(NET_GROUP)

    def workspace(self) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "ws"
        (root / "catalog" / "shared-services" / "network-services").mkdir(parents=True)
        return root

    def run_validate(self, workspace: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(VALIDATE), "--workspace", str(workspace), "--no-baseline"],
            capture_output=True,
            text=True,
            check=False,
        )

    def run_draft(self, workspace: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(DRAFT), "migrate", "--ai-gateway", "--workspace", str(workspace), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_ai_requirement_group_applies_to_network_service_with_capability(self) -> None:
        self.assertIn("network_service", self.ai_group["appliesTo"])
        self.assertIn("ai_gateway", self.ai_group["appliesTo"])
        migrated = network_service(
            uid="01JEXAMP10-A1G1",
            name="Enterprise AI Gateway",
            capabilities=[AI_CAP],
        )
        self.assertTrue(validate.requirement_group_applies_to_object(self.ai_group, migrated))
        self.assertEqual(applied_requirement_ids(self.ai_group, migrated), list(AI_REQS))
        for requirement in self.ai_group["requirements"]:
            self.assertEqual(
                requirement["applicability"],
                {
                    "anyOf": [
                        {"field": "type", "equals": "ai_gateway"},
                        {"field": "capabilities", "contains": AI_CAP},
                    ]
                },
            )

    def test_network_requirements_skip_ai_gateway_capability_and_keep_other_services(self) -> None:
        ordinary = network_service()
        gateway_service = network_service(capabilities=[AI_CAP, "01KSWVZSZ5-M0FR"])
        self.assertEqual(applied_requirement_ids(self.net_group, ordinary), list(NET_REQS))
        self.assertEqual(applied_requirement_ids(self.net_group, gateway_service), [])
        self.assertEqual(applied_requirement_ids(self.ai_group, gateway_service), list(AI_REQS))
        for requirement in self.net_group["requirements"]:
            self.assertEqual(
                requirement["applicability"],
                {"allOf": [{"field": "capabilities", "notContains": AI_CAP}]},
            )
            self.assertIn(requirement["id"], NET_REQS)

    def test_not_contains_matches_absent_empty_or_missing_uid(self) -> None:
        clause = {"field": "capabilities", "notContains": AI_CAP}
        self.assertTrue(validate.applicability_clause_matches({}, clause))
        self.assertTrue(validate.applicability_clause_matches({"capabilities": []}, clause))
        self.assertTrue(validate.applicability_clause_matches({"capabilities": ["01KSWVZSZ5-M0FR"]}, clause))
        self.assertFalse(validate.applicability_clause_matches({"capabilities": [AI_CAP]}, clause))
        schema = load_yaml(RG_SCHEMA)
        self.assertIn("notContains", schema["requirement"]["fieldDescriptions"]["applicability"])

    def test_network_service_declares_optional_model_routing(self) -> None:
        schema = load_yaml(NET_SCHEMA)
        self.assertIn("modelRouting", schema["optionalFields"])
        self.assertNotIn("modelRouting", schema["requiredFields"])
        self.assertEqual(schema["fieldTypes"]["modelRouting"], "str")
        model_routing = next(item for item in self.ai_group["requirements"] if item["id"] == "model-routing")
        field_keys = [item.get("key") for item in model_routing["canBeSatisfiedBy"] if item.get("mechanism") == "field"]
        self.assertEqual(field_keys, ["modelRouting"])

    def test_network_requirement_descriptions_keep_bgp_and_vlan_as_examples(self) -> None:
        by_id = {item["id"]: item for item in self.net_group["requirements"]}
        self.assertEqual(by_id["network-function"]["description"], "The network service must declare what network function it performs.")
        self.assertEqual(
            by_id["network-topology-definition"]["description"],
            "The network service must declare what network segments, zones, or routing domains it defines or manages.",
        )
        self.assertEqual(
            by_id["protocol-governance"]["description"],
            "The network service must declare which network protocols it participates in.",
        )
        self.assertEqual(
            by_id["protocol-governance"]["canBeSatisfiedBy"][0]["example"],
            "protocols: [BGP, OSPF, VLAN]",
        )
        for requirement in self.net_group["requirements"]:
            self.assertNotIn("BGP", requirement["description"])
            self.assertNotIn("VLAN", requirement["description"])

    def test_unmigrated_ai_gateway_keeps_requirements_and_warns(self) -> None:
        workspace = self.workspace()
        path = workspace / "catalog" / "shared-services" / "network-services" / "ai-gateway-enterprise.yaml"
        write_yaml(path, gateway())
        result = self.run_validate(workspace)
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        self.assertIn("WARNING deprecated type ai_gateway: migrate to network_service with the AI Gateway capability", combined)
        self.assertNotIn("FAIL catalog/shared-services/network-services/ai-gateway-enterprise.yaml", combined)
        self.assertEqual(applied_requirement_ids(self.ai_group, gateway()), list(AI_REQS))
        self.assertEqual(applied_requirement_ids(self.net_group, gateway()), [])
        self.assertTrue(load_yaml(AI_SCHEMA).get("deprecated"))

    def test_migrated_gateway_with_model_routing_applies_ai_requirements_only(self) -> None:
        obj = network_service(
            uid="01JEXAMP10-A1G1",
            name="Enterprise AI Gateway",
            capabilities=[AI_CAP],
            modelRouting="Routes to approved models with failover",
        )
        self.assertEqual(applied_requirement_ids(self.ai_group, obj), list(AI_REQS))
        self.assertEqual(applied_requirement_ids(self.net_group, obj), [])
        self.assertTrue(
            validate.implementation_resolves(
                obj,
                {"mechanism": "field", "key": "modelRouting", "status": "satisfied"},
                {},
            )
        )

    def test_dry_run_lists_changes_and_does_not_write(self) -> None:
        workspace = self.workspace()
        path = workspace / "catalog" / "shared-services" / "network-services" / "ai-gateway-enterprise.yaml"
        original = gateway()
        write_yaml(path, original)
        before = path.read_text(encoding="utf-8")
        result = self.run_draft(workspace, "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("01JEXAMP10-A1G1  catalog/shared-services/network-services/ai-gateway-enterprise.yaml", result.stdout)
        self.assertIn("ai_gateway -> network_service, + capabilities 01KTWS3D6T-5TAZ, uid kept", result.stdout)
        self.assertIn("1 object would change", result.stdout)
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_write_rewrites_in_place_keeping_uid_path_and_fields(self) -> None:
        workspace = self.workspace()
        path = workspace / "catalog" / "shared-services" / "network-services" / "ai-gateway-enterprise.yaml"
        original = gateway(description="Shared LLM proxy", tags=["ai"], modelRouting="Keep this routing text")
        write_yaml(path, original)
        result = self.run_draft(workspace, "--write")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1 object changed", result.stdout)
        self.assertTrue(path.exists())
        migrated = load_yaml(path)
        self.assertEqual(migrated["type"], "network_service")
        self.assertEqual(migrated["uid"], "01JEXAMP10-A1G1")
        self.assertEqual(migrated["name"], "Enterprise AI Gateway")
        self.assertEqual(migrated["description"], "Shared LLM proxy")
        self.assertEqual(migrated["tags"], ["ai"])
        self.assertEqual(migrated["modelRouting"], "Keep this routing text")
        self.assertIn(AI_CAP, migrated["capabilities"])
        self.assertEqual(path.name, "ai-gateway-enterprise.yaml")

    def test_write_does_not_generate_model_routing(self) -> None:
        workspace = self.workspace()
        path = workspace / "catalog" / "shared-services" / "network-services" / "ai-gateway-enterprise.yaml"
        write_yaml(path, gateway())
        result = self.run_draft(workspace, "--write")
        self.assertEqual(result.returncode, 0, result.stderr)
        migrated = load_yaml(path)
        self.assertNotIn("modelRouting", migrated)

    def test_existing_capability_is_not_duplicated(self) -> None:
        workspace = self.workspace()
        path = workspace / "catalog" / "shared-services" / "ai-gateway-partner.yaml"
        write_yaml(path, gateway(uid="01JEXAMP10-A1G2", name="Partner AI Gateway", capabilities=[AI_CAP]))
        result = self.run_draft(workspace, "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("01JEXAMP10-A1G2  catalog/shared-services/ai-gateway-partner.yaml", result.stdout)
        self.assertIn("ai_gateway -> network_service, uid kept", result.stdout)
        self.assertNotIn("+ capabilities", result.stdout)

    def test_objects_print_in_uid_order(self) -> None:
        workspace = self.workspace()
        write_yaml(
            workspace / "catalog" / "shared-services" / "network-services" / "b.yaml",
            gateway(uid="01JEXAMP10-A1G2", name="Second"),
        )
        write_yaml(
            workspace / "catalog" / "shared-services" / "network-services" / "a.yaml",
            gateway(uid="01JEXAMP10-A1G1", name="First"),
        )
        result = self.run_draft(workspace, "--dry-run")
        first = result.stdout.index("01JEXAMP10-A1G1")
        second = result.stdout.index("01JEXAMP10-A1G2")
        self.assertLess(first, second)
        self.assertIn("2 objects would change", result.stdout)

    def test_no_remaining_gateways_exits_zero(self) -> None:
        workspace = self.workspace()
        write_yaml(
            workspace / "catalog" / "shared-services" / "network-services" / "lb.yaml",
            network_service(),
        )
        dry = self.run_draft(workspace, "--dry-run")
        write = self.run_draft(workspace, "--write")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertEqual(write.returncode, 0, write.stderr)
        self.assertIn("0 objects would change", dry.stdout)
        self.assertIn("0 objects changed", write.stdout)

    def test_unreadable_file_exits_one(self) -> None:
        workspace = self.workspace()
        path = workspace / "catalog" / "shared-services" / "network-services" / "broken.yaml"
        path.write_text(":\n  - not: valid: yaml: [", encoding="utf-8")
        result = self.run_draft(workspace, "--dry-run")
        self.assertEqual(result.returncode, 1)

    def test_references_keep_resolving_after_migration(self) -> None:
        workspace = self.workspace()
        gateway_path = workspace / "catalog" / "shared-services" / "network-services" / "ai-gateway-enterprise.yaml"
        write_yaml(gateway_path, gateway())
        ra_path = workspace / "catalog" / "governance" / "reference-architectures" / "ra-ai.yaml"
        write_yaml(
            ra_path,
            {
                "schemaVersion": "1.0",
                "uid": "01JEXAMP10-RA01",
                "type": "reference_architecture",
                "name": "AI Pattern",
                "catalogStatus": "incomplete",
                "lifecycleStatus": "candidate",
                "serviceGroups": [
                    {
                        "name": "AI Gateway Tier",
                        "deployableObjects": [
                            {
                                "ref": "01JEXAMP10-A1G1",
                                "diagramTier": "utility",
                            }
                        ],
                    }
                ],
            },
        )
        ra_before = ra_path.read_text(encoding="utf-8")
        community_before = RA_FILE.read_text(encoding="utf-8")
        result = self.run_draft(workspace, "--write")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(ra_path.read_text(encoding="utf-8"), ra_before)
        self.assertEqual(RA_FILE.read_text(encoding="utf-8"), community_before)
        migrated = load_yaml(gateway_path)
        self.assertEqual(migrated["uid"], "01JEXAMP10-A1G1")
        self.assertEqual(migrated["type"], "network_service")
        validation = self.run_validate(workspace)
        combined = validation.stdout + validation.stderr
        self.assertEqual(validation.returncode, 0, combined)
        self.assertNotIn("unknown object '01JEXAMP10-A1G1'", combined)
        self.assertIn("PASS", combined)

    def test_browser_lists_migrated_gateway_under_network_services(self) -> None:
        workspace = self.workspace()
        path = workspace / "catalog" / "shared-services" / "network-services" / "ai-gateway-enterprise.yaml"
        write_yaml(path, gateway())
        self.run_draft(workspace, "--write")
        out = Path(tempfile.mkdtemp()) / "index.html"
        self.addCleanup(lambda: None)
        proc = subprocess.run(
            [
                sys.executable,
                str(BROWSER),
                "--workspace",
                str(workspace),
                "--output",
                str(out),
                "--skip-validation",
                "--skip-user-manual",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = (out.parent / "assets" / "browser-data.js").read_text(encoding="utf-8")
        data = json.loads(text[text.index("{") : text.rindex("}") + 1])
        objects = {item["uid"]: item for item in data["objects"]}
        migrated = objects["01JEXAMP10-A1G1"]
        self.assertEqual(migrated["type"], "network_service")
        self.assertTrue(migrated["typeLabel"].startswith("NetworkService"))
        self.assertIn(AI_CAP, migrated["capabilities"])
        self.assertFalse(migrated.get("deprecatedType"))
        js = (REPO_ROOT / "framework" / "browser" / "draft-browser.js").read_text(encoding="utf-8")
        self.assertIn("label: 'Network Services', types: ['network_service']", js)
        self.assertIn("Deprecated", js)
        self.assertIn("AI Gateways", js)

    def test_unmigrated_gateway_keeps_legacy_browser_treatment(self) -> None:
        workspace = self.workspace()
        path = workspace / "catalog" / "shared-services" / "network-services" / "ai-gateway-enterprise.yaml"
        write_yaml(path, gateway())
        out = Path(tempfile.mkdtemp()) / "index.html"
        proc = subprocess.run(
            [
                sys.executable,
                str(BROWSER),
                "--workspace",
                str(workspace),
                "--output",
                str(out),
                "--skip-validation",
                "--skip-user-manual",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = (out.parent / "assets" / "browser-data.js").read_text(encoding="utf-8")
        data = json.loads(text[text.index("{") : text.rindex("}") + 1])
        objects = {item["uid"]: item for item in data["objects"]}
        legacy = objects["01JEXAMP10-A1G1"]
        self.assertEqual(legacy["type"], "ai_gateway")
        self.assertEqual(legacy["typeLabel"], "ai gateway")
        self.assertTrue(legacy["deprecatedType"])
        js = (REPO_ROOT / "framework" / "browser" / "draft-browser.js").read_text(encoding="utf-8")
        self.assertIn("hasLegacyAiGateways", js)
        self.assertIn("if (present)", js)

    def test_diagram_shows_migrated_gateway_as_network_and_unmigrated_as_ai_gateway(self) -> None:
        sys.path.insert(0, str(TOOLS))
        import generate_diagram  # noqa: E402
        from generate_c4 import load_catalog  # noqa: E402

        self.assertEqual(generate_diagram.CHIP_LABELS["network_service"], "network")
        self.assertEqual(generate_diagram.CHIP_LABELS["ai_gateway"], "ai gateway")
        self.assertNotIn("ai-gateway-migrated", generate_diagram.CHIP_KEYS)

        workspace = self.workspace()
        gateway_path = workspace / "catalog" / "shared-services" / "network-services" / "ai-gateway-enterprise.yaml"
        write_yaml(gateway_path, gateway(serviceRole="instance"))
        component = {
            "schemaVersion": "1.0",
            "uid": "01JEXAMP10-CMP1",
            "type": "product_component",
            "name": "Chat App",
            "repoUrl": "https://github.com/example/chat",
            "owner": {"team": "apps"},
            "classification": "api-service",
            "catalogStatus": "incomplete",
            "lifecycleStatus": "candidate",
        }
        write_yaml(workspace / "catalog" / "engineering" / "product-components" / "chat.yaml", component)
        sdp = {
            "schemaVersion": "1.0",
            "uid": "01JEXAMP10-SDP1",
            "type": "software_deployment_pattern",
            "name": "Chat Pattern",
            "catalogStatus": "incomplete",
            "lifecycleStatus": "candidate",
            "serviceGroups": [{"name": "App", "deployableObjects": [{"ref": "01JEXAMP10-CMP1", "diagramTier": "application"}]}],
        }
        write_yaml(workspace / "catalog" / "engineering" / "software-deployment-patterns" / "chat.yaml", sdp)
        rel = {
            "schemaVersion": "1.0",
            "uid": "01JEXAMP10-RE01",
            "type": "relationship",
            "name": "Chat calls gateway",
            "catalogStatus": "complete",
            "source": "01JEXAMP10-CMP1",
            "target": "01JEXAMP10-A1G1",
            "label": "calls",
            "technology": "HTTPS",
            "direction": "synchronous",
        }
        write_yaml(workspace / "catalog" / "relationships" / "rel.yaml", rel)

        def render() -> str:
            catalog = load_catalog(workspace)
            model = generate_diagram.build_diagram_model(catalog, catalog["01JEXAMP10-SDP1"], False)
            return generate_diagram.render_deployment_svg(model)

        before = render()
        self.assertIn("Enterprise AI Gateway", before)
        self.assertIn("ai gateway", before)
        self.run_draft(workspace, "--write")
        after = render()
        self.assertIn("Enterprise AI Gateway", after)
        self.assertIn(">network<", after)
        self.assertNotIn("ai gateway", after)

    def test_adopter_catalog_without_migration_still_validates(self) -> None:
        workspace = self.workspace()
        write_yaml(
            workspace / "catalog" / "shared-services" / "network-services" / "ai-gateway-enterprise.yaml",
            gateway(),
        )
        result = self.run_validate(workspace)
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        self.assertIn("deprecated type ai_gateway", combined)
        self.assertNotIn("FAIL catalog/shared-services/network-services/ai-gateway-enterprise.yaml", combined)

    def test_workspace_under_docs_or_tools_directory_still_lists_gateways(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for parent_name in ("docs", "tools", "schemas", "adrs", ".github"):
            workspace = Path(tmp.name) / parent_name / "adopter-ws"
            path = workspace / "catalog" / "shared-services" / "network-services" / "ai-gateway-enterprise.yaml"
            write_yaml(path, gateway())
            result = self.run_draft(workspace, "--dry-run")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("01JEXAMP10-A1G1  catalog/shared-services/network-services/ai-gateway-enterprise.yaml", result.stdout)
            self.assertIn("1 object would change", result.stdout)
            self.assertEqual(load_yaml(path)["type"], "ai_gateway")


if __name__ == "__main__":
    unittest.main()
