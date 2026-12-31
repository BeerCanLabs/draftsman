---
name: draftsman-author
description: Use when someone wants to create or change DRAFT catalog or SDP files, onboard a product, or have a code repository scanned into catalog entries. Needs the Author profile from draftsman-core.
---

# Draftsman Author

Load `draftsman-core` first. This skill needs the **Author profile**: read the repository, edit files, run local validation. If you only have the Query profile, say so and stop; do not write YAML into the answer.

## Workflow

1. **Bootstrap.** Read `AGENTS.md`, `.draft/framework/AI_INDEX.md` and `.draft/workspace.yaml`. If the workspace is empty or unconfigured, follow `.draft/framework/docs/setup-mode.md`.
2. **Find the work.** Search `catalog/governance/sessions/` for an existing DraftingSession that matches the topic. Resume it, start one for a concrete system or product, or work directly for a one-off change.
3. **Discover first.** Before asking anything, read what the repositories and the catalog already show: scan the code (Scanning a code repository, below) and search the effective catalog inventory so you do not duplicate an object. For listeners, run the lookup below. Propose what you found, each item marked inferred.
4. **Interview second.** Ask only for what discovery could not settle, at most three questions at a time, for example the ingress boundary or an owner.
5. **Write.** Read the matching schema under `.draft/framework/schemas/` and the RequirementGroup, then write valid YAML under `catalog/` or `configurations/`. Offer approved vocabulary values and flag non-standard ones.
6. **Validate.** In the drafting table, run `python3 .draft/framework/tools/validate.py --workspace .` after each YAML change and fix every error. A product repository has no `.draft/framework/`. Its CI runs `python3 <table>/.draft/framework/tools/team_ci.py preview --all-registrations --repo-root . --repository OWNER/NAME --table <table>`. For a local single-product preview, run `python3 <table>/.draft/framework/tools/team_ci.py preview --repo-root . --repository OWNER/NAME --table <table>`; add `--module-path` when previewing one module.
7. **Label what you guessed.** Apply rule R6: any value you did not read from the user, the code or an existing record is marked inferred and confirmed with the user.
8. **Hand off.** Summarise what changed, what is inferred and what is unknown. If the harness allows git, you may offer to commit on a `draft/<feature>` branch and open a pull request. If it does not, give the user the file list.

## What a pattern places

Technology identity is not semver. One service definition describes one technology at one release (`productName` and `productVersion`). A different release is a separate definition with its own uid and `definitionVersion` history. `definitionVersion` versions the definition, not the technology. When a product moves to another release, change the definition its `runsOn`, `substrate` or `exposedThrough` names, and update `serviceUses` in the same edit. Acceptable use is the Technology Standards page: capability implementations name which releases are preferred or existing-only. See `.draft/framework/docs/technology-identity.md`.

A service definition may carry `deploymentPattern` (cloud-neutral zones, groups of `internalComponents`, and `hostKind`) and named `setups`. Record the requirements each setup satisfies in that setup's `requirementImplementations`, using the existing evidence mechanisms. See `.draft/framework/docs/deployment-patterns.md`.

When a definition publishes a new `definitionVersion`, copy the replaced version's setups, definition `requirementImplementations`, and `deploymentPattern` into that changelog entry if products may stay pinned to it. Run `draft impact` (`python3 .draft/framework/tools/draft.py impact <uid>`) and include the consumer list in the pull request. DRAFT sends no notices: the infrastructure team lets consuming owners know through its own channels. A product pinned to an earlier version keeps that version's satisfactions until it adopts.

A product pins a consumed service definition with `serviceUses` (`definition`, optional `version`, optional `setup`). The product page marks each applicable requirement met by itself, met by the pinned definition and setup, or a gap, using the product's existing `requirementImplementations` evidence. A software deployment pattern places only product components and data components. A group's runtime or host goes in `substrate`; a data component names its data store in `runsOn`; edge services (load balancer, firewall, ingress) come from the reference architecture the pattern follows. External services are relationship targets, drawn as External interactions. A service definition (formerly shared service; an object under the shared-services catalog folder alias, or `serviceRole: definition`) is never placed and never a relationship endpoint: record the relationship on the component or instance. A technology component is not a service definition. Rules `sdp-placement-types` and `relationship-definition-endpoint` check this. A group that places product components records `substrate`, or its components agree on one runtime or host `runsOn` (`sdp-product-substrate`). A group of only data components does not need a substrate. Each placed object records `networkZone` (`sdp-network-zone`). Both rules are ratcheted.

