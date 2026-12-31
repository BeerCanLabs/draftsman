---
type: documentation
title: "Technology Identity"
description: "A technology release is its own service definition. definitionVersion versions the definition, not the technology."
tags:
  - draft
  - documentation
  - technology-identity
timestamp: 2026-12-31T00:00:00-07:00
---
# Technology Identity

Technology identity is not semantic versioning. One service definition describes
one technology at one technology release, named by `productName` and
`productVersion`. A different release, such as one database product at release
2016 versus 2019, is a separate service definition with its own `uid`, its own
setups, and its own `definitionVersion` history.

`definitionVersion` versions the definition itself: its pattern, setups, and the
requirements they satisfy. It is `MAJOR.MINOR.PATCH` with an optional leading
`v`. It does not encode the technology release.
`productVersion` keeps naming that release. The existing optional `version`
field is unrelated. Two definitions of the same product at different releases
may carry independent definition versions, for example `1.2.0` on the newer
release and `3.0.0` on the older one.

The infrastructure team sets `productVersion` to the release line the vendor
supports as distinct. Maintenance patches within that line stay in the same
definition. Existing definitions without `productName` or `productVersion`, and
services with no vendor release such as an in-house runtime, remain valid as
single definitions.

The validator does not try to detect two definitions that describe the same
technology. That is an authoring rule.

## Moving a product to another release

A product that moves from one technology release to another changes the
definition its `runsOn`, `substrate`, or `exposedThrough` names. It is not
recorded as a new version of one definition. When the product also records
`serviceUses`, it updates that entry to the new definition in the same edit.
Leaving an entry for a definition the product no longer consumes is a
validation error naming the entry.

## Acceptable use

Acceptable use is the Technology Standards page. It lists each capability's
implementations with lifecycle status, showing which technologies are invested
in and maintained.

A capability implementation `ref` may be a technology component or a service
definition. The capability owner sets `implementations[].lifecycleStatus`. The
definition's owning team sets the definition's own `lifecycleStatus`. Those
fields are independent.

| Status | Meaning |
|---|---|
| `preferred` | invested in and maintained |
| `existing-only` | maintained for existing use only |
| `candidate` | not yet adopted |
| `deprecated` | being phased out |
| `retired` | no longer available |

Each Technology Standards implementation row shows Kind (`service definition`
or `technology component`) and the implementation status followed by its
meaning. When the definition's own status differs, the same Status cell adds
`; definition: <lifecycleStatus> (<meaning>)`. Rows stay in the capability's
declared order. A service definition implementation links to that definition's
page.

A definition with no `lifecycleStatus` of its own shows no Status line on its
page header. The header shows `Version <definitionVersion>` when that field is
set, without a leading `v`.

Using a definition whose own `lifecycleStatus` is `deprecated` or `retired`
produces a validation warning naming the product and the definition. The
product still validates and is drawn. A capability implementation marked
deprecated or retired produces no product warning when the definition's own
status is something else or absent.
