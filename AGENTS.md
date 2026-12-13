# Agent instructions

This repository uses a small, current-state-first agent contract. Do not reconstruct project state from the full GitHub history.

## Source of truth and priority

1. The checked-out branch and its current HEAD are the implementation truth. Verify the target HEAD before making state claims.
2. The governing GitHub issue or pull request is the durable task-state record. Verify status claims against the actual branch HEAD and exact-head checks; do not rely on copied status files.
3. Use the canonical docs only for the topic they govern:
   - `docs/developers/ARCHITECTURE.md` — data authority, dependencies, invalidation.
   - `docs/developers/PROJECT_STRUCTURE.md` — file/module ownership.
   - `docs/developers/DEVELOPMENT.md` — development setup, testing, CI, and contribution workflow.
   - `docs/agents/WORKFLOW_GUIDELINES.md` — agent execution, prompt, review, and state-file guidance subordinate to this file.
   - `docs/developers/ROADMAP.md` — durable roadmap and release boundaries, not live status.
   - `docs/developers/RESEARCH.md` — design research, not implementation status.
4. A named current issue/PR is task-local evidence. Read it only when it governs the task.
5. Closed issues/PRs, old branches, old commits, old workflow runs, and old artifacts are historical evidence only. Never use them as current state unless the task explicitly asks for historical reconstruction.

When sources disagree, prefer current branch contents and live state records over historical prose. Treat words such as "current", "complete", "active", or "release" inside old documents as claims to verify, not facts to inherit.

When issue bodies contain YAML front matter or agent-routing fields, treat those fields as task-routing metadata, not repository state. Do not infer implementation authority or current status from them unless the task explicitly targets that protocol.

## Context firewall

Do not:
- read the entire `docs/` tree before every task;
- enumerate or ingest all open/closed issues or PRs;
- follow chains of related issues merely because they are linked;
- paste large logs, artifacts, or PR conversations into the working context;
- revive stale branch names or historical implementation plans.

Instead, read the smallest set of files needed for the task. Search GitHub narrowly by exact issue/PR number, file path, symbol, or hypothesis. Prefer current main plus one governing issue/PR over broad history.

For simulation work, use the governing issue or pull request linked from the task. Child lanes are independent evidence sources, not substitutes for current main. Read a child lane only when its hypothesis matches the task.

## Task prompt contract

Write task prompts with these fields when the work is non-trivial:

```text
Objective:
Current evidence:
Authoritative source:
Scope:
Non-goals / frozen behavior:
Acceptance:
Falsifier or stop condition:
```

Keep historical context out of the prompt unless it changes the decision. State the exact current branch/commit when evidence is sensitive to repository state.

## Repository structure

Implementation code belongs under `freecad_cloth/`. The repository intentionally has two FreeCAD loader adapters: classic root `Init.py`/`InitGui.py` and modern namespaced `freecad/freecad_cloth/{__init__.py,init_gui.py}`. Both delegate startup to `freecad_cloth.bootstrap.initialize_workbenches`; do not duplicate registration logic in either adapter. `freecad/` is a loader namespace, not a second implementation tree. `docs/developers/ARCHITECTURE.md` and `docs/developers/PROJECT_STRUCTURE.md` define the package boundaries.

`freecad_cloth.sewing.SeamGraph` is the canonical seam-graph implementation. `freecad_cloth.pattern.SeamReference` owns semantic edge references. New code should import the owning module directly.

`canonical-execution.yml` is the single reusable workflow for shared CI jobs. The two event entry points are `commit-validation.yml` (full validation for every eligible PR and merge-queue candidate, plus scheduled/manual validation) and `main-publication.yml` (full validation on every push to `main`, followed by README/wiki visual publication from the same run). The main-branch README CI badge tracks this full main-push workflow. The active `main` ruleset requires the GitHub Actions status check `Required merge validation` (integration ID `15368`). The workflow emits that check for pull-request and merge-group events. Do not reintroduce a legacy compatibility check or a second mirror job. Do not add a second execution engine, recursive workflow triggers, or weaker acceptance checks.

## Planning contract

For multi-step refactors or architectural changes, use `.agent/PLANS.md` as the bounded execution-plan template. Keep evidence and review discussion in the governing issue/PR; do not turn the plan into a history log.

## Documentation and static-quality contract

