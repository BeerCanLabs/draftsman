"""Demo 2: deprecate domain and diagram_layout; domainLabel and diagramOrder replace them."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import yaml

from tests.test_browser_pages_ia import HarnessMixin, browser_payload, obj
from tests.test_generate_diagram import FIXTURE, FIXTURE_SDP, load_catalog, logical_svg, node_rects
from tests import sdp_sync_identity as identity
from tests.test_sdp_sync import COMMIT, REPOSITORY, SLUG, Fixture

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS = REPO_ROOT / "framework" / "tools"
VALIDATE = TOOLS / "validate.py"
DRAFT = TOOLS / "draft.py"
DIAGRAM = TOOLS / "generate_diagram.py"

sys.path.insert(0, str(TOOLS))
import generate_diagram  # noqa: E402
import sdp_sync  # noqa: E402


def write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def run(script: Path, argv: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(script), *argv], cwd=str(REPO_ROOT), capture_output=True, text=True)


class Workspace:
    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "catalog" / "governance" / "capabilities").mkdir(parents=True)
        (self.root / "catalog" / "governance" / "domains").mkdir(parents=True)
        (self.root / "catalog" / "engineering").mkdir(parents=True)
        (self.root / ".draft").mkdir()
        (self.root / ".draft" / "workspace.yaml").write_text("workspace:\n  name: example\n", encoding="utf-8")

    def close(self) -> None:
        self._tmp.cleanup()

    def add(self, rel: str, data: dict) -> Path:
        path = self.root / rel
        write_yaml(path, data)
        return path


def sample_workspace() -> Workspace:
    ws = Workspace()
    ws.add("catalog/governance/domains/domain-data.yaml", {
        "schemaVersion": "1.0", "uid": "01JEXAMP10-D0M1", "type": "domain", "name": "Data", "icon": "data",
    })
    ws.add("catalog/governance/domains/domain-unused.yaml", {
        "schemaVersion": "1.0", "uid": "01JEXAMP10-D0M2", "type": "domain", "name": "Unused",
    })
    ws.add("catalog/governance/capabilities/relational-storage.yaml", {
        "schemaVersion": "1.0", "uid": "01JEXAMP10-CAP9", "type": "capability", "name": "Relational storage",
        "description": "Stores rows.", "catalogStatus": "incomplete", "definitionOwner": {"provider": "test"},
        "domain": "01JEXAMP10-D0M1", "implementations": [],
    })
    ws.add("catalog/engineering/orders.yaml", {
        "schemaVersion": "1.0", "uid": "01JEXAMP10-SDP1", "type": "software_deployment_pattern",
        "name": "Orders", "catalogStatus": "incomplete", "lifecycleStatus": "candidate",
    })
    ws.add("catalog/engineering/diagram-layout-orders.yaml", {
        "schemaVersion": "1.0", "uid": "01JEXAMP10-1AY1", "type": "diagram_layout",
        "name": "Orders layout", "pattern": "01JEXAMP10-SDP1", "catalogStatus": "complete",
        "logical": [{"ref": "01JEXAMP10-PC02", "position": 1}, {"ref": "01JEXAMP10-PC01", "position": 2}],
        "deployment": [{"ref": "01JEXAMP10-DC01", "position": 1}],
    })
    return ws


class SchemaAndValidationTests(unittest.TestCase):
    def test_capability_domain_is_optional_and_domain_label_shape(self) -> None:
        schema = yaml.safe_load((REPO_ROOT / "framework/schemas/capability.schema.yaml").read_text(encoding="utf-8"))
        self.assertNotIn("domain", schema["requiredFields"])
        self.assertIn("domain", schema["optionalFields"])
        self.assertIn("domainLabel", schema["optionalFields"])
        self.assertEqual(schema["domainLabel"]["requiredFields"], ["name"])
        self.assertIn("icon", schema["domainLabel"]["optionalFields"])

    def test_diagram_order_on_pattern_schema(self) -> None:
        schema = yaml.safe_load((REPO_ROOT / "framework/schemas/software-deployment-pattern.schema.yaml").read_text(encoding="utf-8"))
        self.assertIn("diagramOrder", schema["optionalFields"])
        self.assertIn("logical", schema["diagramOrder"]["optionalFields"])
        self.assertIn("deployment", schema["diagramOrder"]["optionalFields"])

    def test_legacy_objects_load_with_deprecation_warnings(self) -> None:
        ws = sample_workspace()
        self.addCleanup(ws.close)
        result = run(VALIDATE, ["--workspace", str(ws.root)])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("WARNING deprecated type domain: domain is now a label on capability", result.stdout)
        self.assertIn("WARNING deprecated type diagram_layout: box order now lives on the pattern", result.stdout)
        self.assertIn("WARNING 01JEXAMP10-CAP9 deprecated field domain: use domainLabel", result.stdout)

    def test_capability_with_neither_domain_nor_label_is_valid(self) -> None:
        ws = Workspace()
        self.addCleanup(ws.close)
        ws.add("catalog/governance/capabilities/loose.yaml", {
            "schemaVersion": "1.0", "uid": "01JEXAMP10-CAP0", "type": "capability", "name": "Loose",
            "description": "No domain.", "catalogStatus": "incomplete", "definitionOwner": {"provider": "test"},
            "implementations": [],
        })
        result = run(VALIDATE, ["--workspace", str(ws.root)])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("01JEXAMP10-CAP0 deprecated field domain", result.stdout)

    def test_unknown_domain_label_keys_fail(self) -> None:
        ws = Workspace()
        self.addCleanup(ws.close)
        ws.add("catalog/governance/capabilities/bad.yaml", {
            "schemaVersion": "1.0", "uid": "01JEXAMP10-CAP8", "type": "capability", "name": "Bad",
            "description": "Unknown key.", "catalogStatus": "incomplete", "definitionOwner": {"provider": "test"},
            "domainLabel": {"name": "Data", "colour": "blue"}, "implementations": [],
        })
        result = run(VALIDATE, ["--workspace", str(ws.root)])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unknown keys inside domainLabel", result.stdout)

    def test_empty_domain_label_name_fails(self) -> None:
        ws = Workspace()
        self.addCleanup(ws.close)
        ws.add("catalog/governance/capabilities/bad.yaml", {
            "schemaVersion": "1.0", "uid": "01JEXAMP10-CAP8", "type": "capability", "name": "Bad",
            "description": "Empty name.", "catalogStatus": "incomplete", "definitionOwner": {"provider": "test"},
            "domainLabel": {"name": "  "}, "implementations": [],
        })
        result = run(VALIDATE, ["--workspace", str(ws.root)])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("domainLabel.name", result.stdout)

    def test_inline_wins_and_warns_on_disagreement(self) -> None:
        ws = sample_workspace()
        self.addCleanup(ws.close)
        cap = ws.root / "catalog/governance/capabilities/relational-storage.yaml"
        data = yaml.safe_load(cap.read_text(encoding="utf-8"))
        data["domainLabel"] = {"name": "Analytics", "icon": "analytics"}
        write_yaml(cap, data)
        pattern = ws.root / "catalog/engineering/orders.yaml"
        sdp = yaml.safe_load(pattern.read_text(encoding="utf-8"))
        sdp["diagramOrder"] = {"logical": [{"ref": "01JEXAMP10-PC01", "position": 1}]}
        write_yaml(pattern, sdp)
        result = run(VALIDATE, ["--workspace", str(ws.root)])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("WARNING 01JEXAMP10-CAP9 domainLabel differs from domain 01JEXAMP10-D0M1: using domainLabel", result.stdout)
        self.assertIn("WARNING 01JEXAMP10-SDP1 diagramOrder differs from diagram_layout 01JEXAMP10-1AY1: using diagramOrder", result.stdout)

    def test_absent_icons_agree(self) -> None:
        ws = sample_workspace()
        self.addCleanup(ws.close)
        domain = ws.root / "catalog/governance/domains/domain-data.yaml"
        data = yaml.safe_load(domain.read_text(encoding="utf-8"))
        data.pop("icon", None)
        write_yaml(domain, data)
        cap = ws.root / "catalog/governance/capabilities/relational-storage.yaml"
        cap_data = yaml.safe_load(cap.read_text(encoding="utf-8"))
        cap_data["domainLabel"] = {"name": "Data"}
        write_yaml(cap, cap_data)
        result = run(VALIDATE, ["--workspace", str(ws.root)])
        self.assertNotIn("domainLabel differs", result.stdout)

    def test_whitespace_only_name_difference_warns(self) -> None:
        ws = sample_workspace()
        self.addCleanup(ws.close)
        cap = ws.root / "catalog/governance/capabilities/relational-storage.yaml"
        cap_data = yaml.safe_load(cap.read_text(encoding="utf-8"))
        cap_data["domainLabel"] = {"name": "Data ", "icon": "data"}
        write_yaml(cap, cap_data)
        result = run(VALIDATE, ["--workspace", str(ws.root)])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "WARNING 01JEXAMP10-CAP9 domainLabel differs from domain 01JEXAMP10-D0M1: using domainLabel",
            result.stdout,
        )


class MigrationTests(unittest.TestCase):
    def test_dry_run_writes_nothing_and_lists_changes(self) -> None:
        ws = sample_workspace()
        self.addCleanup(ws.close)
        before = {p: p.read_bytes() for p in ws.root.rglob("*") if p.is_file()}
        result = run(DRAFT, ["migrate", "--retire-domain-layout", "--dry-run", "--workspace", str(ws.root)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("01JEXAMP10-CAP9  catalog/governance/capabilities/relational-storage.yaml  + domainLabel {name: Data, icon: data}, - domain", result.stdout)
        self.assertIn("01JEXAMP10-SDP1  catalog/engineering/orders.yaml  + diagramOrder", result.stdout)
        self.assertIn("DELETE catalog/governance/domains/domain-data.yaml", result.stdout)
        self.assertIn("DELETE catalog/engineering/diagram-layout-orders.yaml", result.stdout)
        self.assertIn("KEEP   catalog/governance/domains/domain-unused.yaml  no capability references it", result.stdout)
        self.assertIn("4 objects would change, 2 files would be deleted", result.stdout)
        after = {p: p.read_bytes() for p in ws.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_write_migrates_and_keeps_uids_and_is_idempotent(self) -> None:
        ws = sample_workspace()
        self.addCleanup(ws.close)
        result = run(DRAFT, ["migrate", "--retire-domain-layout", "--write", "--workspace", str(ws.root)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("4 objects changed, 2 files deleted", result.stdout)
        cap = yaml.safe_load((ws.root / "catalog/governance/capabilities/relational-storage.yaml").read_text(encoding="utf-8"))
        self.assertEqual(cap["uid"], "01JEXAMP10-CAP9")
        self.assertEqual(cap["domainLabel"], {"name": "Data", "icon": "data"})
        self.assertNotIn("domain", cap)
        sdp = yaml.safe_load((ws.root / "catalog/engineering/orders.yaml").read_text(encoding="utf-8"))
        self.assertEqual(sdp["uid"], "01JEXAMP10-SDP1")
        self.assertEqual(sdp["diagramOrder"]["logical"][0]["ref"], "01JEXAMP10-PC02")
        self.assertFalse((ws.root / "catalog/governance/domains/domain-data.yaml").exists())
        self.assertFalse((ws.root / "catalog/engineering/diagram-layout-orders.yaml").exists())
        self.assertTrue((ws.root / "catalog/governance/domains/domain-unused.yaml").exists())
        again = run(DRAFT, ["migrate", "--retire-domain-layout", "--write", "--workspace", str(ws.root)])
        self.assertIn("0 objects changed, 0 files deleted", again.stdout)

    def test_existing_inline_values_are_kept(self) -> None:
        ws = sample_workspace()
        self.addCleanup(ws.close)
        cap_path = ws.root / "catalog/governance/capabilities/relational-storage.yaml"
        cap = yaml.safe_load(cap_path.read_text(encoding="utf-8"))
        cap["domainLabel"] = {"name": "Analytics", "icon": "analytics"}
        write_yaml(cap_path, cap)
        result = run(DRAFT, ["migrate", "--retire-domain-layout", "--dry-run", "--workspace", str(ws.root)])
        self.assertIn("WARNING 01JEXAMP10-CAP9 kept existing domainLabel {name: Analytics, icon: analytics}; old value was {name: Data, icon: data}", result.stdout)
        run(DRAFT, ["migrate", "--retire-domain-layout", "--write", "--workspace", str(ws.root)])
        migrated = yaml.safe_load(cap_path.read_text(encoding="utf-8"))
        self.assertEqual(migrated["domainLabel"], {"name": "Analytics", "icon": "analytics"})
        self.assertNotIn("domain", migrated)

    def test_referenced_domain_is_kept(self) -> None:
        ws = sample_workspace()
        self.addCleanup(ws.close)
        ws.add("catalog/governance/relationships/rel.yaml", {
            "schemaVersion": "1.0", "uid": "01JEXAMP10-RE11", "type": "relationship",
            "name": "Mentions domain", "source": "01JEXAMP10-D0M1", "label": "notes", "catalogStatus": "incomplete",
        })
        result = run(DRAFT, ["migrate", "--retire-domain-layout", "--dry-run", "--workspace", str(ws.root)])
        self.assertIn("KEEP   catalog/governance/domains/domain-data.yaml  still referenced by 01JEXAMP10-RE11", result.stdout)
        run(DRAFT, ["migrate", "--retire-domain-layout", "--write", "--workspace", str(ws.root)])
        self.assertTrue((ws.root / "catalog/governance/domains/domain-data.yaml").exists())
        cap = yaml.safe_load((ws.root / "catalog/governance/capabilities/relational-storage.yaml").read_text(encoding="utf-8"))
        self.assertEqual(cap["domainLabel"]["name"], "Data")
        self.assertNotIn("domain", cap)

    def test_folder_relative_icon_is_rewritten_to_workspace_root(self) -> None:
        ws = Workspace()
        self.addCleanup(ws.close)
        icon = ws.root / "catalog/governance/domains/local.svg"
        icon.write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8")
        ws.add("catalog/governance/domains/domain-data.yaml", {
            "schemaVersion": "1.0", "uid": "01JEXAMP10-D0M1", "type": "domain", "name": "Data", "icon": "local.svg",
        })
        ws.add("catalog/governance/capabilities/relational-storage.yaml", {
            "schemaVersion": "1.0", "uid": "01JEXAMP10-CAP9", "type": "capability", "name": "Relational storage",
            "description": "Stores rows.", "catalogStatus": "incomplete", "definitionOwner": {"provider": "test"},
            "domain": "01JEXAMP10-D0M1", "implementations": [],
        })
        run(DRAFT, ["migrate", "--retire-domain-layout", "--write", "--workspace", str(ws.root)])
        cap = yaml.safe_load((ws.root / "catalog/governance/capabilities/relational-storage.yaml").read_text(encoding="utf-8"))
        self.assertEqual(cap["domainLabel"]["icon"], "catalog/governance/domains/local.svg")

    def test_missing_pattern_layout_is_kept(self) -> None:
        ws = Workspace()
        self.addCleanup(ws.close)
        ws.add("catalog/engineering/diagram-layout-orphan.yaml", {
            "schemaVersion": "1.0", "uid": "01JEXAMP10-1AY9", "type": "diagram_layout",
            "name": "Orphan", "pattern": "01JEXAMP10-SDP9", "catalogStatus": "complete",
        })
        result = run(DRAFT, ["migrate", "--retire-domain-layout", "--dry-run", "--workspace", str(ws.root)])
        self.assertIn("KEEP   catalog/engineering/diagram-layout-orphan.yaml  pattern is missing", result.stdout)


class DiagramOrderTests(unittest.TestCase):
    def test_legacy_layout_still_orders_boxes(self) -> None:
        catalog = load_catalog(FIXTURE)
        rects = node_rects(logical_svg(catalog, FIXTURE_SDP))
        self.assertLess(rects["FXPRD00004-0001"][0], rects["FXPRD00002-0001"][0])

    def test_inline_diagram_order_wins_and_partial_order_does_not_use_legacy_deployment(self) -> None:
        catalog = load_catalog(FIXTURE)
        catalog[FIXTURE_SDP] = dict(catalog[FIXTURE_SDP])
        catalog[FIXTURE_SDP]["diagramOrder"] = {
            "logical": [{"ref": "FXPRD00002-0001", "position": 1}, {"ref": "FXPRD00004-0001", "position": 2}],
        }
        rects = node_rects(logical_svg(catalog, FIXTURE_SDP))
        self.assertLess(rects["FXPRD00002-0001"][0], rects["FXPRD00004-0001"][0])
        model = generate_diagram.Model(catalog, catalog[FIXTURE_SDP], False)
        self.assertEqual(model.layout_positions["deployment"], {})

    def test_write_layout_writes_diagram_order_and_leaves_legacy_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            shutil.copytree(FIXTURE, workspace)
            layout = workspace / "catalog" / "diagram-layout-fx-storefront-pattern.yaml"
            before = layout.read_bytes()
            page = Path(tmp) / "p.html"
            result = run(DIAGRAM, ["--workspace", str(workspace), "--sdp", FIXTURE_SDP, "--output", str(page), "--write-layout"])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(layout.read_bytes(), before)
            docs = [d for d in yaml.safe_load_all((workspace / "catalog" / "storefront.yaml").read_text(encoding="utf-8")) if isinstance(d, dict)]
            sdp = next(d for d in docs if d.get("uid") == FIXTURE_SDP)
            self.assertIn("diagramOrder", sdp)


class BrowserLabelTests(HarnessMixin, unittest.TestCase):
    def test_tiles_group_by_exact_trimmed_name_and_sort_unassigned_last(self) -> None:
        objects = [
            obj("cap-1", "capability", "One", domainLabel={"name": " Data ", "icon": "data"}),
            obj("cap-2", "capability", "Two", domainLabel={"name": "data"}),
            obj("cap-3", "capability", "Three", domainLabel={"name": "Analytics"}),
            obj("cap-4", "capability", "Four"),
        ]
        page = self.render(browser_payload(objects), "#view=technology-standards")["page"]
        titles = __import__("re").findall(r'<span class="home-tile-title">([^<]+)</span>', page)
        self.assertEqual(titles, ["Analytics", "Data", "data", "Unassigned"])

    def test_legacy_capability_uses_domain_name(self) -> None:
        objects = [
            obj("dom-1", "domain", "Security", icon="security"),
            obj("cap-1", "capability", "Identity", domain="dom-1"),
        ]
        page = self.render(browser_payload(objects), "#view=technology-standards")["page"]
        self.assertIn("Security", page)

    def test_strategy_domains_filter_hidden_without_legacy_domains(self) -> None:
        objects = [obj("cap-1", "capability", "Identity", domainLabel={"name": "Security"})]
        page = self.render(browser_payload(objects), "#view=list&category=framework")["page"]
        self.assertNotIn("Strategy Domains (deprecated)", page)
        objects.append(obj("dom-1", "domain", "Security"))
        page = self.render(browser_payload(objects), "#view=list&category=framework")["page"]
        self.assertIn("Strategy Domains (deprecated)", page)
        self.assertNotIn(">Domains<", page)


class SyncDiagramOrderTests(unittest.TestCase):
    def test_pack_receive_keeps_diagram_order_and_legacy_layout(self) -> None:
        fx = Fixture(self)
        sdp_path = fx.product / ".draft" / "sdp.yaml"
        sdp = yaml.safe_load(sdp_path.read_text(encoding="utf-8"))
        sdp["diagramOrder"] = {"logical": [{"ref": "01M7SYNC02-PC01", "position": 1}], "deployment": []}
        sdp_path.write_text(yaml.safe_dump(sdp, sort_keys=False), encoding="utf-8")
        layout = fx.central / "catalog" / "diagram-layout-keep.yaml"
        layout.parent.mkdir(parents=True, exist_ok=True)
        layout.write_text(textwrap.dedent("""\
            schemaVersion: "1.0"
            uid: 01JEXAMP10-1AY8
            type: diagram_layout
            name: Keep me
            pattern: 01M7SYNC01-SDP1
            catalogStatus: complete
            """), encoding="utf-8")
        payload = fx.pack()
        self.assertEqual(payload["format"], "draft-sdp-sync/1")
        packed = yaml.safe_load(payload["files"][".draft/sdp.yaml"])
        self.assertEqual(packed["diagramOrder"]["logical"][0]["ref"], "01M7SYNC02-PC01")
        result = identity.receive(fx.central, payload)
        self.assertEqual(result.status, "accepted", result.message)
        stored = yaml.safe_load((fx.cache() / "sdp.yaml").read_text(encoding="utf-8"))
        self.assertEqual(stored["diagramOrder"], packed["diagramOrder"])
        self.assertTrue(layout.exists())
        catalog = generate_diagram.load_catalog(fx.central) if hasattr(generate_diagram, "load_catalog") else None
        from generate_c4 import load_catalog as load_ws
        loaded = load_ws(fx.central)
        received = next(obj for obj in loaded.values() if obj.get("type") == "software_deployment_pattern" and obj.get("diagramOrder"))
        self.assertEqual(received["diagramOrder"]["logical"][0]["position"], 1)


if __name__ == "__main__":
    unittest.main()
