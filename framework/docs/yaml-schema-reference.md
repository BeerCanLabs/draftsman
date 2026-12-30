---
type: documentation
title: "YAML Schema Reference"
description: "This page is the quickest way to understand how to build a valid YAML object in"
tags:
  - draft
  - documentation
  - yaml_schema_reference
timestamp: 2026-06-12T21:06:02-07:00
---
# YAML Schema Reference

This page is the quickest way to understand how to build a valid YAML object in
DRAFT.

The framework uses two sources of truth for YAML validation:

- `framework/schemas/` for the authoritative object contract of every
  first-class type
- `framework/tools/validate.py` for executable relationship, capability, and
  RequirementGroup checks

## Object Families

| Object type | Folder | Schema source | Notes |
|---|---|---|---|
| TechnologyComponent | `catalog/shared-services/technology-components/` | [technology-component.schema.yaml](../schemas/technology-component.schema.yaml) | A technology component: discrete vendor product with vendor facts, capability references, and optional configuration-level network bindings. It is not a service definition. Company adoption lives on capability implementation mappings, not top-level lifecycle status. |
| Host | `catalog/shared-services/hosts/` | [host.schema.yaml](../schemas/host.schema.yaml) | A service definition for an operational platform built from an operating system, compute platform, and required host capabilities. The folder name `shared-services` is an alias. |
| RuntimeService | `catalog/shared-services/runtime-services/` | [runtime-service.schema.yaml](../schemas/runtime-service.schema.yaml) | A service definition for reusable runtime behavior such as web, app, cache, worker, messaging, or serverless runtime. |
| DataStoreService | `catalog/shared-services/data-store-services/` | [data-store-service.schema.yaml](../schemas/data-store-service.schema.yaml) | A service definition for durable data behavior such as database, file, object, search, analytics, or storage. |
| NetworkService | `catalog/shared-services/network-services/` | [network-service.schema.yaml](../schemas/network-service.schema.yaml) | A service definition for network or traffic-control behavior such as routing, switching, segmentation, DNS, WAN transport, load balancing, ingress, WAF, firewalling, proxying, traffic inspection, or AI/LLM gateway routing. Optional `modelRouting` applies when the service carries the AI Gateway capability. |
| AI Gateway (deprecated) | existing catalog paths | [ai-gateway.schema.yaml](../schemas/ai-gateway.schema.yaml) | Deprecated. Existing `ai_gateway` objects still load and validate. New AI gateways are NetworkService objects with the AI Gateway capability. Optional `draft migrate --ai-gateway` keeps uid, path, and file name. |
| ReferenceArchitecture | `catalog/governance/reference-architectures/` | [reference-architecture.schema.yaml](../schemas/reference-architecture.schema.yaml) | Reusable deployment pattern that SoftwareDeploymentPatterns can follow. It is not a service definition. |
| SoftwareDeploymentPattern | `catalog/engineering/software-deployment-patterns/` | [software-deployment-pattern.schema.yaml](../schemas/software-deployment-pattern.schema.yaml) | Intended product deployment architecture with service groups, deployable object references, business context, and topology metadata. |
| ProductComponent | `catalog/engineering/product-components/` | [product-component.schema.yaml](../schemas/product-component.schema.yaml) | First-party runtime behavior used inside a SoftwareDeploymentPattern, including interfaces, environment configuration, `runtimeSpec` ports, and simple runtime dependencies when needed. |
| DecisionRecord | `catalog/governance/decision-records/` | [decision-record.schema.yaml](../schemas/decision-record.schema.yaml) | Risk, decision, mitigation, or follow-up record. |
| DraftingSession | `catalog/governance/sessions/` | [drafting-session.schema.yaml](../schemas/drafting-session.schema.yaml) | Incomplete authoring state, generated objects, assumptions, and unresolved questions. |
| Capability | `configurations/capabilities/` | [capability.schema.yaml](../schemas/capability.schema.yaml) | First-class capability with a definition owner, optional company owner, and company-approved TechnologyComponent implementations. |
| RequirementGroup | `configurations/requirement-groups/` | [requirement-group.schema.yaml](../schemas/requirement-group.schema.yaml) | Unified authoring and validation requirements, including always-on definition requirements and workspace-activated compliance requirements. |
| Domain | `configurations/domains/` | [domain.schema.yaml](../schemas/domain.schema.yaml) | Deprecated. Existing domain objects still load with a warning. New catalogs put the domain on each capability as `domainLabel`. |
| ObjectPatch | `configurations/object-patches/` | [object-patch.schema.yaml](../schemas/object-patch.schema.yaml) | Workspace overlay that deep-merges selected fields into a base framework object. |

PaaS, SaaS, appliance, and self-managed are `deliveryModel` values on RuntimeService, DataStoreService, and NetworkService objects. They are not
separate object types.

## Relationships

A `relationship` object (`catalog/relationships/`) carries `source`, `target`,
`targetListener`, `label`, `technology` and `direction`. `flow` defaults to
`outbound`; `flow: inbound`, `flow: bidirectional` and free-text `externalTarget`
are deprecated but still accepted (see Deprecated Relationship Fields in the
Draftsman docs). Its `targetListener` is the only
reference a relationship needs to name the endpoint it calls. The optional
`targetInterface` is deprecated but still accepted: the validator no longer
requires it or checks it against the target's `interfaces`. The
protocol-family warning compares `technology` with the `targetListener`'s
protocol, and falls back to the named interface's protocol only when no
`targetListener` is set. Derived inline
dependencies use their `interface` string instead. Ports are not recorded on
relationships: the Deployment view resolves them from the target's `runtimeSpec.ports`
and from `listeners` that the infrastructure team records on definitions. See
[software-deployment-patterns.md](software-deployment-patterns.md).

## Requirement And Capability Flow

When a requirement names `relatedCapability`, resolve:

1. RequirementGroup requirement
2. `relatedCapability`
3. capability object
4. company capability `owner`
5. capability `implementations`
6. recommended TechnologyComponent or configuration

Workspace-mode RequirementGroups are activated in `.draft/workspace.yaml` under
`requirements.activeRequirementGroups`.

## Practical Rule

If you are unsure how to build a YAML object correctly:

1. Open the relevant guide in `framework/docs/`.
2. Open the matching file in `framework/schemas/`.
3. Resolve applicable RequirementGroups and capabilities.
4. Run `python3 framework/tools/validate.py`.