Document public modules, classes, methods, and non-obvious public functions with concise Google-style docstrings. Explain behavior and contracts rather than repeating symbol names. Include assumptions, units, valid ranges, invariants, side effects, lifecycle constraints, failure behavior, and recovery implications where they matter. Add `Args`, `Returns`/`Yields`, and `Raises` sections when they materially clarify a non-trivial API; do not require boilerplate sections for every short test or nested helper. Private implementation details should be documented when their complexity or API importance warrants it. Do not introduce built-in `object` annotations as a catch-all; use concrete types, structural Protocols, TypedDicts, or recursive JSON value types. Any unavoidable native-binding boundary must be exact, minimal, documented, and validated before values enter core logic.

Ruff applies a reviewed, explicit selection of stable correctness, security, import, typing, and targeted API documentation rules to every tracked `.py` and `.pyi` file. The selected rules and formatter settings live in `pyproject.toml`; avoid `ALL`, blanket preview selection, and broad style-modernization families. Add rule codes only when they catch a distinct, useful defect. Do not add broad ignore lists, inline `noqa` suppressions, or a legacy-debt baseline to hide findings.

Pyright standard mode is limited to the explicitly reviewed production-module paths in `pyrightconfig.json`: the three simulation-core modules and production modules newly introduced by the PR. Those core modules use strict mode. Add future production modules to the include list deliberately. Tests, CI tools, and native FreeCAD acceptance scripts retain their own focused checks rather than being swept into the production type scope.

Keep architecture in `docs/developers/ARCHITECTURE.md`, durable decisions in `docs/DECISIONS.md`, and task evidence and decisions in the governing GitHub issue or pull request.
## Verification

Choose the smallest evidence set that proves the change. Use focused tests for core changes, real FreeCAD coverage for document/API changes, Xvfb for GUI changes, save/reload checks for persistence, deterministic solver checks for simulation changes, and the canonical workflow when its acceptance path is required.

Do not declare success from a stale run. Verify the run belongs to the exact commit under review.

## Test design contract for agents

Tests are part of the repository's production infrastructure. Optimize for trustworthy evidence with the fewest independent execution paths.

1. Test observable behavior first. Prefer real application state, persisted FreeCAD documents, exported files, structured manifests, and captured artifacts over implementation details.
2. Never make a test prove itself. A test must not read its own source, copy expected strings from its own implementation, or use a log line emitted by the same test as evidence that the behavior occurred.
3. Treat stdout/stderr and progress logs as diagnostics, not acceptance evidence. A `*-passed` marker is never an oracle.
4. Use source inspection only for repository policy or architecture that is itself the requirement. Prefer AST/YAML/XML parsing over raw substring checks when a check is worth keeping.
5. Before adding a validator or validation command, name the distinct failure mode it catches that the producing test cannot already catch. If there is no distinct failure mode, do not add the extra run.
6. For acceptance gates, derive PASS/FAIL from artifacts or state observed independently from the producer's success claims. Existing validators should be extended before introducing another verifier.
7. Every new harness component must be tested as infrastructure. At minimum, exercise a valid case and a deliberately invalid/tampered case when the component makes an acceptance decision.
8. Use the cheapest evidence that distinguishes the failure: pure-Python unit/property tests first; real FreeCAD/Xvfb only where FreeCAD or GUI state is the behavior under test; expensive end-to-end runs only for integration boundaries.
9. Reuse existing fixtures, validators, and canonical CI paths. Do not create parallel workflows, duplicate evidence formats, or one-off frameworks for a single feature.
10. Keep the test surface smaller than the problem it protects. Prefer deleting a redundant check over adding another layer that repeats the same assertion.

For autonomous work, a green run must mean that the product or produced artifact satisfied an independently stated invariant, not merely that the agent emitted a convincing success message.

## Repository state hygiene

Task progress, decisions, diagnostics, and evidence belong in the governing GitHub issue or pull request. Do not add status documents, agent activity histories, or copied PR timelines. Repository files should contain durable instructions or documented facts only.

## Example simulation invariant

All shipped cloth examples and their acceptance fixtures must be pin-free. Set
`PinMode = "None"`, clear `PinSelection`, and independently verify that the
native solver contains zero fixed particles at construction, checkpoints, and
after save/reload. Never use fixed particles, automatic pinning, or support
anchors to make an example garment hold its shape; repair pattern geometry,
placement, seams, or collision instead. This rule applies to examples and
fixtures, not to the product's user-controlled pinning feature.
