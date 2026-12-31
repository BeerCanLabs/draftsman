"""Demo 2: a centrally written definition handed to its module keeps uid, history and consumers."""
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
from tests import sdp_sync_identity as identity  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "version_change_impact"
VALIDATE = TOOLS / "validate.py"
BROWSER = TOOLS / "generate_browser.py"
DRAFT = TOOLS / "draft.py"
TEAM_CI = TOOLS / "team_ci.py"
DIAGRAM = TOOLS / "generate_diagram.py"
SYNC = TOOLS / "sdp_sync.py"
REPOSITORY = "example/infra-modules"
OTHER_REPOSITORY = "example/other-modules"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
REPO_ID = "123456789"
OWNER_ID = "987654"
POSTGRES_UID = "01JEXAMP00-PG01"
RA_UID = "01JEXAMP00-RA01"
ORDERS_UID = "01JEXAMP00-SD01"
CENTRAL = "catalog/shared-services/data-store-services/data-store-service-postgresql-database.yaml"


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
    repository = fields.pop("repository", REPOSITORY)
    repo_id = fields.pop("repo_id", REPO_ID)
    owner_id = fields.pop("owner_id", OWNER_ID)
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
            "url": f"https://github.com/{repository}",
            "defaultBranch": "main",
            "id": repo_id,
            "ownerId": owner_id,
        },
    }
    data.update(fields)
    return data


class HandoverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.table = self.root / "table"
        self.repo = self.root / "modules"
        shutil.copytree(FIXTURE, self.table)
        self.central_path = self.table / CENTRAL
        self.definition = yaml.safe_load(self.central_path.read_text(encoding="utf-8"))
        self.write_module("modules/postgres/.draft/definition.yaml", self.definition)
        self.write_registration("product-reg-infra-modules-postgres.yaml", registration(
            uid="01JEXAMP00-MR01", name="Example database module", kind="service_definition",
            sdpManifest={"mode": "git", "path": "modules/postgres/.draft"},
            handover={"uids": [POSTGRES_UID]},
        ))

    def write_module(self, relative: str, data: dict, repo: Path | None = None) -> None:
        path = (repo or self.repo) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    def write_registration(self, name: str, data: dict) -> None:
        path = self.table / "catalog/engineering/product-registrations" / name
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    def receive(self, payload: dict, **overrides) -> sdp_sync.Result:
        overrides.setdefault("repository_id", REPO_ID)
        overrides.setdefault("repository_owner_id", OWNER_ID)
        return identity.receive(self.table, payload, **overrides)

    def pack_module(
        self,
        module_path: str = "modules/postgres/.draft",
        kind: str = "service_definition",
        action: str | None = None,
        repository: str = REPOSITORY,
        repo: Path | None = None,
    ) -> dict:
        return sdp_sync.pack(
            repo or self.repo, repository, COMMIT, "refs/heads/main",
            correlation_id="run-1-" + module_sync.cache_folder_name(module_path),
            module_path=module_path, kind=kind, action=action,
        )

    def cache(self, folder: str = "modules__postgres") -> Path:
        return self.table / ".draft/external_sdps/example__infra-modules" / folder

    def gate_baseline(self, payload: dict) -> Path:
        payload_path = self.root / "payload.json"
        baseline = self.root / "baseline.json"
        payload_path.write_text(json.dumps(payload), encoding="utf-8")
        recorded = subprocess.run(
            [sys.executable, str(SYNC), "gate", "--workspace", str(self.table),
             "--payload", str(payload_path), "--baseline", str(baseline)],
            capture_output=True, text=True, cwd=str(self.table),
        )
        self.assertEqual(recorded.returncode, 0, recorded.stdout + recorded.stderr)
        return baseline

    def gate_check(self, result: sdp_sync.Result, baseline: Path) -> subprocess.CompletedProcess[str]:
        result_path = self.root / "result.json"
        result_path.write_text(json.dumps(result.as_json()), encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SYNC), "gate", "--workspace", str(self.table),
             "--result", str(result_path), "--baseline", str(baseline)],
            capture_output=True, text=True, cwd=str(self.table),
        )

    def orders_page(self, site: str = "site") -> dict:
        data = browser_payload(self.table, self.root / site)
        return next(item for item in data["objects"] if item["uid"] == ORDERS_UID)["productPage"]

    def test_handover_before_sync_keeps_the_central_file_effective(self) -> None:
        result = run_validate(self.table)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        impact = run_impact(self.table, POSTGRES_UID)
        self.assertEqual(impact.returncode, 0, impact.stdout + impact.stderr)
        self.assertIn("example/orders", impact.stdout)
        page = next(item for item in browser_payload(self.table, self.root / "before")["objects"] if item["uid"] == POSTGRES_UID)
        self.assertIn("shared-services", page.get("source", "") + str(page.get("_source", "")))
        orders = self.orders_page("before-orders")
        self.assertEqual(orders["services"][0]["versionPinned"], "2.3.0")
        self.assertEqual(orders["services"][0]["setup"], "multi-az")

    def test_first_sync_keeps_uid_history_and_pinned_products(self) -> None:
        before_impact = run_impact(self.table, POSTGRES_UID)
        before_page = self.orders_page("before")
        synced = self.receive(self.pack_module())
        self.assertEqual(synced.status, "accepted", synced.message)
        self.assertNotIn("HANDOVER", synced.message)
        self.assertTrue(self.central_path.is_file())
        stored = yaml.safe_load((self.cache() / "definition.yaml").read_text(encoding="utf-8"))
        self.assertEqual(stored["uid"], POSTGRES_UID)
        self.assertEqual(stored["definitionVersion"], "3.0.0")
        self.assertEqual(stored["changelog"][1]["version"], "2.3.0")
        self.assertEqual([item["id"] for item in stored["changelog"][1]["setups"]], ["single-zone", "multi-az"])
        result = run_validate(self.table)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("duplicate uid", result.stdout)
        after_impact = run_impact(self.table, POSTGRES_UID)
        self.assertEqual(after_impact.returncode, 0, after_impact.stdout + after_impact.stderr)
        self.assertEqual(before_impact.stdout, after_impact.stdout)
        after_page = self.orders_page("after")
        self.assertEqual(after_page["services"][0]["versionPinned"], before_page["services"][0]["versionPinned"])
        self.assertEqual(after_page["services"][0]["setup"], before_page["services"][0]["setup"])
        self.assertEqual(after_page["services"][0]["currentVersion"], "3.0.0")
        before_rows = {row["requirementId"]: row["status"] for row in before_page["requirements"]}
        after_rows = {row["requirementId"]: row["status"] for row in after_page["requirements"]}
        self.assertEqual(before_rows, after_rows)
        definition = next(
            item for item in browser_payload(self.table, self.root / "def")["objects"] if item["uid"] == POSTGRES_UID
        )
        self.assertIn("modules__postgres", str(definition.get("source", "")) + str(definition.get("_source", "")))
        diagram_path = self.root / "definition.html"
        diagram = subprocess.run(
            [sys.executable, str(DIAGRAM), "--workspace", str(self.table), "--definition", POSTGRES_UID,
             "--output", str(diagram_path)],
            capture_output=True, text=True, cwd=str(ROOT),
        )
        self.assertEqual(diagram.returncode, 0, diagram.stdout + diagram.stderr)
        diagram_html = diagram_path.read_text(encoding="utf-8")
        self.assertIn("PostgreSQL Database", diagram_html)
        self.assertIn("Multi-AZ", diagram_html)
        self.assertIn("PostgreSQL engine: standby", diagram_html)

    def test_central_without_service_role_matches_module_copy(self) -> None:
        central = dict(self.definition)
        central.pop("serviceRole")
        self.central_path.write_text(yaml.safe_dump(central, sort_keys=False), encoding="utf-8")
        module = dict(central)
        module["serviceRole"] = "definition"
        self.write_module("modules/postgres/.draft/definition.yaml", module)
        result = run_validate(self.table)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        synced = self.receive(self.pack_module())
        self.assertEqual(synced.status, "accepted", synced.message)
        self.assertNotIn("HANDOVER", " ".join(synced.warnings) + synced.message)

    def test_differing_first_sync_warns_and_dropped_history_breaks_the_pin(self) -> None:
        changed = dict(self.definition)
        changed["description"] = "Owner published the next copy"
        self.write_module("modules/postgres/.draft/definition.yaml", changed)
        payload = self.pack_module()
        baseline = self.gate_baseline(payload)
        synced = self.receive(payload)
        self.assertEqual(synced.status, "accepted", synced.message)
        self.assertIn(
            f"HANDOVER {POSTGRES_UID} synced copy differs from the central copy; the synced copy is now effective",
            synced.warnings,
        )
        gated = self.gate_check(synced, baseline)
        self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)
        self.assertIn("publish allowed", gated.stdout)
        dropped = dict(self.definition)
        dropped["changelog"] = [entry for entry in dropped["changelog"] if entry.get("version") != "2.3.0"]
        self.write_module("modules/postgres/.draft/definition.yaml", dropped)
        # A later sync is a normal version change and carries no handover warning.
        later = self.receive(self.pack_module())
        self.assertEqual(later.status, "accepted", later.message)
        self.assertFalse(any("HANDOVER" in item for item in later.warnings))
        failed = run_validate(self.table)
        self.assertNotEqual(failed.returncode, 0)
        impact = run_impact(self.table, POSTGRES_UID)
        self.assertEqual(impact.returncode, 0, impact.stdout + impact.stderr)
        self.assertIn("example/orders", impact.stdout)
        self.assertIn(
            f"WARNING {POSTGRES_UID}: example/orders has an invalid service pin; run draft validate",
            impact.stderr,
        )

    def test_first_sync_that_drops_pinned_history_is_accepted_with_handover_warning(self) -> None:
        dropped = dict(self.definition)
        dropped["changelog"] = [entry for entry in dropped["changelog"] if entry.get("version") != "2.3.0"]
        self.write_module("modules/postgres/.draft/definition.yaml", dropped)
        payload = self.pack_module()
        baseline = self.gate_baseline(payload)
        synced = self.receive(payload)
        self.assertEqual(synced.status, "accepted", synced.message)
        self.assertIn(
            f"HANDOVER {POSTGRES_UID} synced copy differs from the central copy; the synced copy is now effective",
            synced.warnings,
        )
        gated = self.gate_check(synced, baseline)
        self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)
        failed = run_validate(self.table)
        self.assertNotEqual(failed.returncode, 0)
        impact = run_impact(self.table, POSTGRES_UID)
        self.assertEqual(impact.returncode, 0, impact.stdout + impact.stderr)
        self.assertIn("example/orders", impact.stdout)
        self.assertIn(
            f"WARNING {POSTGRES_UID}: example/orders has an invalid service pin; run draft validate",
            impact.stderr,
        )

    def test_first_handover_that_changes_definition_type_cannot_publish(self) -> None:
        changed = dict(self.definition)
        changed["type"] = "runtime_service"
        changed["host"] = "01JEXAMP00-HS01"
        changed.pop("setups", None)
        changed.pop("deploymentPattern", None)
        self.write_module("modules/postgres/.draft/definition.yaml", changed)
        payload = self.pack_module()
        baseline = self.gate_baseline(payload)
        synced = self.receive(payload)
        self.assertEqual(synced.status, "accepted", synced.message)
        self.assertIn(
            f"HANDOVER {POSTGRES_UID} synced copy differs from the central copy; the synced copy is now effective",
            synced.warnings,
        )
        failed = run_validate(self.table)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn(f"runsOn must reference a DataStoreService (got '{POSTGRES_UID}')", failed.stdout)
        gated = self.gate_check(synced, baseline)
        self.assertNotEqual(gated.returncode, 0, gated.stdout + gated.stderr)
        self.assertIn("runsOn must reference a DataStoreService", gated.stderr)

    def test_other_registration_cannot_take_the_uid(self) -> None:
        other_repo = self.root / "other"
        self.write_module("modules/postgres/.draft/definition.yaml", self.definition, repo=other_repo)
        self.write_registration("product-reg-other-modules-postgres.yaml", registration(
            uid="01JEXAMP00-MR02", name="Example other module", kind="service_definition",
            repository=OTHER_REPOSITORY, repo_id="222", owner_id="333",
            sdpManifest={"mode": "git", "path": "modules/postgres/.draft"},
        ))
        refused = self.receive(
            self.pack_module(repository=OTHER_REPOSITORY, repo=other_repo),
            repository_id="222", repository_owner_id="333",
        )
        self.assertEqual(refused.status, "rejected")
        self.assertIn('owned by registration "Example database module"', refused.message)

    def write_second_handover(self) -> Path:
        other_repo = self.root / "other"
        self.write_module("modules/postgres/.draft/definition.yaml", self.definition, repo=other_repo)
        self.write_registration("product-reg-other-modules-postgres.yaml", registration(
            uid="01JEXAMP00-MR02", name="Example other module", kind="service_definition",
            repository=OTHER_REPOSITORY, repo_id="222", owner_id="333",
            sdpManifest={"mode": "git", "path": "modules/postgres/.draft"},
            handover={"uids": [POSTGRES_UID]},
        ))
        return other_repo

    def assert_second_handover_refused(self, other_repo: Path) -> None:
        refused = self.receive(
            self.pack_module(repository=OTHER_REPOSITORY, repo=other_repo),
            repository_id="222", repository_owner_id="333",
        )
        self.assertEqual(refused.status, "rejected", refused.message)
        self.assertIn('owned by registration "Example database module"', refused.message)
        other_cache = self.table / ".draft/external_sdps/example__other-modules/modules__postgres/definition.yaml"
        self.assertFalse(other_cache.is_file())

    def test_second_registration_with_handover_is_refused_before_first_sync(self) -> None:
        other_repo = self.write_second_handover()
        duplicate = run_validate(self.table)
        self.assertIn(f"handover uid {POSTGRES_UID} is already listed", duplicate.stdout)
        self.assert_second_handover_refused(other_repo)
        self.assertFalse(self.cache().exists())
        self.assertTrue(self.central_path.is_file())

    def test_second_registration_with_handover_is_refused_after_first_sync(self) -> None:
        self.assertEqual(self.receive(self.pack_module()).status, "accepted")
        other_repo = self.write_second_handover()
        self.assert_second_handover_refused(other_repo)
        self.assertTrue((self.cache() / "definition.yaml").is_file())

    def test_second_registration_with_handover_is_refused_after_handover_is_dropped(self) -> None:
        self.assertEqual(self.receive(self.pack_module()).status, "accepted")
        registration_path = self.table / "catalog/engineering/product-registrations/product-reg-infra-modules-postgres.yaml"
        data = yaml.safe_load(registration_path.read_text(encoding="utf-8"))
        data.pop("handover")
        registration_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        other_repo = self.write_second_handover()
        held = run_validate(self.table)
        self.assertIn(
            f'handover uid {POSTGRES_UID} is owned by registration "Example database module"',
            held.stdout,
        )
        self.assert_second_handover_refused(other_repo)
        self.assertTrue((self.cache() / "definition.yaml").is_file())

    def test_second_module_in_the_same_repository_cannot_claim_the_handover_uid(self) -> None:
        self.write_module("modules/replica/.draft/definition.yaml", self.definition)
        self.write_registration("product-reg-infra-modules-replica.yaml", registration(
            uid="01JEXAMP00-MR05", name="Example replica module", kind="service_definition",
            sdpManifest={"mode": "git", "path": "modules/replica/.draft"},
            handover={"uids": [POSTGRES_UID]},
        ))
        refused = self.receive(self.pack_module("modules/replica/.draft"))
        self.assertEqual(refused.status, "rejected", refused.message)
        self.assertIn('owned by registration "Example database module"', refused.message)
        self.assertFalse(self.cache("modules__replica").exists())

    def test_uid_mismatch_and_cached_mismatch_are_refused(self) -> None:
        wrong = dict(self.definition)
        wrong["uid"] = "01JEXAMP00-PG99"
        self.write_module("modules/postgres/.draft/definition.yaml", wrong)
        refused = self.receive(self.pack_module())
        self.assertIn(
            f"uid 01JEXAMP00-PG99 does not match the handover uid {POSTGRES_UID} of registration \"Example database module\"",
            refused.message,
        )
        self.write_module("modules/postgres/.draft/definition.yaml", self.definition)
        self.assertEqual(self.receive(self.pack_module()).status, "accepted")
        self.write_registration("product-reg-infra-modules-postgres.yaml", registration(
            uid="01JEXAMP00-MR01", name="Example database module", kind="service_definition",
            sdpManifest={"mode": "git", "path": "modules/postgres/.draft"},
            handover={"uids": ["01JEXAMP00-NS01"]},
        ))
        result = run_validate(self.table)
        self.assertIn(
            f"handover uid 01JEXAMP00-NS01 does not match the uid {POSTGRES_UID} already synced by this registration",
            result.stdout,
        )

    def test_invalid_handover_records_fail_validation(self) -> None:
        self.write_registration("product-reg-infra-modules-postgres.yaml", registration(
            uid="01JEXAMP00-MR01", name="Example database module", kind="service_definition",
            sdpManifest={"mode": "git", "path": "modules/postgres/.draft"},
            handover={"uids": ["01JEXAMP00-ZZ99"]},
        ))
        missing = run_validate(self.table)
        self.assertIn("handover uid 01JEXAMP00-ZZ99 is not in the central catalog", missing.stdout)

        self.write_registration("dup.yaml", registration(
            uid="01JEXAMP00-MR03", name="Duplicate handover", kind="service_definition",
            sdpManifest={"mode": "git", "path": "modules/other/.draft"},
            handover={"uids": [POSTGRES_UID]},
        ))
        self.write_registration("product-reg-infra-modules-postgres.yaml", registration(
            uid="01JEXAMP00-MR01", name="Example database module", kind="service_definition",
            sdpManifest={"mode": "git", "path": "modules/postgres/.draft"},
            handover={"uids": [POSTGRES_UID]},
        ))
        duplicate = run_validate(self.table)
        self.assertIn(f"handover uid {POSTGRES_UID} is already listed", duplicate.stdout)

        self.write_registration("product-reg-orders.yaml", registration(
            uid="01JEXAMP00-PR01", name="Orders",
            handover={"uids": [POSTGRES_UID]},
        ))
        product = run_validate(self.table)
        self.assertIn("handover is allowed only on kind service_definition or reference_architecture", product.stdout)

    def test_delete_before_sync_keeps_central_and_handover(self) -> None:
        deleted = self.receive(self.pack_module(action="delete"))
        self.assertEqual(deleted.status, "accepted", deleted.message)
        self.assertFalse(self.cache().exists())
        result = run_validate(self.table)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        impact = run_impact(self.table, POSTGRES_UID)
        self.assertEqual(impact.returncode, 0, impact.stdout + impact.stderr)

    def test_explicit_delete_after_sync_does_not_restore_central(self) -> None:
        self.assertEqual(self.receive(self.pack_module()).status, "accepted")
        (self.repo / "modules/postgres/.draft/definition.yaml").unlink()
        payload = self.pack_module(action="delete")
        baseline = self.gate_baseline(payload)
        deleted = self.receive(payload)
        self.assertEqual(deleted.status, "accepted", deleted.message)
        gated = self.gate_check(deleted, baseline)
        self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)
        self.assertTrue(self.central_path.is_file())
        self.assertFalse((self.cache() / "definition.yaml").exists())
        notes = self.table / f"catalog/{POSTGRES_UID}-notes.yaml"
        notes.write_text("schemaVersion: '1.0'\ntype: system\nname: Notes beside the removed uid\n", encoding="utf-8")
        result = run_validate(self.table)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            f'{POSTGRES_UID} was removed by its owning registration "Example database module"',
            result.stdout,
        )
        self.assertIn(f"catalog/{POSTGRES_UID}-notes.yaml", result.stdout)
        self.assertNotIn(
            f'catalog/{POSTGRES_UID}-notes.yaml: {POSTGRES_UID} was removed by its owning registration',
            result.stdout,
        )
        notes.unlink()
        impact = run_impact(self.table, POSTGRES_UID)
        self.assertEqual(impact.returncode, 1)
        self.assertIn(
            f'ERROR {POSTGRES_UID} was removed by its owning registration "Example database module"',
            impact.stderr,
        )
        objects = browser_payload(self.table, self.root / "gone")["objects"]
        self.assertFalse(any(item["uid"] == POSTGRES_UID for item in objects))

        registration_path = self.table / "catalog/engineering/product-registrations/product-reg-infra-modules-postgres.yaml"
        data = yaml.safe_load(registration_path.read_text(encoding="utf-8"))
        data.pop("handover")
        registration_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        still_gone = run_impact(self.table, POSTGRES_UID)
        self.assertEqual(still_gone.returncode, 1)
        objects = browser_payload(self.table, self.root / "still-gone")["objects"]
        self.assertFalse(any(item["uid"] == POSTGRES_UID for item in objects))
        drift = subprocess.run(
            [sys.executable, str(TEAM_CI), "handover-drift", "--workspace", str(self.table)],
            capture_output=True, text=True, cwd=str(ROOT),
        )
        self.assertEqual(drift.returncode, 0, drift.stderr)
        self.assertNotIn("DRIFT", drift.stdout)

    def test_removing_handover_after_sync_keeps_the_synced_copy(self) -> None:
        self.assertEqual(self.receive(self.pack_module()).status, "accepted")
        registration_path = self.table / "catalog/engineering/product-registrations/product-reg-infra-modules-postgres.yaml"
        data = yaml.safe_load(registration_path.read_text(encoding="utf-8"))
        data.pop("handover")
        registration_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        refused = self.receive(self.pack_module())
        self.assertIn("already owned by the central catalog", refused.message)
        self.assertTrue((self.cache() / "definition.yaml").is_file())
        kept = run_validate(self.table)
        self.assertEqual(kept.returncode, 0, kept.stdout + kept.stderr)
        self.assertNotIn("is owned by registration", kept.stdout)
        impact = run_impact(self.table, POSTGRES_UID)
        self.assertEqual(impact.returncode, 0, impact.stdout + impact.stderr)

    def test_deleting_the_registration_restores_the_central_file(self) -> None:
        self.assertEqual(self.receive(self.pack_module()).status, "accepted")
        (self.table / "catalog/engineering/product-registrations/product-reg-infra-modules-postgres.yaml").unlink()
        result = run_validate(self.table)
        self.assertIn("WARNING orphaned module cache", result.stdout)
        impact = run_impact(self.table, POSTGRES_UID)
        self.assertEqual(impact.returncode, 0, impact.stdout + impact.stderr)
        page = next(item for item in browser_payload(self.table, self.root / "restored")["objects"] if item["uid"] == POSTGRES_UID)
        self.assertTrue(page)

    def test_moving_handover_to_another_module_keeps_products_resolving(self) -> None:
        self.assertEqual(self.receive(self.pack_module()).status, "accepted")
        (self.table / "catalog/engineering/product-registrations/product-reg-infra-modules-postgres.yaml").unlink()
        mid = run_impact(self.table, POSTGRES_UID)
        self.assertEqual(mid.returncode, 0, mid.stdout + mid.stderr)
        other_repo = self.root / "other"
        self.write_module("modules/postgres/.draft/definition.yaml", self.definition, repo=other_repo)
        self.write_registration("product-reg-other-modules-postgres.yaml", registration(
            uid="01JEXAMP00-MR02", name="Example other module", kind="service_definition",
            repository=OTHER_REPOSITORY, repo_id="222", owner_id="333",
            sdpManifest={"mode": "git", "path": "modules/postgres/.draft"},
            handover={"uids": [POSTGRES_UID]},
        ))
        moved = self.receive(
            self.pack_module(repository=OTHER_REPOSITORY, repo=other_repo),
            repository_id="222", repository_owner_id="333",
        )
        self.assertEqual(moved.status, "accepted", moved.message)
        after = run_impact(self.table, POSTGRES_UID)
        self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
        self.assertIn("example/orders", after.stdout)

    def git(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", *args], check=True, cwd=self.table, capture_output=True, text=True)

    def init_table_git(self) -> str:
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "commit.gpgsign", "false")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "handover baseline")
        return self.git("rev-parse", "HEAD").stdout.strip()

    def drift(self, base: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(TEAM_CI), "handover-drift", "--workspace", str(self.table), "--base", base],
            capture_output=True, text=True, cwd=str(ROOT),
        )

    def test_central_edit_or_delete_is_drift_rename_is_not(self) -> None:
        changed = dict(self.definition)
        changed["description"] = "Owner published a differing first copy"
        self.write_module("modules/postgres/.draft/definition.yaml", changed)
        self.assertEqual(self.receive(self.pack_module()).status, "accepted")
        base = self.init_table_git()

        clean = self.drift(base)
        self.assertEqual(clean.returncode, 0, clean.stderr)
        self.assertNotIn("DRIFT", clean.stdout)

        cached = yaml.safe_load((self.cache() / "definition.yaml").read_text(encoding="utf-8"))
        cached["description"] = "Later module-only sync"
        (self.cache() / "definition.yaml").write_text(yaml.safe_dump(cached, sort_keys=False), encoding="utf-8")
        sync_only = self.drift(base)
        self.assertEqual(sync_only.returncode, 0, sync_only.stderr)
        self.assertNotIn("DRIFT", sync_only.stdout)
        (self.cache() / "definition.yaml").write_text(yaml.safe_dump(changed, sort_keys=False), encoding="utf-8")

        edited = dict(self.definition)
        edited["description"] = "Central edit after handover"
        self.central_path.write_text(yaml.safe_dump(edited, sort_keys=False), encoding="utf-8")
        drifted = self.drift(base)
        self.assertEqual(drifted.returncode, 0, drifted.stderr)
        self.assertIn(
            f"DRIFT {POSTGRES_UID} central copy differs from the copy synced by Example database module",
            drifted.stdout,
        )
        still_valid = run_validate(self.table)
        self.assertEqual(still_valid.returncode, 0, still_valid.stdout + still_valid.stderr)

        renamed = self.central_path.with_name("data-store-service-postgresql-database-moved.yaml")
        self.central_path.write_text(yaml.safe_dump(changed, sort_keys=False), encoding="utf-8")
        self.central_path.rename(renamed)
        moved = self.drift(base)
        self.assertEqual(moved.returncode, 0)
        self.assertNotIn("DRIFT", moved.stdout)

        renamed.unlink()
        deleted = self.drift(base)
        self.assertEqual(deleted.returncode, 0, deleted.stderr)
        self.assertIn("DRIFT", deleted.stdout)
        after_delete = run_validate(self.table)
        self.assertEqual(after_delete.returncode, 0, after_delete.stdout + after_delete.stderr)

        missing = self.drift("0" * 40)
        self.assertEqual(missing.returncode, 0, missing.stderr)
        self.assertNotIn("DRIFT", missing.stdout)
        self.assertIn("cannot read --base", missing.stderr)

        empty = subprocess.run(
            [sys.executable, str(TEAM_CI), "handover-drift", "--workspace", str(self.table)],
            capture_output=True, text=True, cwd=str(ROOT),
        )
        self.assertEqual(empty.returncode, 0, empty.stderr)
        self.assertNotIn("DRIFT", empty.stdout)
        self.assertIn("handover-drift skipped: --base is empty", empty.stderr)

        self.central_path.write_text(yaml.safe_dump(changed, sort_keys=False), encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "restore central copy")
        self.git("commit", "--allow-empty", "-q", "-m", "later dispatch commit")
        parent = self.drift("HEAD~1")
        self.assertEqual(parent.returncode, 0, parent.stderr)
        self.assertNotIn("DRIFT", parent.stdout)

    def test_reference_architecture_handover_keeps_uid(self) -> None:
        ra_path = self.table / "catalog/governance/reference-architectures/ra-example-edge.yaml"
        architecture = yaml.safe_load(ra_path.read_text(encoding="utf-8"))
        self.write_module("architectures/edge/.draft/reference-architecture.yaml", architecture)
        self.write_registration("product-reg-infra-modules-edge.yaml", registration(
            uid="01JEXAMP00-MR04", name="Example edge architecture", kind="reference_architecture",
            sdpManifest={"mode": "git", "path": "architectures/edge/.draft"},
            handover={"uids": [RA_UID]},
        ))
        follower_path = self.table / ".draft/external_sdps/example__storefront/sdp.yaml"
        follower = yaml.safe_load(follower_path.read_text(encoding="utf-8"))
        follower["followsReferenceArchitecture"] = RA_UID
        follower_path.write_text(yaml.safe_dump(follower, sort_keys=False), encoding="utf-8")
        before = run_validate(self.table)
        self.assertEqual(before.returncode, 0, before.stdout + before.stderr)
        synced = self.receive(self.pack_module("architectures/edge/.draft", kind="reference_architecture"))
        self.assertEqual(synced.status, "accepted", synced.message)
        self.assertTrue(ra_path.is_file())
        after = run_validate(self.table)
        self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
        found = next(item for item in browser_payload(self.table, self.root / "ra")["objects"] if item["uid"] == RA_UID)
        self.assertEqual(found["type"], "reference_architecture")
        followed = yaml.safe_load(follower_path.read_text(encoding="utf-8"))
        self.assertEqual(followed["followsReferenceArchitecture"], RA_UID)
        loaded = next(item for item in browser_payload(self.table, self.root / "follower")["objects"] if item["uid"] == "01JEXAMP00-SD03")
        self.assertEqual(loaded.get("followsReferenceArchitecture"), RA_UID)

    def test_suspended_registration_keeps_the_effective_copy(self) -> None:
        before = run_impact(self.table, POSTGRES_UID).stdout
        self.write_registration("product-reg-infra-modules-postgres.yaml", registration(
            uid="01JEXAMP00-MR01", name="Example database module", kind="service_definition",
            status="suspended",
            sdpManifest={"mode": "git", "path": "modules/postgres/.draft"},
            handover={"uids": [POSTGRES_UID]},
        ))
        suspended_before = run_impact(self.table, POSTGRES_UID)
        self.assertEqual(suspended_before.stdout, before)
        self.write_registration("product-reg-infra-modules-postgres.yaml", registration(
            uid="01JEXAMP00-MR01", name="Example database module", kind="service_definition",
            sdpManifest={"mode": "git", "path": "modules/postgres/.draft"},
            handover={"uids": [POSTGRES_UID]},
        ))
        self.assertEqual(self.receive(self.pack_module()).status, "accepted")
        self.write_registration("product-reg-infra-modules-postgres.yaml", registration(
            uid="01JEXAMP00-MR01", name="Example database module", kind="service_definition",
            status="suspended",
            sdpManifest={"mode": "git", "path": "modules/postgres/.draft"},
            handover={"uids": [POSTGRES_UID]},
        ))
        after = run_impact(self.table, POSTGRES_UID)
        self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
        self.assertIn("example/orders", after.stdout)

    def test_unmerged_handover_sync_keeps_ownership_on_the_next_receive(self) -> None:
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
            '    head=""\n'
            '    while [ "$#" -gt 0 ]; do\n'
            '      if [ "$1" = "--head" ]; then head="$2"; fi\n'
            '      shift\n'
            '    done\n'
            '    if [ -n "$head" ] && git rev-parse --verify --quiet "refs/remotes/origin/$head" >/dev/null; then\n'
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

        first = self.receive(self.pack_module())
        self.assertEqual(first.status, "accepted", first.message)
        published = sdp_sync.publish(first.as_json(), "main", sdp_sync.subprocess_runner(self.table), workspace=self.table)
        self.assertEqual(published["status"], "published", published)
        subprocess.run(["git", "checkout", "-q", "main"], check=True, cwd=self.table)
        subprocess.run(["git", "reset", "--hard", "HEAD"], check=True, cwd=self.table)
        self.assertFalse(self.cache().exists())
        self.assertTrue(self.central_path.is_file())

        changed = dict(self.definition)
        changed["description"] = "Later unmerged handover sync"
        self.write_module("modules/postgres/.draft/definition.yaml", changed)
        later = self.receive(self.pack_module())
        self.assertEqual(later.status, "accepted", later.message)
        self.assertFalse(any("HANDOVER" in item for item in later.warnings))
        self.assertTrue((self.cache() / "definition.yaml").is_file())

        subprocess.run(["git", "checkout", "-q", "main"], check=True, cwd=self.table)
        subprocess.run(["git", "reset", "--hard", "HEAD"], check=True, cwd=self.table)
        subprocess.run(["git", "clean", "-fd"], check=True, cwd=self.table)
        self.assertFalse(self.cache().exists())
        other_repo = self.root / "other"
        self.write_module("modules/postgres/.draft/definition.yaml", self.definition, repo=other_repo)
        self.write_registration("product-reg-other-modules-postgres.yaml", registration(
            uid="01JEXAMP00-MR02", name="Example other module", kind="service_definition",
            repository=OTHER_REPOSITORY, repo_id="222", owner_id="333",
            sdpManifest={"mode": "git", "path": "modules/postgres/.draft"},
        ))
        refused = self.receive(
            self.pack_module(repository=OTHER_REPOSITORY, repo=other_repo),
            repository_id="222", repository_owner_id="333",
        )
        self.assertEqual(refused.status, "rejected")
        self.assertIn('owned by registration "Example database module"', refused.message)

        subprocess.run(["git", "checkout", "-q", "main"], check=True, cwd=self.table)
        subprocess.run(["git", "reset", "--hard", "HEAD"], check=True, cwd=self.table)
        subprocess.run(["git", "clean", "-fd"], check=True, cwd=self.table)
        (self.repo / "modules/postgres/.draft/definition.yaml").unlink()
        deleted = self.receive(self.pack_module(action="delete"))
        self.assertEqual(deleted.status, "accepted", deleted.message)
        self.assertTrue((self.cache() / "removed").is_file())
        self.assertFalse((self.cache() / "definition.yaml").exists())


if __name__ == "__main__":
    unittest.main()