## Calls land on listeners

Every relationship sets `targetListener` to the UID of the listener it calls, including calls to data components and external targets (ratcheted rule `relationship-target-listener`). A listener is its own `listener` object, owned by a product component, data component or external system (`owner.kind`, `owner.ref`), and it holds `protocol`, `port`, `endpoint` and `authenticationModel`; the caller never does. Before you write a relationship, follow Listener Lookup Before Create in `.draft/framework/docs/draftsman.md`:

1. **Resolve the owner** by UID, then exact name or alias. Several matches: list them and ask. Never pick one.
2. **Normalize the key:** owner + protocol + port + endpoint path (default ports filled in, host dropped, path parameters templated).
3. **Exact match:** link its UID without asking.
4. **Near match:** (same owner and protocol; only an API version in the path, an extending path on the same port, or the port differs): ask whether it is the same listener. Never link a near match silently.
5. **No match:** create a listener with `catalogStatus: stub` and `authenticationModel: TBD` from what the caller knows, and link it. Several matches: list them and ask.
6. **Real listener authored later:** upgrade the stub in place; keep its UID.

A stub owned by an external system needs a company-internal caller. A pattern cannot be completed while it calls an internally owned stub (`sdp-internal-stub-listener`). `authenticationModel: none` needs a committed DecisionRecord keyed `interface_unprotected`. When you can run Python, use `draft_table.catalog` (`link_or_stub_listener`, `record_authored_listener`, `near_match_listeners`) instead of matching by hand; a `near_match` result is a question for the user, and `confirmed_new=True` is passed only after they answer that it is a different listener. A port or endpoint you did not read is not recorded: leave the listener a stub and list the gap (rule R6).

The caller is always the relationship's `source`. Omit `flow` (`outbound` is the default). Never write `flow: inbound`, `flow: bidirectional` or free-text `externalTarget` in a new or edited relationship: they are deprecated (still accepted on existing content). Make the caller the source instead of `inbound`, use `direction: synchronous` for request/response instead of `bidirectional`, and target the external party's `system` object instead of `externalTarget` (Deprecated Relationship Fields in `.draft/framework/docs/draftsman.md`). To move existing relationships, use `/draft migrate` (`draft-actions/migrate.md`).

## Module service definitions

A Draft Admin writes each module registration in the drafting table. `kind` is `service_definition` or `reference_architecture`, and `sdpManifest.path` is that module's `.draft` folder. Several modules in one repository register separately. The module keeps `definition.yaml` (or `reference-architecture.yaml`) in its own `.draft` folder, with `serviceRole: definition` written on a service definition. The owning repository sets `lifecycleStatus`, including `preferred` (in invest). Before changing a synced definition, run `draft impact` on its uid. Do not invent a central copy of a definition the module already owns.

To hand a centrally written definition to its module, record `handover.uids` with that one uid on the module registration. List that uid on only one registration. Keep the uid. Copy `definitionVersion` and the changelog, including earlier stored setups and requirement satisfactions, into the module manifest so pinned products stay unchanged. Leave the central file in place. The first sync may differ in content; the uid must match. After handover, later central edits that differ from the synced copy are a DRIFT warning. Do not delete the central file as part of handover. Removing the handover record after a sync leaves the last synced copy effective.

## Onboarding a product

Follow `draftsman-core` `references/onboarding.md`. In short: register every repository of the product in one drafting table pull request with `framework/tools/discover_product.py` (one pinned registration per repository, shared `name`, `status: pending`); in each repository, scaffold `.draft/sdp.yaml` from the scan; and copy `.draft/framework/templates/github/product-repo-draft-ci.yml.tmpl` from the drafting table to `.github/workflows/draft.yml`. Nothing writes that workflow for you; say so if you cannot copy it.

## Scanning a code repository

Read only what the harness already lets you read; never ask the user for credentials or tokens. Map what you find to DRAFT objects and mark every mapping inferred until the user confirms it. The mapping table and the full conversational flow are in `references/guide.md`.

## References

- `references/guide.md`: the conversational flow, session handling and the repository-scan mapping.
