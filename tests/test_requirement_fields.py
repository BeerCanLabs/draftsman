"""Every requirement field key must name a field the target schema can hold."""

from __future__ import annotations

import copy
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS = REPO_ROOT / "framework" / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import validate  # noqa: E402
from draft_table.repo import ensure_workspace_layout  # noqa: E402
from draft_table.validation import validate_workspace  # noqa: E402

SCHEMA_ROOT = REPO_ROOT / "framework" / "schemas"
REQUIREMENT_GROUP_ROOT = REPO_ROOT / "framework" / "configurations" / "requirement-groups"
SDP_SCHEMA_PATH = SCHEMA_ROOT / "software-deployment-pattern.schema.yaml"
VALIDATE_PATH = TOOLS / "validate.py"

# Named exceptions: these pairs are reported as NOTE and do not fail the sweep.
SDP_DEPLOYMENT_TARGETS = ("software_deployment_pattern", "deploymentTargets")
LEGACY_AI_GATEWAY_MODEL_ROUTING = ("ai_gateway", "modelRouting")
AI_GATEWAY_GROUP_UID = "01KTWS3D6T-NB0E"

NOTE_SDP = (
    "software_deployment_pattern.deploymentTargets is handled by the validator and accepted"
)
NOTE_AI_GATEWAY = (
    "ai_gateway.modelRouting is the legacy AI gateway gap "
    "(Demo 1 declares modelRouting on network_service)"
)

V1281_GAPS = (
    ("host", "computeType"),
    ("product_component", "runtimeRequirement"),
    ("runtime_service", "complianceCerts"),
    ("data_store_service", "complianceCerts"),
    ("network_service", "complianceCerts"),
)

NEW_OPTIONAL_FIELDS = {
    "host": {"computeType": "str"},
    "product_component": {"runtimeRequirement": "str"},
    "runtime_service": {"complianceCerts": "list"},
    "data_store_service": {"complianceCerts": "list"},
    "network_service": {"complianceCerts": "list"},
}


def load_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise AssertionError(f"{path} must contain a YAML mapping")
    return data


def load_schemas(schema_root: Path = SCHEMA_ROOT) -> dict[str, dict[str, Any]]:
    schemas: dict[str, dict[str, Any]] = {}
    for path in sorted(schema_root.glob("*.yaml")):
        schema = load_yaml(path)
        object_type = schema.get("type")
        if object_type:
            schemas[str(object_type)] = schema
    return schemas


def load_requirement_groups(
    group_root: Path = REQUIREMENT_GROUP_ROOT,
) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    for path in sorted(group_root.glob("*.yaml")):
        group = load_yaml(path)
        group["_path"] = path
        groups.append(group)
    return groups


