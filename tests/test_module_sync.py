"""Demo 1: each module registers separately and syncs its own service definition."""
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

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "framework" / "tools"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(ROOT))

import module_sync  # noqa: E402
import sdp_sync  # noqa: E402
import team_ci  # noqa: E402
from tests import sdp_sync_identity as identity  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "version_change_impact"
VALIDATE = TOOLS / "validate.py"
BROWSER = TOOLS / "generate_browser.py"
DRAFT = TOOLS / "draft.py"
TEAM_CI = TOOLS / "team_ci.py"
SYNC = TOOLS / "sdp_sync.py"
REPOSITORY = "example/infra-modules"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
REPO_ID = "123456789"
OWNER_ID = "987654"
POSTGRES_UID = "01JEXAMP00-PG01"
LB_UID = "01JEXAMP00-NS02"
RA_UID = "01JEXAMP00-RA02"


def run_validate(workspace: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(VALIDATE), "--workspace", str(workspace)],
        capture_output=True, text=True, cwd=str(ROOT),
    )


def run_impact(workspace: Path, uid: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(DRAFT), "impact", uid, "--workspace", str(workspace)],
        capture_output=True, text=True, cwd=str(ROOT),
    )


def browser_payload(workspace: Path, output: Path) -> dict:
    result = subprocess.run(
        [sys.executable, str(BROWSER), "--workspace", str(workspace), "--output", str(output),
         "--skip-validation", "--skip-user-manual", "--refresh-shell"],
        capture_output=True, text=True, cwd=str(ROOT),
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    payload = (output.parent / "assets" / "browser-data.js").read_text(encoding="utf-8")
    return json.loads(payload[payload.index("{") : payload.rindex("}") + 1])


def registration(**fields) -> dict:
    data = {
        "schemaVersion": "1.0",
        "uid": fields.pop("uid"),
        "type": "product_registration",
        "name": fields.pop("name"),
        "status": fields.pop("status", "active"),
        "catalogStatus": "complete",
        "owner": {"team": fields.pop("team", "platform-team")},
        "repository": {
            "provider": "github",
            "url": f"https://github.com/{REPOSITORY}",
            "defaultBranch": "main",
            "id": REPO_ID,
            "ownerId": OWNER_ID,
        },
    }
    data.update(fields)
    return data


class ModuleSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.table = self.root / "table"
        self.repo = self.root / "modules"
        shutil.copytree(FIXTURE, self.table)
        self.definition = yaml.safe_load(
            (self.table / "catalog/shared-services/data-store-services/data-store-service-postgresql-database.yaml")
            .read_text(encoding="utf-8")
        )
        self.definition["name"] = "Example Database"
        (self.table / "catalog/shared-services/data-store-services/data-store-service-postgresql-database.yaml").unlink()
        self.write_module("modules/postgres/.draft/definition.yaml", self.definition)
        load_balancer = yaml.safe_load(
            (FIXTURE / "catalog/shared-services/network-services/network-service-example-load-balancer.yaml")
            .read_text(encoding="utf-8")
        )
        load_balancer["uid"] = LB_UID
        load_balancer["name"] = "Example module load balancer"
        self.write_module("modules/load-balancer/.draft/definition.yaml", load_balancer)
        self.write_module("modules/cache/.draft/definition.yaml", {
            "schemaVersion": "1.0",
            "uid": "01JEXAMP00-PG99",
            "type": "data_store_service",
            "name": "Example Cache",
            "deliveryModel": "self-managed",
            "serviceRole": "definition",
            "catalogStatus": "incomplete",
        })
        self.write_registration("product-reg-infra-modules-postgres.yaml", registration(
            uid="01JEXAMP00-MR01", name="Example database module", kind="service_definition",
            sdpManifest={"mode": "git", "path": "modules/postgres/.draft"},
        ))
        self.write_registration("product-reg-infra-modules-load-balancer.yaml", registration(
            uid="01JEXAMP00-MR02", name="Example load balancer module", kind="service_definition",
            sdpManifest={"mode": "git", "path": "modules/load-balancer/.draft"},
        ))

    def write_module(self, relative: str, data: dict) -> None:
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    def write_registration(self, name: str, data: dict) -> None:
        path = self.table / "catalog/engineering/product-registrations" / name
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    def receive(self, payload: dict) -> sdp_sync.Result:
        return identity.receive(
            self.table, payload, repository_id=REPO_ID, repository_owner_id=OWNER_ID,
        )

    def pack_module(self, module_path: str, kind: str = "service_definition", action: str | None = None) -> dict:
        return sdp_sync.pack(
            self.repo, REPOSITORY, COMMIT, "refs/heads/main",
            correlation_id="run-1-" + module_sync.cache_folder_name(module_path),
            module_path=module_path, kind=kind, action=action,
        )

    def cache(self, folder: str) -> Path:
        return self.table / ".draft/external_sdps/example__infra-modules" / folder

    def test_two_modules_sync_separately_and_keep_v130_fields(self) -> None:
        first = self.receive(self.pack_module("modules/postgres/.draft"))
        second = self.receive(self.pack_module("modules/load-balancer/.draft"))
        self.assertEqual(first.status, "accepted", first.message)
        self.assertEqual(second.status, "accepted", second.message)
        stored = self.cache("modules__postgres") / "definition.yaml"
        original = (self.repo / "modules/postgres/.draft/definition.yaml").read_text(encoding="utf-8")
        self.assertEqual(stored.read_text(encoding="utf-8"), original)
        self.assertTrue((self.cache("modules__load-balancer") / "definition.yaml").is_file())
        self.assertFalse((self.cache("modules__cache")).exists())
        loaded = yaml.safe_load(stored.read_text(encoding="utf-8"))
        self.assertEqual(loaded["definitionVersion"], self.definition["definitionVersion"])
        self.assertEqual(loaded["lifecycleStatus"], self.definition["lifecycleStatus"])
        self.assertEqual([item["id"] for item in loaded["setups"]], ["single-zone", "multi-az"])
        self.assertEqual(loaded["changelog"][1]["summary"], "Added the multi-az setup")
        self.assertIn("deploymentPattern", loaded)
        preferred = dict(self.definition)
        preferred["lifecycleStatus"] = "preferred"
        self.write_module("modules/postgres/.draft/definition.yaml", preferred)
        stored_preferred = self.receive(self.pack_module("modules/postgres/.draft"))
        self.assertEqual(stored_preferred.status, "accepted", stored_preferred.message)
        self.assertEqual(
            yaml.safe_load((self.cache("modules__postgres") / "definition.yaml").read_text(encoding="utf-8"))["lifecycleStatus"],
            "preferred",
        )
        self.write_module("modules/postgres/.draft/definition.yaml", self.definition)
        self.assertEqual(self.receive(self.pack_module("modules/postgres/.draft")).status, "accepted")
        result = run_validate(self.table)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        page = next(item for item in browser_payload(self.table, self.root / "site")["objects"] if item["uid"] == POSTGRES_UID)
        self.assertEqual(page["definitionVersion"], self.definition["definitionVersion"])
        self.assertEqual([item["name"] for item in page["definitionPage"]["setups"]], ["Single-zone", "Multi-AZ"])
        self.assertEqual(page["definitionPage"]["changelog"][0]["version"], self.definition["definitionVersion"])

        impact = run_impact(self.table, POSTGRES_UID)
        self.assertEqual(impact.returncode, 0, impact.stdout + impact.stderr)
        self.assertIn("example/orders", impact.stdout)
        self.assertIn("2.3.0", impact.stdout)
        self.assertIn("multi-az", impact.stdout)

    def test_refusals_leave_the_previous_copy(self) -> None:
        self.assertEqual(self.receive(self.pack_module("modules/postgres/.draft")).status, "accepted")
        previous = (self.cache("modules__postgres") / "definition.yaml").read_text(encoding="utf-8")

        unregistered = self.pack_module("modules/cache/.draft")
        refused = self.receive(unregistered)
        self.assertEqual(refused.status, "rejected")
        self.assertIn("no registration for example/infra-modules modulePath modules/cache/.draft", refused.message)

        bad = dict(self.definition)
        bad.pop("serviceRole")
        self.write_module("modules/postgres/.draft/definition.yaml", bad)
        refused = self.receive(self.pack_module("modules/postgres/.draft"))
        self.assertIn("must declare serviceRole: definition", refused.message)
        self.assertEqual((self.cache("modules__postgres") / "definition.yaml").read_text(encoding="utf-8"), previous)

        (self.repo / "modules/postgres/.draft/definition.yaml").write_text("- type: data_store_service\n", encoding="utf-8")
        refused = self.receive(self.pack_module("modules/postgres/.draft"))
        self.assertIn("must hold exactly one service definition", refused.message)

        missing_uid = dict(self.definition)
        missing_uid.pop("uid")
        self.write_module("modules/postgres/.draft/definition.yaml", missing_uid)
        refused = self.receive(self.pack_module("modules/postgres/.draft"))
        self.assertIn("uid is required", refused.message)

        payload = self.pack_module("modules/postgres/.draft")
        payload["files"] = {"definition.yaml": previous}
        refused = self.receive(payload)
        self.assertIn("expected modules/postgres/.draft/definition.yaml", refused.message)

        payload = self.pack_module("modules/postgres/.draft")
        payload["modulePath"] = None
        refused = self.receive(payload)
        self.assertIn("modulePath must be a non-empty string", refused.message)
        payload["modulePath"] = ""
        refused = self.receive(payload)
        self.assertIn("modulePath must be a non-empty string", refused.message)

        self.write_module("modules/postgres/.draft/definition.yaml", self.definition)
        (self.table / "catalog/shared-services/data-store-services").mkdir(parents=True, exist_ok=True)
        (self.table / "catalog/shared-services/data-store-services/central.yaml").write_text(
            yaml.safe_dump(self.definition, sort_keys=False), encoding="utf-8"
        )
        refused = self.receive(self.pack_module("modules/postgres/.draft"))
        self.assertIn("already owned by the central catalog", refused.message)
        self.assertEqual((self.cache("modules__postgres") / "definition.yaml").read_text(encoding="utf-8"), previous)

    def test_delete_removes_only_that_module_and_releases_the_uid(self) -> None:
        self.assertEqual(self.receive(self.pack_module("modules/postgres/.draft")).status, "accepted")
        self.assertEqual(self.receive(self.pack_module("modules/load-balancer/.draft")).status, "accepted")
        (self.repo / "modules/load-balancer/.draft/definition.yaml").unlink()
        deleted = self.receive(self.pack_module("modules/load-balancer/.draft", action="delete"))
        self.assertEqual(deleted.status, "accepted", deleted.message)
        self.assertFalse(self.cache("modules__load-balancer").exists())
        self.assertTrue((self.cache("modules__postgres") / "definition.yaml").is_file())
        taken = yaml.safe_load((self.repo / "modules/postgres/.draft/definition.yaml").read_text(encoding="utf-8"))
        taken["uid"] = LB_UID
        taken["name"] = "Example Database replacement"
        self.write_module("modules/cache/.draft/definition.yaml", taken)
        self.write_registration("product-reg-infra-modules-cache.yaml", registration(
            uid="01JEXAMP00-MR10", name="Example cache module", kind="service_definition",
            sdpManifest={"mode": "git", "path": "modules/cache/.draft"},
        ))
        accepted = self.receive(self.pack_module("modules/cache/.draft"))
        self.assertEqual(accepted.status, "accepted", accepted.message)
        self.assertEqual(
            yaml.safe_load((self.cache("modules__cache") / "definition.yaml").read_text(encoding="utf-8"))["uid"],
            LB_UID,
        )

    def test_root_payload_without_product_registration_is_refused(self) -> None:
        payload = {
            "format": sdp_sync.PAYLOAD_FORMAT,
            "repository": REPOSITORY,
            "commit": COMMIT,
            "ref": "refs/heads/main",
            "action": "upsert",
            "correlationId": "run-1",
            "files": {".draft/sdp.yaml": "type: software_deployment_pattern\nuid: 01JEXAMP00-SD99\nname: x\n"},
        }
        refused = self.receive(payload)
        self.assertEqual(refused.status, "rejected")
        self.assertIn("no product registration for example/infra-modules", refused.message)

    def test_product_sync_does_not_touch_module_folders(self) -> None:
        self.assertEqual(self.receive(self.pack_module("modules/postgres/.draft")).status, "accepted")
        product = self.root / "product"
        shutil.copytree(ROOT / "tests/fixtures/sdp_sync/product_repo", product)
        # reuse the existing product fixture against its own table registration, after modules exist
        central = self.root / "central"
        shutil.copytree(ROOT / "tests/fixtures/sdp_sync/central_workspace", central)
        module_dir = central / ".draft/external_sdps/example-org__absence-service/modules__postgres"
        module_dir.mkdir(parents=True)
        (module_dir / "definition.yaml").write_text("kept: true\n", encoding="utf-8")
        packed = sdp_sync.pack(product, "example-org/absence-service", COMMIT, "refs/heads/main", correlation_id="run-1")
        result = identity.receive(central, packed)
        self.assertEqual(result.status, "accepted", result.message)
        self.assertTrue((module_dir / "definition.yaml").is_file())
        self.assertTrue((central / ".draft/external_sdps/example-org__absence-service/sdp.yaml").is_file())
        (product / ".draft" / "sdp.yaml").unlink()
        deleted = identity.receive(central, sdp_sync.pack(product, "example-org/absence-service", COMMIT, "refs/heads/main", correlation_id="run-2"))
        self.assertEqual(deleted.status, "accepted", deleted.message)
        self.assertFalse((central / ".draft/external_sdps/example-org__absence-service/sdp.yaml").exists())
        self.assertTrue((module_dir / "definition.yaml").is_file())

    def test_reference_architecture_syncs_from_its_own_file(self) -> None:
        self.write_module("architectures/edge/.draft/reference-architecture.yaml", {
            "schemaVersion": "1.0",
            "uid": RA_UID,
            "type": "reference_architecture",
            "name": "Example Edge",
            "catalogStatus": "incomplete",
            "lifecycleStatus": "candidate",
        })
        self.write_registration("product-reg-infra-modules-edge.yaml", registration(
            uid="01JEXAMP00-MR03", name="Example edge architecture", kind="reference_architecture",
            sdpManifest={"mode": "git", "path": "architectures/edge/.draft"},
        ))
        result = self.receive(self.pack_module("architectures/edge/.draft", kind="reference_architecture"))
        self.assertEqual(result.status, "accepted", result.message)
        stored = self.cache("architectures__edge") / "reference-architecture.yaml"
        self.assertTrue(stored.is_file())
        objects = browser_payload(self.table, self.root / "ra-site")["objects"]
        found = next(item for item in objects if item["uid"] == RA_UID)
        self.assertEqual(found["type"], "reference_architecture")

    def test_registration_validation_errors(self) -> None:
        self.write_registration("dup.yaml", registration(
            uid="01JEXAMP00-MR04", name="Duplicate path", kind="service_definition",
            sdpManifest={"mode": "git", "path": "modules/postgres/.draft"},
        ))
        result = run_validate(self.table)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("share repository example/infra-modules and sdpManifest.path modules/postgres/.draft", result.stdout)

        (self.table / "catalog/engineering/product-registrations/dup.yaml").unlink()
        self.write_registration("missing.yaml", registration(
            uid="01JEXAMP00-MR05", name="Missing path", kind="service_definition",
        ))
        result = run_validate(self.table)
        self.assertIn("kind service_definition requires sdpManifest.path, the module .draft folder", result.stdout)

        (self.table / "catalog/engineering/product-registrations/missing.yaml").unlink()
        self.write_registration("catalog-path.yaml", registration(
            uid="01JEXAMP00-MR06", name="Catalog path", kind="service_definition",
            sdpManifest={"mode": "git", "path": "catalog/.draft"},
        ))
        result = run_validate(self.table)
        self.assertIn("must not start with catalog", result.stdout)

        (self.table / "catalog/engineering/product-registrations/catalog-path.yaml").unlink()
        self.write_registration("sdp-path.yaml", registration(
            uid="01JEXAMP00-MR11", name="SDP path", kind="service_definition",
            sdpManifest={"mode": "git", "path": "sdp.yaml/.draft"},
        ))
        result = run_validate(self.table)
        self.assertIn("must not start with sdp.yaml", result.stdout)

        (self.table / "catalog/engineering/product-registrations/sdp-path.yaml").unlink()
        self.write_registration("handover.yaml", registration(
            uid="01JEXAMP00-MR07", name="Empty handover", kind="service_definition",
            sdpManifest={"mode": "git", "path": "modules/other/.draft"},
            handover={"uids": []},
        ))
        result = run_validate(self.table)
        self.assertIn("handover.uids must list exactly one uid", result.stdout)

    def test_cache_folder_names_and_collisions(self) -> None:
        self.assertEqual(module_sync.cache_folder_name("modules/data-postgres/.draft"), "modules__data-postgres")
        self.assertEqual(module_sync.cache_folder_name("modules/data/postgres/.draft"), "modules__data__postgres")
        self.write_registration("a.yaml", registration(
            uid="01JEXAMP00-MR08", name="Hyphen path", kind="service_definition",
            sdpManifest={"mode": "git", "path": "modules/data__postgres/.draft"},
        ))
        self.write_registration("b.yaml", registration(
            uid="01JEXAMP00-MR09", name="Slash path", kind="service_definition",
            sdpManifest={"mode": "git", "path": "modules/data/postgres/.draft"},
        ))
        result = run_validate(self.table)
        self.assertIn("same cache folder name modules__data__postgres", result.stdout)

    def test_plan_push_schedule_dispatch_and_unreadable_table(self) -> None:
        self.assertEqual(self.receive(self.pack_module("modules/postgres/.draft")).status, "accepted")
        plan = sdp_sync.plan_sync(
            self.repo, REPOSITORY, self.table, "push",
            ["modules/postgres/.draft/definition.yaml"],
        )
        self.assertEqual([item["modulePath"] for item in plan["payloads"]], ["modules/postgres/.draft"])

        plan = sdp_sync.plan_sync(self.repo, REPOSITORY, self.table, "push", ["modules/postgres/main.tf"])
        self.assertEqual(plan["payloads"], [])

        plan = sdp_sync.plan_sync(self.repo, REPOSITORY, self.table, "dispatch", [])
        paths = {item.get("modulePath") for item in plan["payloads"]}
        self.assertEqual(paths, {"modules/postgres/.draft", "modules/load-balancer/.draft"})

        plan = sdp_sync.plan_sync(self.repo, REPOSITORY, self.table, "schedule", [])
        paths = {item.get("modulePath") for item in plan["payloads"]}
        self.assertIn("modules/load-balancer/.draft", paths)
        self.assertNotIn("modules/postgres/.draft", paths)

        changed = dict(self.definition)
        changed["description"] = "Changed after the cached copy was stored."
        self.write_module("modules/postgres/.draft/definition.yaml", changed)
        plan = sdp_sync.plan_sync(self.repo, REPOSITORY, self.table, "schedule", [])
        resent = [item for item in plan["payloads"] if item.get("modulePath") == "modules/postgres/.draft"]
        self.assertEqual(resent, [{"kind": "service_definition", "modulePath": "modules/postgres/.draft", "action": "upsert", "name": "Example database module"}])
        self.write_module("modules/postgres/.draft/definition.yaml", self.definition)

        (self.repo / "modules/load-balancer/.draft/definition.yaml").unlink()
        plan = sdp_sync.plan_sync(self.repo, REPOSITORY, self.table, "schedule", [])
        self.assertEqual(plan["payloads"], [])
        self.assertFalse(any(item.get("action") == "delete" for item in plan["payloads"]))

        plan = sdp_sync.plan_sync(
            self.repo, REPOSITORY, self.table, "push",
            ["modules/load-balancer/.draft/definition.yaml"],
        )
        self.assertEqual(plan["payloads"][0]["action"], "delete")

        plan = sdp_sync.plan_sync(self.repo, REPOSITORY, None, "push", [".draft/sdp.yaml"])
        self.assertFalse(plan["registrationsReadable"])
        self.assertEqual(plan["failAfter"], "cannot read the drafting table registrations for example/infra-modules")
        self.assertTrue(all(item["kind"] == "product" for item in plan["payloads"]))

    def test_pending_registration_is_skipped_and_refused(self) -> None:
        self.write_registration("product-reg-infra-modules-postgres.yaml", registration(
            uid="01JEXAMP00-MR01", name="Example database module", kind="service_definition",
            status="pending",
            sdpManifest={"mode": "git", "path": "modules/postgres/.draft"},
        ))
        plan = sdp_sync.plan_sync(self.repo, REPOSITORY, self.table, "dispatch", [])
        self.assertNotIn("modules/postgres/.draft", {item.get("modulePath") for item in plan["payloads"]})
        refused = self.receive(self.pack_module("modules/postgres/.draft"))
        self.assertIn("pending", refused.message)

    def test_payload_size_allowance_is_per_module(self) -> None:
        payload = identity.sign(self.pack_module("modules/postgres/.draft"), repository_id=REPO_ID, repository_owner_id=OWNER_ID)
        size = len(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        self.assertLessEqual(size, 65_000)
        huge = dict(self.definition)
        huge["description"] = "x" * 70_000
        self.write_module("modules/postgres/.draft/definition.yaml", huge)
        with self.assertRaisesRegex(sdp_sync.SyncError, "at most 65000"):
            self.pack_module("modules/postgres/.draft")
        other = self.pack_module("modules/load-balancer/.draft")
        self.assertEqual(other["modulePath"], "modules/load-balancer/.draft")

    def test_orphaned_cache_is_not_loaded_and_team_ci_warns(self) -> None:
        self.assertEqual(self.receive(self.pack_module("modules/postgres/.draft")).status, "accepted")
        (self.table / "catalog/engineering/product-registrations/product-reg-infra-modules-postgres.yaml").unlink()
        result = run_validate(self.table)
        self.assertIn("WARNING orphaned module cache .draft/external_sdps/example__infra-modules/modules__postgres has no registration", result.stdout)
        impact = run_impact(self.table, POSTGRES_UID)
        self.assertNotEqual(impact.returncode, 0)
        warned = subprocess.run(
            [sys.executable, str(TEAM_CI), "orphans", "--workspace", str(self.table)],
            capture_output=True, text=True, cwd=str(ROOT),
        )
        self.assertEqual(warned.returncode, 0, warned.stderr)
        self.assertIn("WARNING orphaned module cache .draft/external_sdps/example__infra-modules/modules__postgres has no registration", warned.stdout)
        self.assertTrue((self.cache("modules__postgres") / "definition.yaml").is_file())

    def test_pack_plan_keeps_other_modules_when_one_is_oversized(self) -> None:
        huge = dict(self.definition)
        huge["description"] = "x" * 70_000
        self.write_module("modules/postgres/.draft/definition.yaml", huge)
        plan = {
            "payloads": [
                {"kind": "service_definition", "modulePath": "modules/postgres/.draft", "action": "upsert"},
                {"kind": "service_definition", "modulePath": "modules/load-balancer/.draft", "action": "upsert"},
            ]
        }
        plan_file = self.root / "plan.json"
        plan_file.write_text(json.dumps(plan), encoding="utf-8")
        out = self.root / "payloads"
        packed = subprocess.run(
            [sys.executable, str(TOOLS / "sdp_sync.py"), "pack-plan", "--repo-root", str(self.repo),
             "--repository", REPOSITORY, "--commit", COMMIT, "--ref", "refs/heads/main",
             "--correlation-id", "1234567890-1", "--plan", str(plan_file), "--output-dir", str(out)],
            capture_output=True, text=True,
        )
        self.assertEqual(packed.returncode, 1, packed.stderr)
        self.assertIn("modulePath modules/postgres/.draft", packed.stderr)
        self.assertIn("at most 65000", packed.stderr)
        self.assertTrue((out / "00.json").is_file())
        self.assertFalse((out / "01.json").exists())
        payload = json.loads((out / "00.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["modulePath"], "modules/load-balancer/.draft")
        self.assertEqual((out / "00.id").read_text(encoding="utf-8").strip(), "1234567890-1-modules__load-balancer")
        self.assertIn("modules/postgres/.draft", (out / "pack-failures.txt").read_text(encoding="utf-8"))

    def test_two_module_publishes_from_the_default_branch_keep_both_caches(self) -> None:
        origin = self.root / "origin.git"
        subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(origin)], check=True, cwd=self.root)
        subprocess.run(["git", "init", "-q", "-b", "main"], check=True, cwd=self.table)
        for key, value in (("user.name", "t"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            subprocess.run(["git", "config", key, value], check=True, cwd=self.table)
        subprocess.run(["git", "add", "-A"], check=True, cwd=self.table)
        subprocess.run(["git", "commit", "-q", "-m", "init"], check=True, cwd=self.table)
        subprocess.run(["git", "remote", "add", "origin", str(origin)], check=True, cwd=self.table)
        subprocess.run(["git", "push", "-q", "origin", "main"], check=True, cwd=self.table)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(
            "#!/usr/bin/env bash\n"
            'case "$1 $2" in\n'
            '  "pr list")\n'
            '    if git rev-parse --verify --quiet refs/remotes/origin/draft-sync/example__infra-modules >/dev/null; then\n'
            '      echo "[{\\"number\\":5,\\"url\\":\\"https://github.com/example/drafting-table/pull/5\\"}]"\n'
            '    else\n'
            '      echo "[]"\n'
            '    fi ;;\n'
            '  "pr create") echo "https://github.com/example/drafting-table/pull/5" ;;\n'
            '  "pr view") git rev-parse HEAD ;;\n'
            "esac\n",
            encoding="utf-8",
        )
        (bin_dir / "gh").chmod(0o755)
        env_path = f"{bin_dir}:{Path(sys.executable).parent}"
        previous_path = os.environ.get("PATH", "")
        os.environ["PATH"] = f"{env_path}:{previous_path}"
        self.addCleanup(lambda: os.environ.__setitem__("PATH", previous_path))

        def publish_current(result: sdp_sync.Result) -> None:
            outcome = sdp_sync.publish(result.as_json(), "main", sdp_sync.subprocess_runner(self.table), workspace=self.table)
            self.assertEqual(outcome["status"], "published", outcome)

        first = self.receive(self.pack_module("modules/postgres/.draft"))
        self.assertEqual(first.status, "accepted", first.message)
        publish_current(first)
        subprocess.run(["git", "checkout", "-q", "main"], check=True, cwd=self.table)
        subprocess.run(["git", "reset", "--hard", "HEAD"], check=True, cwd=self.table)
        self.assertFalse(self.cache("modules__postgres").exists())
        second = self.receive(self.pack_module("modules/load-balancer/.draft"))
        self.assertEqual(second.status, "accepted", second.message)
        publish_current(second)
        branch = "draft-sync/example__infra-modules"
        shown = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", f"origin/{branch}"],
            check=True, cwd=self.table, capture_output=True, text=True,
        ).stdout
        self.assertIn(".draft/external_sdps/example__infra-modules/modules__postgres/definition.yaml", shown)
        self.assertIn(".draft/external_sdps/example__infra-modules/modules__load-balancer/definition.yaml", shown)

        subprocess.run(["git", "checkout", "-q", "main"], check=True, cwd=self.table)
        subprocess.run(["git", "reset", "--hard", "HEAD"], check=True, cwd=self.table)
        (self.repo / "modules/postgres/.draft/definition.yaml").unlink()
        deleted = self.receive(self.pack_module("modules/postgres/.draft", action="delete"))
        self.assertEqual(deleted.status, "accepted", deleted.message)
        publish_current(deleted)
        shown = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", f"origin/{branch}"],
            check=True, cwd=self.table, capture_output=True, text=True,
        ).stdout
        self.assertNotIn("modules__postgres/definition.yaml", shown)
        self.assertIn("modules__load-balancer/definition.yaml", shown)

    def test_closed_sync_branch_does_not_revive_an_unmerged_module(self) -> None:
        origin = self.root / "origin.git"
        subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(origin)], check=True, cwd=self.root)
        subprocess.run(["git", "init", "-q", "-b", "main"], check=True, cwd=self.table)
        for key, value in (("user.name", "t"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            subprocess.run(["git", "config", key, value], check=True, cwd=self.table)
        subprocess.run(["git", "add", "-A"], check=True, cwd=self.table)
        subprocess.run(["git", "commit", "-q", "-m", "init"], check=True, cwd=self.table)
        subprocess.run(["git", "remote", "add", "origin", str(origin)], check=True, cwd=self.table)
        subprocess.run(["git", "push", "-q", "origin", "main"], check=True, cwd=self.table)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(
            "#!/usr/bin/env bash\n"
            'case "$1 $2" in\n'
            '  "pr list") echo "[]" ;;\n'
            '  "pr create") echo "https://github.com/example/drafting-table/pull/5" ;;\n'
            '  "pr view") git rev-parse HEAD ;;\n'
            "esac\n",
            encoding="utf-8",
        )
        (bin_dir / "gh").chmod(0o755)
        previous_path = os.environ.get("PATH", "")
        os.environ["PATH"] = f"{bin_dir}:{Path(sys.executable).parent}:{previous_path}"
        self.addCleanup(lambda: os.environ.__setitem__("PATH", previous_path))
        first = self.receive(self.pack_module("modules/postgres/.draft"))
        self.assertEqual(first.status, "accepted", first.message)
        self.assertEqual(sdp_sync.publish(first.as_json(), "main", sdp_sync.subprocess_runner(self.table), workspace=self.table)["status"], "published")
        subprocess.run(["git", "checkout", "-q", "main"], check=True, cwd=self.table)
        subprocess.run(["git", "reset", "--hard", "HEAD"], check=True, cwd=self.table)
        second = self.receive(self.pack_module("modules/load-balancer/.draft"))
        self.assertEqual(second.status, "accepted", second.message)
        self.assertEqual(sdp_sync.publish(second.as_json(), "main", sdp_sync.subprocess_runner(self.table), workspace=self.table)["status"], "published")
        shown = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", "origin/draft-sync/example__infra-modules"],
            check=True, cwd=self.table, capture_output=True, text=True,
        ).stdout
        self.assertNotIn("modules__postgres/definition.yaml", shown)
        self.assertIn("modules__load-balancer/definition.yaml", shown)

    def test_product_catalog_drop_stays_dropped_on_the_open_sync_branch(self) -> None:
        product = self.root / "product"
        central = self.root / "central"
        shutil.copytree(ROOT / "tests/fixtures/sdp_sync/product_repo", product)
        shutil.copytree(ROOT / "tests/fixtures/sdp_sync/central_workspace", central)
        catalog = product / ".draft" / "catalog"
        catalog.mkdir(parents=True)
        (catalog / "keep.yaml").write_text(
            "schemaVersion: '1.0'\nuid: 01M7SYNC02-PC11\ntype: product_component\nname: Keep\ncatalogStatus: stub\n",
            encoding="utf-8",
        )
        (catalog / "drop.yaml").write_text(
            "schemaVersion: '1.0'\nuid: 01M7SYNC02-PC12\ntype: product_component\nname: Drop\ncatalogStatus: stub\n",
            encoding="utf-8",
        )
        origin = self.root / "product-origin.git"
        subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(origin)], check=True, cwd=self.root)
        subprocess.run(["git", "init", "-q", "-b", "main"], check=True, cwd=central)
        for key, value in (("user.name", "t"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            subprocess.run(["git", "config", key, value], check=True, cwd=central)
        subprocess.run(["git", "add", "-A"], check=True, cwd=central)
        subprocess.run(["git", "commit", "-q", "-m", "init"], check=True, cwd=central)
        subprocess.run(["git", "remote", "add", "origin", str(origin)], check=True, cwd=central)
        subprocess.run(["git", "push", "-q", "origin", "main"], check=True, cwd=central)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(
            "#!/usr/bin/env bash\n"
            'case "$1 $2" in\n'
            '  "pr list")\n'
            '    if git rev-parse --verify --quiet refs/remotes/origin/draft-sync/example-org__absence-service >/dev/null; then\n'
            '      echo "[{\\"number\\":5,\\"url\\":\\"https://github.com/example/drafting-table/pull/5\\"}]"\n'
            '    else\n'
            '      echo "[]"\n'
            '    fi ;;\n'
            '  "pr create") echo "https://github.com/example-org/drafting-table/pull/5" ;;\n'
            '  "pr view") git rev-parse HEAD ;;\n'
            "esac\n",
            encoding="utf-8",
        )
        (bin_dir / "gh").chmod(0o755)
        previous_path = os.environ.get("PATH", "")
        os.environ["PATH"] = f"{bin_dir}:{Path(sys.executable).parent}:{previous_path}"
        self.addCleanup(lambda: os.environ.__setitem__("PATH", previous_path))
        first = identity.receive(central, sdp_sync.pack(product, "example-org/absence-service", COMMIT, "refs/heads/main", correlation_id="run-1"))
        self.assertEqual(first.status, "accepted", first.message)
        self.assertEqual(sdp_sync.publish(first.as_json(), "main", sdp_sync.subprocess_runner(central), workspace=central)["status"], "published")
        subprocess.run(["git", "checkout", "-q", "main"], check=True, cwd=central)
        subprocess.run(["git", "reset", "--hard", "HEAD"], check=True, cwd=central)
        (catalog / "drop.yaml").unlink()
        second = identity.receive(central, sdp_sync.pack(product, "example-org/absence-service", COMMIT, "refs/heads/main", correlation_id="run-2"))
        self.assertEqual(second.status, "accepted", second.message)
        self.assertEqual(sdp_sync.publish(second.as_json(), "main", sdp_sync.subprocess_runner(central), workspace=central)["status"], "published")
        shown = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", "origin/draft-sync/example-org__absence-service"],
            check=True, cwd=central, capture_output=True, text=True,
        ).stdout
        self.assertIn("catalog/keep.yaml", shown)
        self.assertNotIn("catalog/drop.yaml", shown)

    def test_open_sync_branch_blocks_a_duplicate_module_uid(self) -> None:
        origin = self.root / "origin.git"
        subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(origin)], check=True, cwd=self.root)
        subprocess.run(["git", "init", "-q", "-b", "main"], check=True, cwd=self.table)
        for key, value in (("user.name", "t"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            subprocess.run(["git", "config", key, value], check=True, cwd=self.table)
        subprocess.run(["git", "add", "-A"], check=True, cwd=self.table)
        subprocess.run(["git", "commit", "-q", "-m", "init"], check=True, cwd=self.table)
        subprocess.run(["git", "remote", "add", "origin", str(origin)], check=True, cwd=self.table)
        subprocess.run(["git", "push", "-q", "origin", "main"], check=True, cwd=self.table)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(
            "#!/usr/bin/env bash\n"
            'case "$1 $2" in\n'
            '  "pr list")\n'
            '    if git rev-parse --verify --quiet refs/remotes/origin/draft-sync/example__infra-modules >/dev/null; then\n'
            '      echo "[{\\"number\\":5,\\"url\\":\\"https://github.com/example/drafting-table/pull/5\\"}]"\n'
            '    else\n'
            '      echo "[]"\n'
            '    fi ;;\n'
            '  "pr create") echo "https://github.com/example/drafting-table/pull/5" ;;\n'
            '  "pr view") git rev-parse HEAD ;;\n'
            "esac\n",
            encoding="utf-8",
        )
        (bin_dir / "gh").chmod(0o755)
        previous_path = os.environ.get("PATH", "")
        os.environ["PATH"] = f"{bin_dir}:{Path(sys.executable).parent}:{previous_path}"
        self.addCleanup(lambda: os.environ.__setitem__("PATH", previous_path))
        first = self.receive(self.pack_module("modules/postgres/.draft"))
        self.assertEqual(first.status, "accepted", first.message)
        self.assertEqual(sdp_sync.publish(first.as_json(), "main", sdp_sync.subprocess_runner(self.table), workspace=self.table)["status"], "published")
        subprocess.run(["git", "checkout", "-q", "main"], check=True, cwd=self.table)
        subprocess.run(["git", "reset", "--hard", "HEAD"], check=True, cwd=self.table)
        duplicate = yaml.safe_load((self.repo / "modules/load-balancer/.draft/definition.yaml").read_text(encoding="utf-8"))
        duplicate["uid"] = POSTGRES_UID
        self.write_module("modules/load-balancer/.draft/definition.yaml", duplicate)
        refused = self.receive(self.pack_module("modules/load-balancer/.draft"))
        self.assertEqual(refused.status, "rejected", refused.message)
        self.assertIn(POSTGRES_UID, refused.message)
        self.assertIn("Example database module", refused.message)

    def test_payload_of_exactly_65000_bytes_is_accepted(self) -> None:
        payload = identity.sign(self.pack_module("modules/postgres/.draft"), repository_id=REPO_ID, repository_owner_id=OWNER_ID)
        encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        pad = 65_000 - len(encoded)
        self.assertGreater(pad, 0)
        definition = dict(self.definition)
        definition["description"] = "x" * pad
        self.write_module("modules/postgres/.draft/definition.yaml", definition)
        payload = identity.sign(self.pack_module("modules/postgres/.draft"), repository_id=REPO_ID, repository_owner_id=OWNER_ID)
        size = len(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        # The description is inside the files value, so JSON escaping can move the size by a few bytes.
        while size > 65_000:
            definition["description"] = definition["description"][:-1]
            self.write_module("modules/postgres/.draft/definition.yaml", definition)
            payload = identity.sign(self.pack_module("modules/postgres/.draft"), repository_id=REPO_ID, repository_owner_id=OWNER_ID)
            size = len(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        while size < 65_000:
            definition["description"] += "x"
            self.write_module("modules/postgres/.draft/definition.yaml", definition)
            payload = identity.sign(self.pack_module("modules/postgres/.draft"), repository_id=REPO_ID, repository_owner_id=OWNER_ID)
            size = len(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        self.assertEqual(size, 65_000)
        accepted = sdp_sync.receive(self.table, payload, central_repository=identity.CENTRAL, keys=identity.JWKS)
        self.assertEqual(accepted.status, "accepted", accepted.message)


    def _publish_workspace(self, workspace: Path, branch: str) -> None:
        origin = self.root / f"{workspace.name}-origin.git"
        subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(origin)], check=True, cwd=self.root)
        subprocess.run(["git", "init", "-q", "-b", "main"], check=True, cwd=workspace)
        for key, value in (("user.name", "t"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            subprocess.run(["git", "config", key, value], check=True, cwd=workspace)
        subprocess.run(["git", "add", "-A"], check=True, cwd=workspace)
        subprocess.run(["git", "commit", "-q", "-m", "init"], check=True, cwd=workspace)
        subprocess.run(["git", "remote", "add", "origin", str(origin)], check=True, cwd=workspace)
        subprocess.run(["git", "push", "-q", "origin", "main"], check=True, cwd=workspace)
        bin_dir = self.root / f"{workspace.name}-bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(
            "#!/usr/bin/env bash\n"
            'case "$1 $2" in\n'
            '  "pr list")\n'
            f'    if git rev-parse --verify --quiet refs/remotes/origin/{branch} >/dev/null; then\n'
            '      echo "[{\\"number\\":5,\\"url\\":\\"https://github.com/example/drafting-table/pull/5\\"}]"\n'
            '    else\n'
            '      echo "[]"\n'
            '    fi ;;\n'
            '  "pr create") echo "https://github.com/example/drafting-table/pull/5" ;;\n'
            '  "pr view") git rev-parse HEAD ;;\n'
            "esac\n",
            encoding="utf-8",
        )
        (bin_dir / "gh").chmod(0o755)
        previous_path = os.environ.get("PATH", "")
        os.environ["PATH"] = f"{bin_dir}:{Path(sys.executable).parent}:{previous_path}"
        self.addCleanup(lambda: os.environ.__setitem__("PATH", previous_path))

    def _checkout_main(self, workspace: Path) -> None:
        subprocess.run(["git", "checkout", "-q", "main"], check=True, cwd=workspace)
        subprocess.run(["git", "reset", "--hard", "HEAD"], check=True, cwd=workspace)

    def _receiver_validate(self, workspace: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(VALIDATE), "--workspace", str(workspace)],
            capture_output=True, text=True, cwd=str(workspace),
        )

    def _gate_baseline(self, workspace: Path, payload: dict) -> Path:
        payload_path = self.root / f"{workspace.name}-payload.json"
        baseline = self.root / f"{workspace.name}-baseline.json"
        payload_path.write_text(json.dumps(payload), encoding="utf-8")
        recorded = subprocess.run(
            [sys.executable, str(SYNC), "gate", "--workspace", str(workspace),
             "--payload", str(payload_path), "--baseline", str(baseline)],
            capture_output=True, text=True, cwd=str(workspace),
        )
        self.assertEqual(recorded.returncode, 0, recorded.stdout + recorded.stderr)
        return baseline

    def _gate_check(self, workspace: Path, result: sdp_sync.Result, baseline: Path) -> subprocess.CompletedProcess[str]:
        result_path = self.root / f"{workspace.name}-result.json"
        log = self.root / f"{workspace.name}-validate.log"
        result_path.write_text(json.dumps(result.as_json()), encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SYNC), "gate", "--workspace", str(workspace),
             "--result", str(result_path), "--baseline", str(baseline),
             "--validate-log", str(log)],
            capture_output=True, text=True, cwd=str(workspace),
        )

    def _receive_through_gate(self, workspace: Path, payload: dict, receive) -> tuple[sdp_sync.Result, subprocess.CompletedProcess[str]]:
        baseline = self._gate_baseline(workspace, payload)
        result = receive(payload)
        return result, self._gate_check(workspace, result, baseline)

    def _regenerate_indexes(self, workspace: Path) -> None:
        output = workspace / "docs/assets/draft-indexes.json"
        output.parent.mkdir(parents=True, exist_ok=True)
        generated = subprocess.run(
            [sys.executable, str(TOOLS / "generate_indexes.py"), "--workspace", str(workspace), "--output", str(output)],
            capture_output=True, text=True, cwd=str(workspace),
        )
        self.assertEqual(generated.returncode, 0, generated.stdout + generated.stderr)
        ai_output = workspace / ".draft" / "AI_INDEX.md"
        ai_output.parent.mkdir(parents=True, exist_ok=True)
        retarget = """
import importlib.util
import sys
from pathlib import Path
script, repo_root, framework_root, output = sys.argv[1:]
spec = importlib.util.spec_from_file_location("draft_generate_ai_index_retarget", script)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
module.REPO_ROOT = Path(repo_root)
module.FRAMEWORK_ROOT = Path(framework_root)
module.OUTPUT_PATH = Path(output)
module.main()
"""
        ai_generated = subprocess.run(
            [sys.executable, "-c", retarget,
             str(TOOLS / "generate_ai_index.py"), str(workspace), str(ROOT / "framework"), str(ai_output)],
            capture_output=True, text=True, cwd=str(workspace),
        )
        self.assertEqual(ai_generated.returncode, 0, ai_generated.stdout + ai_generated.stderr)
        self.assertTrue(ai_output.is_file())

    def _publish_after_indexes(self, workspace: Path, result: sdp_sync.Result) -> dict:
        self._regenerate_indexes(workspace)
        return sdp_sync.publish(result.as_json(), "main", sdp_sync.subprocess_runner(workspace), workspace=workspace)

    def _branch_files(self, workspace: Path, branch: str) -> str:
        return subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", f"origin/{branch}"],
            check=True, cwd=workspace, capture_output=True, text=True,
        ).stdout

    def test_deleting_the_last_unmerged_module_updates_the_open_sync_branch(self) -> None:
        branch = "draft-sync/example__infra-modules"
        self._publish_workspace(self.table, branch)
        first = self.receive(self.pack_module("modules/postgres/.draft"))
        self.assertEqual(first.status, "accepted", first.message)
        self.assertEqual(
            sdp_sync.publish(first.as_json(), "main", sdp_sync.subprocess_runner(self.table), workspace=self.table)["status"],
            "published",
        )
        self._checkout_main(self.table)
        (self.repo / "modules/postgres/.draft/definition.yaml").unlink()
        deleted, gated = self._receive_through_gate(
            self.table, self.pack_module("modules/postgres/.draft", action="delete"), self.receive,
        )
        self.assertEqual(deleted.status, "accepted", deleted.message)
        validated = self._receiver_validate(self.table)
        self.assertNotEqual(validated.returncode, 0, validated.stdout)
        self.assertIn(POSTGRES_UID, validated.stdout + validated.stderr)
        self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)
        outcome = sdp_sync.publish(deleted.as_json(), "main", sdp_sync.subprocess_runner(self.table), workspace=self.table)
        self.assertEqual(outcome["status"], "published", outcome)
        self.assertNotIn("modules__postgres/definition.yaml", self._branch_files(self.table, branch))
        status = subprocess.run(
            ["git", "status", "--porcelain=v1"],
            check=True, cwd=self.table, capture_output=True, text=True,
        ).stdout
        self.assertNotIn("AD ", status)

    def test_receiver_publishes_a_consumed_definition_delete_after_validate_fails(self) -> None:
        branch = "draft-sync/example__infra-modules"
        self._publish_workspace(self.table, branch)
        first = self.receive(self.pack_module("modules/postgres/.draft"))
        self.assertEqual(first.status, "accepted", first.message)
        self.assertEqual(self._receiver_validate(self.table).returncode, 0)
        self.assertEqual(
            sdp_sync.publish(first.as_json(), "main", sdp_sync.subprocess_runner(self.table), workspace=self.table)["status"],
            "published",
        )
        self._checkout_main(self.table)
        (self.repo / "modules/postgres/.draft/definition.yaml").unlink()
        deleted, gated = self._receive_through_gate(
            self.table, self.pack_module("modules/postgres/.draft", action="delete"), self.receive,
        )
        self.assertEqual(deleted.status, "accepted", deleted.message)
        validated = self._receiver_validate(self.table)
        self.assertNotEqual(validated.returncode, 0, "consumers still reference the released uid")
        self.assertIn("01JEXAMP00-PG01", validated.stdout + validated.stderr)
        self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)
        outcome = sdp_sync.publish(deleted.as_json(), "main", sdp_sync.subprocess_runner(self.table), workspace=self.table)
        self.assertEqual(outcome["status"], "published", outcome)
        self.assertNotIn("modules__postgres/definition.yaml", self._branch_files(self.table, branch))

    def test_deleting_the_last_unmerged_product_cache_updates_the_open_sync_branch(self) -> None:
        product = self.root / "product"
        central = self.root / "central"
        shutil.copytree(ROOT / "tests/fixtures/sdp_sync/product_repo", product)
        shutil.copytree(ROOT / "tests/fixtures/sdp_sync/central_workspace", central)
        branch = "draft-sync/example-org__absence-service"
        self._publish_workspace(central, branch)
        first = identity.receive(central, sdp_sync.pack(product, "example-org/absence-service", COMMIT, "refs/heads/main", correlation_id="run-1"))
        self.assertEqual(first.status, "accepted", first.message)
        self.assertEqual(
            sdp_sync.publish(first.as_json(), "main", sdp_sync.subprocess_runner(central), workspace=central)["status"],
            "published",
        )
        self._checkout_main(central)
        (product / ".draft" / "sdp.yaml").unlink()
        deleted = identity.receive(central, sdp_sync.pack(product, "example-org/absence-service", COMMIT, "refs/heads/main", correlation_id="run-2"))
        self.assertEqual(deleted.status, "accepted", deleted.message)
        self._receiver_validate(central)
        outcome = sdp_sync.publish(deleted.as_json(), "main", sdp_sync.subprocess_runner(central), workspace=central)
        self.assertEqual(outcome["status"], "published", outcome)
        self.assertNotIn(".draft/external_sdps/example-org__absence-service/sdp.yaml", self._branch_files(central, branch))

    def test_sibling_sync_does_not_restore_a_module_deleted_on_the_open_pr(self) -> None:
        branch = "draft-sync/example__infra-modules"
        cached = self.cache("modules__postgres")
        cached.mkdir(parents=True)
        shutil.copyfile(self.repo / "modules/postgres/.draft/definition.yaml", cached / "definition.yaml")
        self._publish_workspace(self.table, branch)
        (self.repo / "modules/postgres/.draft/definition.yaml").unlink()
        deleted = self.receive(self.pack_module("modules/postgres/.draft", action="delete"))
        self.assertEqual(deleted.status, "accepted", deleted.message)
        self.assertEqual(
            sdp_sync.publish(deleted.as_json(), "main", sdp_sync.subprocess_runner(self.table), workspace=self.table)["status"],
            "published",
        )
        self.assertNotIn("modules__postgres/definition.yaml", self._branch_files(self.table, branch))
        self._checkout_main(self.table)
        self.assertTrue((self.cache("modules__postgres") / "definition.yaml").is_file())
        sibling = self.receive(self.pack_module("modules/load-balancer/.draft"))
        self.assertEqual(sibling.status, "accepted", sibling.message)
        self.assertFalse((self.cache("modules__postgres") / "definition.yaml").exists())
        self.assertEqual(
            sdp_sync.publish(sibling.as_json(), "main", sdp_sync.subprocess_runner(self.table), workspace=self.table)["status"],
            "published",
        )
        shown = self._branch_files(self.table, branch)
        self.assertNotIn("modules__postgres/definition.yaml", shown)
        self.assertIn("modules__load-balancer/definition.yaml", shown)

    def test_receiver_gate_publishes_a_sibling_upsert_after_a_consumed_delete(self) -> None:
        branch = "draft-sync/example__infra-modules"
        self._publish_workspace(self.table, branch)
        for module_path in ("modules/postgres/.draft", "modules/load-balancer/.draft"):
            accepted, gated = self._receive_through_gate(self.table, self.pack_module(module_path), self.receive)
            self.assertEqual(accepted.status, "accepted", accepted.message)
            self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)
            self.assertEqual(self._publish_after_indexes(self.table, accepted)["status"], "published")
            self._checkout_main(self.table)
        (self.repo / "modules/postgres/.draft/definition.yaml").unlink()
        deleted, gated = self._receive_through_gate(
            self.table, self.pack_module("modules/postgres/.draft", action="delete"), self.receive,
        )
        self.assertEqual(deleted.status, "accepted", deleted.message)
        self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)
        self.assertEqual(self._publish_after_indexes(self.table, deleted)["status"], "published")
        self._checkout_main(self.table)
        changed = yaml.safe_load((self.repo / "modules/load-balancer/.draft/definition.yaml").read_text(encoding="utf-8"))
        changed["definitionVersion"] = "9.9.9"
        self.write_module("modules/load-balancer/.draft/definition.yaml", changed)
        sibling, gated = self._receive_through_gate(self.table, self.pack_module("modules/load-balancer/.draft"), self.receive)
        self.assertEqual(sibling.status, "accepted", sibling.message)
        self.assertNotEqual(self._receiver_validate(self.table).returncode, 0, "the consumed delete still leaves dangling references")
        self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)
        self.assertEqual(self._publish_after_indexes(self.table, sibling)["status"], "published")
        stored = subprocess.run(
            ["git", "show", f"origin/{branch}:.draft/external_sdps/example__infra-modules/modules__load-balancer/definition.yaml"],
            check=True, cwd=self.table, capture_output=True, text=True,
        ).stdout
        self.assertEqual(yaml.safe_load(stored)["definitionVersion"], "9.9.9")
        self.assertNotIn("modules__postgres/definition.yaml", self._branch_files(self.table, branch))

    def test_receiver_gate_blocks_an_upsert_that_introduces_a_failure(self) -> None:
        branch = "draft-sync/example__infra-modules"
        self._publish_workspace(self.table, branch)
        first, gated = self._receive_through_gate(self.table, self.pack_module("modules/postgres/.draft"), self.receive)
        self.assertEqual(first.status, "accepted", first.message)
        self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)
        self.assertEqual(self._publish_after_indexes(self.table, first)["status"], "published")
        before = subprocess.run(
            ["git", "show", f"origin/{branch}:.draft/external_sdps/example__infra-modules/modules__postgres/definition.yaml"],
            check=True, cwd=self.table, capture_output=True, text=True,
        ).stdout
        self._checkout_main(self.table)
        broken = dict(self.definition)
        broken["definitionVersion"] = "not-a-version"
        self.write_module("modules/postgres/.draft/definition.yaml", broken)
        accepted, gated = self._receive_through_gate(self.table, self.pack_module("modules/postgres/.draft"), self.receive)
        self.assertEqual(accepted.status, "accepted", accepted.message)
        self.assertNotEqual(gated.returncode, 0, gated.stdout + gated.stderr)
        self.assertIn("definitionVersion must be MAJOR.MINOR.PATCH", gated.stderr)
        after = subprocess.run(
            ["git", "show", f"origin/{branch}:.draft/external_sdps/example__infra-modules/modules__postgres/definition.yaml"],
            check=True, cwd=self.table, capture_output=True, text=True,
        ).stdout
        self.assertEqual(after, before)

    def test_receiver_gate_does_not_block_on_preexisting_unrelated_failures(self) -> None:
        branch = "draft-sync/example__infra-modules"
        broken = self.table / "catalog/engineering/systems/preexisting-broken.yaml"
        broken.parent.mkdir(parents=True, exist_ok=True)
        broken.write_text("schemaVersion: '1.0'\nuid: 01JEXAMP00-XX99\ntype: system\nname: Broken preexisting\n", encoding="utf-8")
        self._publish_workspace(self.table, branch)
        self.assertNotEqual(self._receiver_validate(self.table).returncode, 0)
        accepted, gated = self._receive_through_gate(self.table, self.pack_module("modules/postgres/.draft"), self.receive)
        self.assertEqual(accepted.status, "accepted", accepted.message)
        self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)
        self.assertEqual(self._publish_after_indexes(self.table, accepted)["status"], "published")
        shown = self._branch_files(self.table, branch)
        self.assertIn("modules__postgres/definition.yaml", shown)
        self.assertIn("catalog/engineering/systems/preexisting-broken.yaml", shown)
        self.assertIn("docs/assets/draft-indexes.json", shown)
        self.assertIn(".draft/AI_INDEX.md", shown)

    def test_receiver_gate_blocks_a_bad_upsert_when_a_multiline_parse_error_already_exists(self) -> None:
        branch = "draft-sync/example__infra-modules"
        broken = self.table / "catalog/aaa-broken.yaml"
        broken.write_text("foo: [1, 2\nbar: 3\n", encoding="utf-8")
        self._publish_workspace(self.table, branch)
        first, gated = self._receive_through_gate(self.table, self.pack_module("modules/postgres/.draft"), self.receive)
        self.assertEqual(first.status, "accepted", first.message)
        self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)
        self.assertEqual(self._publish_after_indexes(self.table, first)["status"], "published")
        before = subprocess.run(
            ["git", "show", f"origin/{branch}:.draft/external_sdps/example__infra-modules/modules__postgres/definition.yaml"],
            check=True, cwd=self.table, capture_output=True, text=True,
        ).stdout
        self._checkout_main(self.table)
        invalid = dict(self.definition)
        invalid["definitionVersion"] = "not-a-version"
        self.write_module("modules/postgres/.draft/definition.yaml", invalid)
        accepted, gated = self._receive_through_gate(self.table, self.pack_module("modules/postgres/.draft"), self.receive)
        self.assertEqual(accepted.status, "accepted", accepted.message)
        validated = self._receiver_validate(self.table)
        self.assertIn("definitionVersion must be MAJOR.MINOR.PATCH", validated.stdout + validated.stderr)
        self.assertNotEqual(gated.returncode, 0, gated.stdout + gated.stderr)
        self.assertIn("definitionVersion must be MAJOR.MINOR.PATCH", gated.stderr)
        after = subprocess.run(
            ["git", "show", f"origin/{branch}:.draft/external_sdps/example__infra-modules/modules__postgres/definition.yaml"],
            check=True, cwd=self.table, capture_output=True, text=True,
        ).stdout
        self.assertEqual(after, before)

    def test_receiver_gate_allows_a_valid_upsert_when_a_parse_error_only_shifts(self) -> None:
        broken = self.table / "catalog/aaa-broken.yaml"
        broken.write_text("foo: [1, 2\nbar: 3\n", encoding="utf-8")
        self._publish_workspace(self.table, "draft-sync/example__infra-modules")
        baseline = self._gate_baseline(self.table, self.pack_module("modules/postgres/.draft"))
        broken.write_text("\n\nfoo: [1, 2\nbar: 3\n", encoding="utf-8")
        accepted = self.receive(self.pack_module("modules/postgres/.draft"))
        self.assertEqual(accepted.status, "accepted", accepted.message)
        shifted = self._receiver_validate(self.table)
        self.assertIn("line 3, column 6", shifted.stdout + shifted.stderr)
        gated = self._gate_check(self.table, accepted, baseline)
        self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)

    def test_overlay_fails_when_the_open_sync_pull_request_cannot_be_listed(self) -> None:
        subprocess.run(["git", "init", "-q", "-b", "main"], check=True, cwd=self.table)

        def run(args: list[str]) -> subprocess.CompletedProcess[str]:
            if args[:3] == ["gh", "pr", "list"]:
                return subprocess.CompletedProcess(args, 1, "", "gh: not logged in")
            return subprocess.CompletedProcess(args, 0, "", "")

        with self.assertRaises(sdp_sync.SyncError) as caught:
            sdp_sync.overlay_open_sync_cache(self.table, REPOSITORY, run)
        self.assertIn("cannot list the open sync pull request", str(caught.exception))

    def test_overlay_list_failure_names_missing_gh_token(self) -> None:
        subprocess.run(["git", "init", "-q", "-b", "main"], check=True, cwd=self.table)

        def run(args: list[str]) -> subprocess.CompletedProcess[str]:
            if args[:3] == ["gh", "pr", "list"]:
                return subprocess.CompletedProcess(args, 1, "", "gh: not logged in")
            return subprocess.CompletedProcess(args, 0, "", "")

        previous = {key: os.environ.pop(key) for key in ("GH_TOKEN", "GITHUB_TOKEN") if key in os.environ}
        self.addCleanup(os.environ.update, previous)
        with self.assertRaises(sdp_sync.SyncError) as caught:
            sdp_sync.overlay_open_sync_cache(self.table, REPOSITORY, run)
        message = str(caught.exception)
        self.assertIn("cannot list the open sync pull request", message)
        self.assertIn("GH_TOKEN and GITHUB_TOKEN are unset", message)
        self.assertIn("sync_templates.py --workspace .", message)
        self.assertIn("add GH_TOKEN to the receive step", message)

    def test_preview_packs_a_module_registration(self) -> None:
        result = team_ci.preview(
            self.repo, REPOSITORY, self.table, module_path="modules/postgres/.draft", kind="service_definition",
        )
        self.assertEqual(result["status"], "valid", result.get("validation") or result["message"])
        self.assertEqual(result["files"], ["modules/postgres/.draft/definition.yaml"])
        refused = team_ci.preview(self.repo, REPOSITORY, self.table)
        self.assertEqual(refused["status"], "rejected")
        self.assertIn("no product registration", refused["message"])
        previewed = team_ci.preview_all_registrations(self.repo, REPOSITORY, self.table)
        self.assertEqual(previewed["status"], "valid", previewed.get("validation") or previewed["message"])
        self.assertIn("modules/postgres/.draft/definition.yaml", previewed["files"])
        self.assertIn("modules/load-balancer/.draft/definition.yaml", previewed["files"])

    def test_preview_all_registrations_skips_inactive_registrations(self) -> None:
        broken = dict(self.definition)
        broken["uid"] = "not-a-uid"
        self.write_module("modules/cache/.draft/definition.yaml", broken)
        self.write_registration("product-reg-infra-modules-cache.yaml", registration(
            uid="01JEXAMP00-MR03", name="Example cache module", kind="service_definition",
            status="suspended",
            sdpManifest={"mode": "git", "path": "modules/cache/.draft"},
        ))
        previewed = team_ci.preview_all_registrations(self.repo, REPOSITORY, self.table)
        self.assertEqual(previewed["status"], "valid", previewed.get("validation") or previewed["message"])
        self.assertNotIn("modules/cache/.draft/definition.yaml", previewed["files"])
        self.assertIn("modules/postgres/.draft/definition.yaml", previewed["files"])
        self.assertIn("modules/load-balancer/.draft/definition.yaml", previewed["files"])

    def test_preview_all_registrations_rejects_when_none_are_active(self) -> None:
        for name in (
            "product-reg-infra-modules-postgres.yaml",
            "product-reg-infra-modules-load-balancer.yaml",
        ):
            path = self.table / "catalog/engineering/product-registrations" / name
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            data["status"] = "suspended"
            path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        previewed = team_ci.preview_all_registrations(self.repo, REPOSITORY, self.table)
        self.assertEqual(previewed["status"], "rejected")
        self.assertIn("no active registration", previewed["message"])
        code = team_ci.main([
            "preview", "--all-registrations", "--repo-root", str(self.repo),
            "--repository", REPOSITORY, "--table", str(self.table),
        ])
        self.assertEqual(code, 1)

    def test_preview_all_registrations_includes_nested_module_paths(self) -> None:
        nested = dict(self.definition)
        nested["uid"] = "01JEXAMP00-ST01"
        nested["name"] = "Example nested store"
        self.write_module("teams/platform/modules/store/.draft/definition.yaml", nested)
        self.write_registration("product-reg-infra-modules-store.yaml", registration(
            uid="01JEXAMP00-MR04", name="Example nested store module", kind="service_definition",
            sdpManifest={"mode": "git", "path": "teams/platform/modules/store/.draft"},
        ))
        previewed = team_ci.preview_all_registrations(self.repo, REPOSITORY, self.table)
        self.assertEqual(previewed["status"], "valid", previewed.get("validation") or previewed["message"])
        self.assertIn("teams/platform/modules/store/.draft/definition.yaml", previewed["files"])
        self.assertIn("modules/postgres/.draft/definition.yaml", previewed["files"])
        self.assertIn("modules/load-balancer/.draft/definition.yaml", previewed["files"])

    def test_one_failing_registration_fails_the_whole_preview(self) -> None:
        broken = yaml.safe_load(
            (self.repo / "modules/load-balancer/.draft/definition.yaml").read_text(encoding="utf-8")
        )
        broken.pop("serviceRole")
        self.write_module("modules/load-balancer/.draft/definition.yaml", broken)
        previewed = team_ci.preview_all_registrations(self.repo, REPOSITORY, self.table)
        self.assertEqual(previewed["status"], "rejected")
        self.assertIn("must declare serviceRole: definition", previewed["message"])
        self.assertIn("modules/load-balancer/.draft/definition.yaml", previewed["message"])

    def test_preview_all_registrations_covers_a_product_and_its_modules(self) -> None:
        product = {
            "schemaVersion": "1.0",
            "uid": "01JEXAMP00-SD99",
            "type": "software_deployment_pattern",
            "name": "Example module product",
            "catalogStatus": "incomplete",
            "lifecycleStatus": "candidate",
        }
        draft = self.repo / ".draft"
        draft.mkdir(parents=True, exist_ok=True)
        (draft / "sdp.yaml").write_text(yaml.safe_dump(product, sort_keys=False), encoding="utf-8")
        self.write_registration("product-reg-infra-modules-product.yaml", registration(
            uid="01JEXAMP00-PR99", name="Example module product",
        ))
        previewed = team_ci.preview_all_registrations(self.repo, REPOSITORY, self.table)
        self.assertEqual(previewed["status"], "valid", previewed.get("validation") or previewed["message"])
        self.assertIn(".draft/sdp.yaml", previewed["files"])
        self.assertIn("modules/postgres/.draft/definition.yaml", previewed["files"])
        self.assertIn("modules/load-balancer/.draft/definition.yaml", previewed["files"])

    def test_existing_product_sync_tests_still_describe_root_sync(self) -> None:
        packed = sdp_sync.pack(
            ROOT / "tests/fixtures/sdp_sync/product_repo",
            "example-org/absence-service", COMMIT, "refs/heads/main", correlation_id="run-1",
        )
        self.assertNotIn("modulePath", packed)
        self.assertIn(".draft/sdp.yaml", packed["files"])


if __name__ == "__main__":
    unittest.main()
