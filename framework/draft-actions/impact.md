---
description: List products that consume a service definition, with owners, pins, and relied-on requirements
argument-hint: "<uid> [--format table|json]"
allowed-tools: [Bash, Read]
---

# /draft impact

List every product that consumes a service definition. DRAFT produces the list
only and sends no notices.

## Step 1: Run the command

```bash
python3 .draft/framework/tools/draft.py impact <uid> --workspace .
```

Use `--format json` when a machine-readable consumer list is needed.

## Step 2: Read the list

The table names each consuming product, its owner, how it consumes the
definition, the version and setup it pinned, and the requirements it relies on
that definition for. A requirement the current version dropped is followed by
`(dropped in <current version>)`.

A product pinned to an earlier version keeps that version's stored
satisfactions until it adopts. Include this list in the definition's pull
request. Let consuming owners know through the team's own channels.
