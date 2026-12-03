# Guarded rebase/full-validation activation: PR #3006

- Target PR: #3006
- Target branch: `chore/dependabot-dev-tooling-batch-20261203`
- Inspected live source head: `8fcc98dc6111a3efe2b68aa75f6d962ab48ade7a`
- Current main head: `4575ebd7ccb1859989f42eb2e0ce3d416953d450`
- Target PR base at inspection: `d4d1a4f6a29eef2a8d70e82974af33ac9c717e03`

## Why explicit full validation is required

The aggregate PR batches exactly five development-tool dependency bumps in `pyproject.toml`, replacing five independent Dependabot PRs that otherwise share the same file. Its prior PR run (#47096887577) passed the strict static/architecture/security gate and required-validation fast gate, but its Python, GUI, production, and workbench matrices were skipped because the title did not yet select `[full-validation]`.

The title now selects the repository's full lane. Rebase against current main so the exact full run includes the latest base. The only post-base main change is an activation document and does not overlap `pyproject.toml`; fail closed if the live branch SHA changes or any unexpected conflict occurs.

## Requested operation

After this activation PR passes fast validation, squash-merge with commit title exactly `RUN REBASE: PR #3006`. The existing main-only broker must verify the live SHA, rebase the dependency aggregate onto main with force-with-lease, and dispatch exact-head full validation (`execution_mode=full`).

## Acceptance

- Strict repository, security, architecture, workflow, formatting, lint, type and dependency checks pass.
- Python validation groups and required GUI/workbench/full production jobs all run and pass.
- No runtime dependencies or application code are added.
- Do not close #2999–#3003 or merge #3006 until the exact rebased head's required full-validation gate succeeds.
