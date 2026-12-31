---
type: documentation
title: "Deployment patterns and setups"
description: "Cloud-neutral deployment patterns, named setups, and definition versions on service definitions."
tags:
  - draft
  - documentation
  - deployment_pattern
timestamp: 2026-12-31T00:00:00-07:00
---
# Deployment patterns and setups

A service definition (`runtime_service`, `data_store_service`, `network_service`,
or `host` with effective `serviceRole: definition`) may carry:

- `deploymentPattern`: the cloud-neutral architectural shape, including logical
  zones, groups of the definition's `internalComponents`, and embedded external
  interactions
- `setups`: named ways the definition can be deployed, each recording the
  requirements that setup satisfies in `requirementImplementations`
- `definitionVersion` and `changelog`: the semantic version of the definition
  itself, which is not the technology release in `productVersion`

The pattern names no concrete host, server, cloud, or environment. `hostKind`
states the kind of runtime (`virtual_machine`, `container`, `managed_service`,
`bare_metal`, or `serverless`). A definition that carries `deploymentPattern` is
exempt only from `runtime-substrate` and the two data-classification
requirements. Availability and failure domain stay required.

`setups` replaces `deploymentConfigurations` on definitions. A leftover
`deploymentConfigurations` list still loads, prints
`WARNING deprecated field deploymentConfigurations on <uid>: use setups`, and is
read as setups without `requirementImplementations`. A definition may not carry
both fields.

Each setup `requirementImplementations` entry uses the existing requirement
model: `requirementGroup`, `requirementId`, `status`, and evidence through
`mechanism`, `key`, `ref`, or `notes`. Requirements come from always-on
RequirementGroups and from workspace groups listed in
`.draft/workspace.yaml`. There is no fixed list of topics.

The definition page in the generated browser shows the base pattern, the
definition's Requirements satisfied table, one panel per setup, and the
changelog. `generate_diagram.py --definition NAME` writes the base pattern and
one diagram per setup.

A product pins a consumed definition with `serviceUses` (`definition`, optional
`version`, optional `setup`). The product page shows `hosted on <definition>`
as a link to the pinned setup, draws that setup's pattern, and lists applicable
requirements as `Met by itself`, `Met by <definition> <version>, <setup>`, or
`Gap`. A placed product component whose `runsOn` names a definition other than
the group substrate is drawn inside that definition's container in the
deployment diagram, with the same hosted-on link. A requirement is met by the service only when the product's
`requirementImplementations` evidence uses a mechanism the requirement allows
and references the consumed definition, and the pinned setup provides the
requirement's capability. A missing `serviceUses` pin follows the current
definition and uses that definition's definition-level satisfactions. Gaps are displayed only.

When a definition publishes a new `definitionVersion`, copy the setups,
definition `requirementImplementations`, and `deploymentPattern` of the version
being replaced into that version's changelog entry if products may stay pinned
to it. A product pinned to an earlier version keeps seeing those stored
satisfactions until it adopts the new version. If the earlier setups were not
stored, the product sees the current ones and a note saying so.

A major version is one that drops or weakens a requirement satisfaction a setup
used to provide, or removes a setup. DRAFT cannot judge free-text evidence, so
the owning team records `change: major` when a satisfaction is weakened. The
impact list flags only dropped satisfactions.

`draft impact <uid>` lists every consuming product, its owner, the version and
setup it pinned, and the requirements it relies on that definition for. A
requirement the current version dropped from the pinned setup is followed by
`(dropped in <current version>)`. The definition page shows the same table in
Consuming products. DRAFT produces the list only and sends no notices. The
infrastructure team includes the impact list in its pull request and lets
consuming owners know through its own channels.