def declared_field_names(schema: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for key in ("requiredFields", "optionalFields"):
        values = schema.get(key) or []
        if isinstance(values, list):
            names.update(str(item) for item in values)
    return names


def notes_field_names(schema: dict[str, Any]) -> set[str]:
    notes = schema.get("notes")
    if not isinstance(notes, dict):
        return set()
    return declared_field_names(notes)


def child_schema(
    schema: dict[str, Any], root: dict[str, Any], field: str
) -> dict[str, Any] | None:
    dict_name = (schema.get("dictSubSchemas") or {}).get(field)
    collection_name = (schema.get("collectionSchemas") or {}).get(field)
    child_name = dict_name or collection_name
    if not child_name:
        if field == "notes" and isinstance(schema.get("notes"), dict):
            return schema["notes"]
        if field == "notes" and isinstance(root.get("notes"), dict):
            return root["notes"]
        return None
    child = schema.get(child_name) or root.get(child_name)
    return child if isinstance(child, dict) else None


def schema_declares_field(schema: dict[str, Any], key: str) -> bool:
    """True when the schema can hold the requirement field key.

    Dotted keys walk nested dict/list schemas. A nested key under a declared
    dict with no nested schema (for example owner.team) is accepted. Software
    deployment pattern requirement keys that live under notes are accepted when
    notes declares them.
    """
    if not key:
        return False
    path = key.replace("[].", ".")
    parts = [part for part in path.split(".") if part]
    if not parts:
        return False

    current: dict[str, Any] = schema
    root = schema
    for index, part in enumerate(parts):
        declared = declared_field_names(current)
        if part not in declared:
            if index == 0 and part in notes_field_names(root):
                return True
            return False
        if index == len(parts) - 1:
            return True
        nested = child_schema(current, root, part)
        if nested is not None:
            current = nested
            continue
        field_type = (current.get("fieldTypes") or {}).get(part)
        # Untyped or dict parents can hold nested keys such as owner.team.
        return field_type in {None, "dict", "list"}
    return True


def requirement_target_types(
    group: dict[str, Any], requirement: dict[str, Any]
) -> list[str]:
    scoped = requirement.get("appliesTo")
    if isinstance(scoped, list) and scoped:
        return [str(item) for item in scoped]
    applies = group.get("appliesTo") or []
    if isinstance(applies, list):
        return [str(item) for item in applies]
    return []


def collect_requirement_field_keys(
    groups: list[dict[str, Any]],
) -> list[tuple[str, str, str, str]]:
    """Return (group_uid, group_name, object_type, field_key) for every field mechanism."""
    collected: list[tuple[str, str, str, str]] = []
    for group in groups:
        group_uid = str(group.get("uid") or "")
        group_name = str(group.get("name") or group_uid)
        for requirement in group.get("requirements") or []:
            if not isinstance(requirement, dict):
                continue
            for mechanism in requirement.get("canBeSatisfiedBy") or []:
                if not isinstance(mechanism, dict) or mechanism.get("mechanism") != "field":
                    continue
                key = mechanism.get("key")
                if not key:
                    continue
                for object_type in requirement_target_types(group, requirement):
                    collected.append((group_uid, group_name, object_type, str(key)))
    return collected


def is_named_exception(group_uid: str, object_type: str, key: str) -> str | None:
    if (object_type, key) == SDP_DEPLOYMENT_TARGETS:
        return NOTE_SDP
    if (
        (object_type, key) == LEGACY_AI_GATEWAY_MODEL_ROUTING
        and group_uid == AI_GATEWAY_GROUP_UID
    ):
        return NOTE_AI_GATEWAY
    return None


def sweep_requirement_fields(
    schemas: dict[str, dict[str, Any]],
    groups: list[dict[str, Any]],
) -> tuple[list[str], list[str]]:
    failures: list[str] = []
    notes: list[str] = []
    seen_notes: set[str] = set()
    for group_uid, group_name, object_type, key in collect_requirement_field_keys(groups):
        exception_note = is_named_exception(group_uid, object_type, key)
        schema = schemas.get(object_type)
        declared = bool(schema) and schema_declares_field(schema, key)
        if declared:
            continue
        if exception_note:
            if exception_note not in seen_notes:
                notes.append(exception_note)
                seen_notes.add(exception_note)
            continue
        failures.append(
            f"{object_type}.{key}: requirement names a field the {object_type} "
            f"schema does not declare ({group_name})"
        )
    return failures, notes


def strip_v1281_fields(schemas: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    stripped = copy.deepcopy(schemas)
    for object_type, fields in NEW_OPTIONAL_FIELDS.items():
        schema = stripped[object_type]
        optional = list(schema.get("optionalFields") or [])
        schema["optionalFields"] = [field for field in optional if field not in fields]
        field_types = dict(schema.get("fieldTypes") or {})
        for field in fields:
            field_types.pop(field, None)
        schema["fieldTypes"] = field_types
    return stripped


def write_workspace_object(workspace: Path, relative: str, body: str) -> Path:
    path = workspace / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(body).strip() + "\n", encoding="utf-8")
    return path


class RequirementFieldSweepTests(unittest.TestCase):
    def test_every_requirement_field_key_is_declared_in_its_target_schema(self) -> None:
        failures, notes = sweep_requirement_fields(load_schemas(), load_requirement_groups())
        for note in notes:
            print(f"NOTE    {note}")
        if not failures:
            print("PASSED  every requirement field key is declared in its target schema")
        self.assertEqual(failures, [], "\n".join(failures))
        self.assertIn(NOTE_SDP, notes)
        self.assertIn(NOTE_AI_GATEWAY, notes)

    def test_v1281_schemas_fail_on_the_known_missing_fields(self) -> None:
        failures, _notes = sweep_requirement_fields(
            strip_v1281_fields(load_schemas()),
            load_requirement_groups(),
        )
        joined = "\n".join(failures)
        self.assertTrue(failures, "v1.28.1 schemas should fail the requirement-field sweep")
        for object_type, key in V1281_GAPS:
            self.assertTrue(
                any(item.startswith(f"{object_type}.{key}:") for item in failures),
                f"expected v1.28.1 gap {object_type}.{key} in:\n{joined}",
            )
        saas_or_appliance = [
            item
            for item in failures
            if ".complianceCerts:" in item
            and ("SaaS Delivery" in item or "Appliance Delivery" in item)
        ]
        self.assertGreaterEqual(len(saas_or_appliance), 6)

    def test_sdp_deployment_targets_is_the_named_schema_exception(self) -> None:
        schema = load_yaml(SDP_SCHEMA_PATH)
        self.assertFalse(schema_declares_field(schema, "deploymentTargets"))
        source = VALIDATE_PATH.read_text(encoding="utf-8")
        self.assertIn('sdp_requirement_satisfied(obj, "deploymentTargets"', source)
        self.assertIn("Declare deploymentTargets on the SDP", source)
        failures, notes = sweep_requirement_fields(load_schemas(), load_requirement_groups())
        self.assertEqual(failures, [])
        self.assertIn(NOTE_SDP, notes)
        self.assertEqual(
            [note for note in notes if "deploymentTargets" in note],
            [NOTE_SDP],
        )

    def test_legacy_ai_gateway_model_routing_is_a_note_before_and_after_demo_1(self) -> None:
        schemas = load_schemas()
        groups = load_requirement_groups()
        failures, notes = sweep_requirement_fields(schemas, groups)
        self.assertEqual(failures, [])
        self.assertIn(NOTE_AI_GATEWAY, notes)
        self.assertFalse(schema_declares_field(schemas["ai_gateway"], "modelRouting"))

        demo1_groups = copy.deepcopy(groups)
        for group in demo1_groups:
            if str(group.get("uid")) == AI_GATEWAY_GROUP_UID:
                applies = list(group.get("appliesTo") or [])
                if "network_service" not in applies:
                    applies.append("network_service")
                group["appliesTo"] = applies
        demo1_schemas = copy.deepcopy(schemas)
        network_schema = demo1_schemas["network_service"]
        optional = list(network_schema.get("optionalFields") or [])
        if "modelRouting" not in optional:
            optional.append("modelRouting")
        network_schema["optionalFields"] = optional

        failures_after, notes_after = sweep_requirement_fields(demo1_schemas, demo1_groups)
        self.assertEqual(failures_after, [])
        self.assertIn(NOTE_AI_GATEWAY, notes_after)

        undeclared_network = copy.deepcopy(demo1_groups)
        schemas_without_routing = copy.deepcopy(schemas)
        network_optional = [
            field
            for field in (schemas_without_routing["network_service"].get("optionalFields") or [])
            if field != "modelRouting"
        ]
        schemas_without_routing["network_service"]["optionalFields"] = network_optional
        failures_missing, _notes = sweep_requirement_fields(schemas_without_routing, undeclared_network)
        self.assertTrue(
            any(item.startswith("network_service.modelRouting:") for item in failures_missing),
            failures_missing,
        )

    def test_sweep_fails_on_any_other_missing_requirement_field(self) -> None:
        groups = copy.deepcopy(load_requirement_groups())
        groups.append(
            {
                "uid": "01KSWEEPGP-GAP1",
                "name": "Synthetic Missing Field Group",
                "appliesTo": ["host"],
                "requirements": [
                    {
                        "id": "missing-field",
                        "canBeSatisfiedBy": [
                            {"mechanism": "field", "key": "notARealHostField"}
                        ],
                    }
                ],
            }
        )
        failures, _notes = sweep_requirement_fields(load_schemas(), groups)
        self.assertTrue(
            any("host.notARealHostField:" in item for item in failures),
            failures,
        )


class RequirementFieldSchemaContractTests(unittest.TestCase):
    def test_new_fields_are_optional_with_the_agreed_types_and_no_enums(self) -> None:
        schemas = load_schemas()
        for object_type, fields in NEW_OPTIONAL_FIELDS.items():
            schema = schemas[object_type]
            optional = set(schema.get("optionalFields") or [])
            required = set(schema.get("requiredFields") or [])
            enums = schema.get("enumFields") or {}
            field_types = schema.get("fieldTypes") or {}
            for field, expected_type in fields.items():
                self.assertIn(field, optional, f"{object_type}.{field} must be optional")
                self.assertNotIn(field, required)
                self.assertEqual(field_types.get(field), expected_type)
                self.assertNotIn(field, enums)
                self.assertNotIn(field, schema.get("enumListFields") or {})

    def test_requirement_keys_for_the_fixed_gaps_are_unchanged(self) -> None:
        groups = {str(group.get("uid")): group for group in load_requirement_groups()}
        host_profile = groups["01KSF4NHSP-HCPX"]
        compute = next(
            req for req in host_profile["requirements"] if req["id"] == "compute-type"
        )
        self.assertTrue(
            any(
                item.get("mechanism") == "field" and item.get("key") == "computeType"
                for item in compute["canBeSatisfiedBy"]
            )
        )
        product = groups["01KRWRRNM7-G642"]
        runtime = next(
            req for req in product["requirements"] if req["id"] == "runtime-requirement"
        )
        self.assertTrue(
            any(
                item.get("mechanism") == "field" and item.get("key") == "runtimeRequirement"
                for item in runtime["canBeSatisfiedBy"]
            )
        )
        saas = groups["01KQQ4Q027-FKRM"]
        saas_certs = next(
            req
            for req in saas["requirements"]
            if req["id"] == "compliance-certifications"
        )
        self.assertTrue(
            any(
                item.get("mechanism") == "field"
                and item.get("key") == "complianceCerts"
                and item.get("allowEmpty") is True
                for item in saas_certs["canBeSatisfiedBy"]
            )
        )
        appliance = groups["01KQQ4Q027-DSDD"]
        appliance_certs = next(
            req for req in appliance["requirements"] if req["id"] == "compliance-posture"
        )
        self.assertTrue(
            any(
                item.get("mechanism") == "field"
                and item.get("key") == "complianceCerts"
                and item.get("allowEmpty") is True
                for item in appliance_certs["canBeSatisfiedBy"]
            )
        )


class RequirementFieldValidationTests(unittest.TestCase):
    def _validate_object(self, relative: str, body: str) -> Any:
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            ensure_workspace_layout(workspace)
            write_workspace_object(workspace, relative, body)
            return validate_workspace(workspace)

    def test_existing_examples_catalog_keeps_validating(self) -> None:
        result = validate_workspace(REPO_ROOT / "examples")
        self.assertTrue(result.ok, result.stdout + result.stderr)
        completed = subprocess.run(
            [
                sys.executable,
                str(VALIDATE_PATH),
                "--workspace",
                str(REPO_ROOT / "examples"),
                "--summary-only",
            ],
            cwd=str(REPO_ROOT),
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_objects_may_omit_the_new_optional_fields(self) -> None:
        host = self._validate_object(
            "catalog/hosts/host-optional-fields.yaml",
            """
            schemaVersion: "1.0"
            uid: 01KCMPTYPE-HST1
            type: host
            name: Optional Field Host
            catalogStatus: incomplete
            lifecycleStatus: candidate
            """,
        )
        self.assertTrue(host.ok, host.stdout + host.stderr)
        component = self._validate_object(
            "catalog/product-components/product-component-optional-fields.yaml",
            """
            schemaVersion: "1.0"
            uid: 01KRNTMREQ-PC01
            type: product_component
            name: Optional Field Component
            repoUrl: https://example.com/org/component
            owner:
              team: platform-engineering
            classification: api-service
            catalogStatus: incomplete
            """,
        )
        self.assertTrue(component.ok, component.stdout + component.stderr)

    def test_declared_values_of_the_agreed_types_validate(self) -> None:
        host = self._validate_object(
            "catalog/hosts/host-compute-type.yaml",
            """
            schemaVersion: "1.0"
            uid: 01KCMPTYPE-HST2
            type: host
            name: Memory Optimized Host
            catalogStatus: incomplete
            lifecycleStatus: candidate
            computeType: memory-optimized
            """,
        )
        self.assertTrue(host.ok, host.stdout + host.stderr)
        component = self._validate_object(
            "catalog/product-components/product-component-runtime.yaml",
            """
            schemaVersion: "1.0"
            uid: 01KRNTMREQ-PC02
            type: product_component
            name: Runtime Component
            repoUrl: https://example.com/org/runtime
            owner:
              team: platform-engineering
            classification: api-service
            catalogStatus: incomplete
            runtimeRequirement: Node 20
            """,
        )
        self.assertTrue(component.ok, component.stdout + component.stderr)
        service = self._validate_object(
            "catalog/runtime-services/runtime-service-certs.yaml",
            """
            schemaVersion: "1.0"
            uid: 01KCERTF1E-RS01
            type: runtime_service
            name: Certified Runtime
            deliveryModel: saas
            vendor: Example Vendor
            productName: Example Runtime
            productVersion: "1"
            catalogStatus: incomplete
            lifecycleStatus: candidate
            complianceCerts:
              - SOC2 Type II
              - ISO27001
            """,
        )
        self.assertTrue(service.ok, service.stdout + service.stderr)

    def test_wrong_types_fail_validation(self) -> None:
        host = self._validate_object(
            "catalog/hosts/host-compute-type-wrong.yaml",
            """
            schemaVersion: "1.0"
            uid: 01KCMPTYPE-HST3
            type: host
            name: Wrong Compute Type Host
            catalogStatus: incomplete
            lifecycleStatus: candidate
            computeType: 12
            """,
        )
        self.assertFalse(host.ok, host.stdout + host.stderr)
        self.assertIn("Change field 'computeType' to type str", host.stdout)

        component = self._validate_object(
            "catalog/product-components/product-component-runtime-wrong.yaml",
            """
            schemaVersion: "1.0"
            uid: 01KRNTMREQ-PC03
            type: product_component
            name: Wrong Runtime Component
            repoUrl: https://example.com/org/runtime
            owner:
              team: platform-engineering
            classification: api-service
            catalogStatus: incomplete
            runtimeRequirement: 20
            """,
        )
        self.assertFalse(component.ok, component.stdout + component.stderr)
        self.assertIn("Change field 'runtimeRequirement' to type str", component.stdout)

        for object_type, folder, uid in (
            ("runtime_service", "runtime-services", "01KCERTF1E-RS02"),
            ("data_store_service", "data-at-rest-services", "01KCERTF1E-DS02"),
            ("network_service", "network-services", "01KCERTF1E-NS02"),
        ):
            result = self._validate_object(
                f"catalog/{folder}/{object_type}-certs-wrong.yaml",
                f"""
                schemaVersion: "1.0"
                uid: {uid}
                type: {object_type}
                name: Wrong Certs {object_type}
                deliveryModel: saas
                vendor: Example Vendor
                productName: Example Product
                productVersion: "1"
                catalogStatus: incomplete
                lifecycleStatus: candidate
                complianceCerts: SOC2 Type II
                """,
            )
            self.assertFalse(result.ok, result.stdout + result.stderr)
            self.assertIn("Change field 'complianceCerts' to type list", result.stdout)

    def test_empty_and_whitespace_strings_pass_schema_but_do_not_satisfy(self) -> None:
        schemas = validate.load_schemas(SCHEMA_ROOT)
        host_schema = validate.select_schema({"type": "host"}, schemas)
        component_schema = validate.select_schema({"type": "product_component"}, schemas)
        self.assertIsNotNone(host_schema)
        self.assertIsNotNone(component_schema)

        for value in ("", "   ", "\t"):
            host_failures: list[str] = []
            validate.validate_schema_section(
                {
                    "schemaVersion": "1.0",
                    "uid": "01KCMPTYPE-HST4",
                    "type": "host",
                    "name": "Empty Compute Host",
                    "catalogStatus": "incomplete",
                    "lifecycleStatus": "candidate",
                    "computeType": value,
                },
                host_schema,
                "host",
                host_failures,
            )
            self.assertEqual(host_failures, [])
            self.assertFalse(
                validate.mechanism_satisfied(
                    {"computeType": value},
                    {"mechanism": "field", "key": "computeType"},
                    {},
                )
            )

            component_failures: list[str] = []
            validate.validate_schema_section(
                {
                    "schemaVersion": "1.0",
                    "uid": "01KRNTMREQ-PC04",
                    "type": "product_component",
                    "name": "Empty Runtime Component",
                    "repoUrl": "https://example.com/org/runtime",
                    "owner": {"team": "platform-engineering"},
                    "classification": "api-service",
                    "catalogStatus": "incomplete",
                    "runtimeRequirement": value,
                },
                component_schema,
                "component",
                component_failures,
            )
            self.assertEqual(component_failures, [])
            self.assertFalse(
                validate.mechanism_satisfied(
                    {"runtimeRequirement": value},
                    {"mechanism": "field", "key": "runtimeRequirement"},
                    {},
                )
            )

        host = self._validate_object(
            "catalog/hosts/host-compute-type-empty.yaml",
            """
            schemaVersion: "1.0"
            uid: 01KCMPTYPE-HST5
            type: host
            name: Empty Compute Host
            catalogStatus: incomplete
            lifecycleStatus: candidate
            computeType: "   "
            """,
        )
        self.assertTrue(host.ok, host.stdout + host.stderr)
        self.assertNotIn("Change field 'computeType'", host.stdout)

    def test_decision_records_still_satisfy_compute_type_and_runtime_requirement(self) -> None:
        catalog = {
            "01KDEC1S0N-CMP1": {
                "uid": "01KDEC1S0N-CMP1",
                "type": "decision_record",
                "status": "accepted",
            },
            "01KDEC1S0N-RNT1": {
                "uid": "01KDEC1S0N-RNT1",
                "type": "decision_record",
                "status": "accepted",
            },
        }
        host = {
            "computeType": "   ",
            "decisionRecords": [{"ref": "01KDEC1S0N-CMP1", "key": "computeType"}],
        }
        component = {
            "runtimeRequirement": "",
            "decisionRecords": [{"ref": "01KDEC1S0N-RNT1", "key": "runtimeRequirement"}],
        }
        self.assertTrue(
            validate.mechanism_satisfied(
                host,
                {"mechanism": "decisionRecord", "key": "computeType"},
                catalog,
            )
        )
        self.assertTrue(
            validate.mechanism_satisfied(
                component,
                {"mechanism": "decisionRecord", "key": "runtimeRequirement"},
                catalog,
            )
        )
        host_requirement = {
            "id": "compute-type",
            "canBeSatisfiedBy": [
                {"mechanism": "decisionRecord", "key": "computeType"},
                {"mechanism": "field", "key": "computeType"},
            ],
            "minimumSatisfactions": 1,
            "validAnswerTypes": ["decisionRecord", "field"],
        }
        component_requirement = {
            "id": "runtime-requirement",
            "canBeSatisfiedBy": [
                {"mechanism": "field", "key": "runtimeRequirement"},
                {"mechanism": "decisionRecord", "key": "runtimeRequirement"},
            ],
            "minimumSatisfactions": 1,
            "validAnswerTypes": ["field", "decisionRecord"],
        }
        host_ok, host_message = validate.validate_requirement(
            host, host_requirement, "01KSF4NHSP-HCPX", catalog
        )
        component_ok, component_message = validate.validate_requirement(
            component, component_requirement, "01KRWRRNM7-G642", catalog
        )
        self.assertTrue(host_ok, host_message)
        self.assertTrue(component_ok, component_message)

    def test_empty_compliance_certs_are_valid_and_satisfy_saas_and_appliance(self) -> None:
        schemas = validate.load_schemas(SCHEMA_ROOT)
        for object_type in ("runtime_service", "data_store_service", "network_service"):
            schema = validate.select_schema({"type": object_type}, schemas)
            failures: list[str] = []
            validate.validate_schema_section(
                {
                    "schemaVersion": "1.0",
                    "uid": "01KCERTF1E-EMP1",
                    "type": object_type,
                    "name": f"Empty certs {object_type}",
                    "deliveryModel": "saas",
                    "vendor": "Example Vendor",
                    "productName": "Example Product",
                    "productVersion": "1",
                    "catalogStatus": "incomplete",
                    "lifecycleStatus": "candidate",
                    "complianceCerts": [],
                },
                schema,
                object_type,
                failures,
            )
            self.assertEqual(failures, [], failures)
            self.assertTrue(
                validate.mechanism_satisfied(
                    {"complianceCerts": []},
                    {
                        "mechanism": "field",
                        "key": "complianceCerts",
                        "allowEmpty": True,
                    },
                    {},
                )
            )

        saas = next(
            group
            for group in load_requirement_groups()
            if str(group.get("uid")) == "01KQQ4Q027-FKRM"
        )
        appliance = next(
            group
            for group in load_requirement_groups()
            if str(group.get("uid")) == "01KQQ4Q027-DSDD"
        )
        saas_req = next(
            req for req in saas["requirements"] if req["id"] == "compliance-certifications"
        )
        appliance_req = next(
            req for req in appliance["requirements"] if req["id"] == "compliance-posture"
        )
        obj = {"name": "Empty certs", "complianceCerts": []}
        saas_ok, saas_message = validate.validate_requirement(
            obj, saas_req, str(saas["uid"]), {}
        )
        appliance_ok, appliance_message = validate.validate_requirement(
            obj, appliance_req, str(appliance["uid"]), {}
        )
        self.assertTrue(saas_ok, saas_message)
        self.assertTrue(appliance_ok, appliance_message)

        result = self._validate_object(
            "catalog/data-at-rest-services/data-store-empty-certs.yaml",
            """
            schemaVersion: "1.0"
            uid: 01KCERTF1E-DS03
            type: data_store_service
            name: Empty Cert Store
            deliveryModel: appliance
            vendor: Example Vendor
            productName: Example Store
            productVersion: "1"
            catalogStatus: incomplete
            lifecycleStatus: candidate
            complianceCerts: []
            """,
        )
        self.assertTrue(result.ok, result.stdout + result.stderr)
        self.assertNotIn("Change field 'complianceCerts'", result.stdout)

    def test_adopter_catalog_without_optional_migrations_still_validates(self) -> None:
        """v1.28.1 catalogs that omit the new fields keep loading and validating."""
        result = validate_workspace(REPO_ROOT / "examples")
        self.assertTrue(result.ok, result.stdout + result.stderr)
        examples_host = (
            REPO_ROOT
            / "examples"
            / "catalog"
            / "shared-services"
            / "hosts"
            / "host-openstack-linux-service-host.yaml"
        )
        host = load_yaml(examples_host)
        self.assertNotIn("computeType", host)


if __name__ == "__main__":
    unittest.main()
