# Copyright (C) 2026 FreeCAD Cloth contributors
"""Validate the repository CI structure and hard runtime contracts."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import sys
import tomllib
from pathlib import Path

if __package__:
    from tools.ci.command_runner import CommandOptions, run_command
else:
    from command_runner import CommandOptions, run_command

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_DIR = ROOT / ".github/workflows"
WORKFLOW = WORKFLOW_DIR / "canonical-execution.yml"
COMMIT_VALIDATION_WORKFLOW = WORKFLOW_DIR / "commit-validation.yml"
MERGE_VALIDATION_WORKFLOW = WORKFLOW_DIR / "merge-validation.yml"
MAIN_PUBLICATION_WORKFLOW = WORKFLOW_DIR / "main-publication.yml"
WORKFLOW_FILES = tuple(
    sorted(
        (
            WORKFLOW,
            COMMIT_VALIDATION_WORKFLOW,
            MERGE_VALIDATION_WORKFLOW,
            MAIN_PUBLICATION_WORKFLOW,
        )
    )
)
PYRIGHT_CONFIG = ROOT / "pyrightconfig.json"
PYRIGHT_LEGACY_CONFIG = ROOT / "pyrightconfig.agent-strict.json"
TY_CONFIG = ROOT / "ty.toml"
MAX_REUSABLE_WORKFLOW_LINES = 750
MAX_CI_TIMEOUT_SECONDS = 180
REQUIRED = (
    ROOT / ".github/actions/freecad-test/action.yml",
    ROOT / ".github/actions/freecad-container/action.yml",
    ROOT / ".github/actions/pbd-image/action.yml",
    ROOT / ".github/actions/publish-visual-evidence/action.yml",
    ROOT / ".github/actions/layered-intercloth-query-workers/action.yml",
    ROOT / "tools/ci/run_freecad.py",
    ROOT / "tools/ci/command_runner.py",
    ROOT / "tools/ci/python_validation.py",
    ROOT / "tools/ci/validate_acceptance.py",
    ROOT / "tools/ci/validate_manifests.py",
    ROOT / "tools/ci/visual_evidence.py",
    ROOT / "tools/ci/publish_visual_evidence.py",
    ROOT / "tools/ci/find_validated_visual_run.py",
    ROOT / "tools/ci/capture_pypbd_provenance.py",
    ROOT / "tools/ci/pbd_constraint_group_profile.py",
    ROOT / "tools/ci/check_artifact_budget.py",
    ROOT / "tools/ci/create_agent_observation_bundle.py",
    ROOT / "tools/ci/check_no_source_rewriting.py",
    ROOT / "tools/ci/check_explicit_any_annotations.py",
    ROOT / "tools/ci/check_changed_python_types.py",
    ROOT / "tools/ci/check_pydantic_models.py",
    TY_CONFIG,
    ROOT / "tools/check_documentation_contract.py",
    ROOT / "tools/ci/validate_workbench_benchmark.py",
)

# Stage semantic type checking deliberately: these paths form the reviewed
# blocking Pyright inventory. New production modules are added only after
# their diagnostics are triaged; changed-file annotation checks remain broad.
PYRIGHT_EXPECTED_INCLUDE = (
    "freecad_cloth/avatar/AnnyAvatarBackend.py",
    "freecad_cloth/avatar/AvatarArrangement",
    "freecad_cloth/avatar/AvatarProperties.py",
    "freecad_cloth/avatar/SkeletonTypes.py",
    "freecad_cloth/avatar/avatar_arrangement.py",
    "freecad_cloth/avatar/avatar_defaults.py",
    "freecad_cloth/avatar/avatar_protocols.py",
    "freecad_cloth/avatar/make_human_targets.py",
    "freecad_cloth/common",
    "freecad_cloth/pattern/PatternGeometry.py",
    "freecad_cloth/pattern/PatternIR.py",
    "freecad_cloth/pattern/PatternModel.py",
    "freecad_cloth/pattern/PatternPdfExport.py",
    "freecad_cloth/pattern/PatternSvgValidation.py",
    "freecad_cloth/sewing/SeamGraph.py",
    "freecad_cloth/sewing/SewingCorrespondence.py",
    "freecad_cloth/shared",
    "freecad_cloth/simulation/ClothSolver.py",
    "freecad_cloth/simulation/DrapeFailureClassifier.py",
    "freecad_cloth/simulation/DrapeTarget.py",
    "freecad_cloth/simulation/InterClothContact.py",
    "freecad_cloth/simulation/MeshBoundary.py",
    "freecad_cloth/simulation/MeshCollisionProjector.py",
    "freecad_cloth/simulation/PositionBasedDynamicsBackend.py",
    "freecad_cloth/simulation/RealtimeMeshPreview.py",
    "freecad_cloth/simulation/SimulationObjects.py",
    "freecad_cloth/simulation/SimulationQuality.py",
    "freecad_cloth/simulation/SimulationQualityRuntime.py",
    "freecad_cloth/simulation/cloth_backend.py",
    "freecad_cloth/simulation/simulation_protocols.py",
    "tools/ci/repository_paths.py",
)
PYRIGHT_EXPECTED_EXCLUDE = (
    "**/*Commands.py",
    "**/*Gui.py",
    "**/workbench.py",
    "freecad_cloth/avatar/_lazy_imports.py",
    "freecad_cloth/avatar/avatar_commands.py",
    "freecad_cloth/bootstrap.py",
    "freecad_cloth/simulation/_cloth_backend_compat.py",
)
PYRIGHT_EXPECTED_STRICT = (
    "freecad_cloth/simulation/DrapeFailureClassifier.py",
    "freecad_cloth/simulation/cloth_backend.py",
    "freecad_cloth/simulation/ClothSolver.py",
)

QUALITY_RUNNER_COMMANDS = ('bash tools/ci/run_strict_quality.sh "$QUALITY_IMAGE"',)
TYPECHECK_COMMANDS = QUALITY_RUNNER_COMMANDS
PYTHON_POLICY_COMMANDS = QUALITY_RUNNER_COMMANDS
RUFF_COMMANDS = QUALITY_RUNNER_COMMANDS


def missing_typecheck_commands(workflow_text: str) -> tuple[str, ...]:
    """Return the blocking quality-runner command when it is not standalone.

    The canonical workflow delegates its pinned-runtime command inventory to the
    strict runner. The runner's tested inventory contains the standalone Pyright
    invocation, so this boundary must itself be a standalone shell command.

    Args:
        workflow_text: Full canonical workflow text to inspect.

    Returns:
        Blocking strict-quality runner commands absent as standalone lines.
    """
    command_lines = {
        line.strip().removeprefix("run: ").strip() for line in workflow_text.splitlines()
    }
    return tuple(command for command in QUALITY_RUNNER_COMMANDS if command not in command_lines)


def missing_python_policy_commands(workflow_text: str) -> tuple[str, ...]:
    """Return the strict-quality runner when its Python policies are not blocking.

    The pinned runner owns the source-rewriting and documentation contracts;
    the workflow must invoke that runner as one standalone command.

    Args:
        workflow_text: Full canonical workflow text to inspect.

    Returns:
        The strict-quality runner command when it is not standalone.
    """
    return missing_typecheck_commands(workflow_text)


def missing_ruff_commands(workflow_text: str) -> tuple[str, ...]:
    """Return the strict-quality runner when its Ruff gates are not blocking.

    The pinned runner owns both repository-wide Ruff passes; the workflow must
    invoke that runner as one standalone command.

    Args:
        workflow_text: Full canonical workflow text to inspect.

    Returns:
        The strict-quality runner command when it is not standalone.
    """
    return missing_typecheck_commands(workflow_text)


def _pyright_path_is_included(path: str, include: list[str]) -> bool:
    """Return whether a source path is covered by one include entry.

    Args:
        path: Repository-relative source path being checked.
        include: Pyright include entries that define the checked scope.

    Returns:
        Whether an include entry covers the supplied source path.
    """
    normalized = Path(path).as_posix()
    for entry in include:
        target = Path(entry).as_posix()
        if target in {".", "**"}:
            return True
        if normalized == target:
            return True
        if not target.endswith(".py") and normalized.startswith(target.rstrip("/") + "/"):
            return True
    return False


def _pyright_path_is_excluded(path: str, exclude: list[str]) -> bool:
    """Return whether a source path is covered by a declared exclusion pattern.

    Args:
        path: Repository-relative source path being checked.
        exclude: Pyright exclusion patterns to compare against the path.

    Returns:
        Whether any exclusion pattern matches the source path.
    """
    return any(fnmatch.fnmatchcase(Path(path).as_posix(), pattern) for pattern in exclude)


def added_production_python_modules(base: str) -> tuple[str, ...]:
    """Find new production Python modules added relative to a pull request base.

    Args:
        base: Target branch used as the comparison base.

    Returns:
        Newly added production Python module paths.
    """
    result = run_command(
        [
            "git",
            "diff",
            "--name-only",
            "--diff-filter=A",
            "--no-renames",
            f"origin/{base}...HEAD",
            "--",
            "freecad_cloth",
        ],
        options=CommandOptions(capture_output=True, timeout=30),
    )
    return tuple(
        sorted(
            Path(path).as_posix()
            for path in (result.stdout or "").splitlines()
            if path.endswith(".py")
        )
    )


def pyright_coverage_contract_violations(
    config_text: str,
    added_modules: tuple[str, ...] = (),
) -> tuple[str, ...]:
    """Require the reviewed staged Pyright inventory and prevent accidental scope drift.

    Args:
        config_text: Contents of the Pyright configuration file.
        added_modules: New production modules to check against the selected inventory.

    Returns:
        Contract violations describing changes to the reviewed scope or uncovered modules.
    """
    try:
        config = json.loads(config_text)
    except json.JSONDecodeError:
        return ("<invalid pyrightconfig.json>",)

    violations: list[str] = []
    include = list(PYRIGHT_EXPECTED_INCLUDE)
    exclude = list(PYRIGHT_EXPECTED_EXCLUDE)
    if config.get("include") != include:
        violations.append("<Pyright include scope differs from the reviewed inventory>")
    if config.get("exclude", []) != exclude:
        violations.append("<Pyright exclude scope differs from the reviewed inventory>")
    if config.get("strict", []) != list(PYRIGHT_EXPECTED_STRICT):
        violations.append("<Pyright strict scope differs from the reviewed simulation core>")
    if config.get("typeCheckingMode") != "standard":
        violations.append("<Pyright default mode must remain standard outside the strict core>")
    if config.get("reportMissingImports", "none") != "none":
        violations.append("<Pyright missing-import policy differs from the reviewed host boundary>")
    if config.get("reportMissingModuleSource", "none") != "none":
        violations.append(
            "<Pyright missing-module-source policy differs from the reviewed host boundary>"
        )

    missing_paths = tuple(path for path in PYRIGHT_EXPECTED_INCLUDE if not (ROOT / path).exists())
    violations.extend(f"<Pyright inventory path does not exist: {path}>" for path in missing_paths)

    uncovered_modules = tuple(
        path
        for path in added_modules
        if not _pyright_path_is_included(path, include)
        and not _pyright_path_is_excluded(path, exclude)
    )
    violations.extend(
        f"<new Python module is outside Pyright include/exclude scope: {path}>"
        for path in uncovered_modules
    )
    return tuple(violations)


def ty_warnings_are_blocking(config_text: str) -> bool:
    """Require the curated ty core profile to fail on warning-level diagnostics.

    Args:
        config_text: TOML text from the repository's ty configuration.

    Returns:
        True when warning-level type diagnostics remain blocking.
    """
    try:
        config = tomllib.loads(config_text)
    except tomllib.TOMLDecodeError:
        return False
    terminal = config.get("terminal", {})
    return terminal.get("error-on-warning") is True


def _validate_workflow_dispatch_contract(text: str) -> None:
    """Validate the shared workflow's size and trigger boundaries.

    Args:
        text: Full canonical reusable workflow source.

    Raises:
        SystemExit: If workflow structure or event ownership is invalid.
    """
    lines = text.splitlines()
    if len(lines) > MAX_REUSABLE_WORKFLOW_LINES:
        msg = f"reusable workflow is {len(lines)} lines; limit is {MAX_REUSABLE_WORKFLOW_LINES}"
        raise SystemExit(msg)
    trigger_block = text.split("\nenv:", 1)[0]
    if "workflow_call:" not in trigger_block or re.search(
        r"(?m)^  (push|pull_request|merge_group|workflow_dispatch|schedule):", trigger_block
    ):
        msg = (
            "canonical-execution.yml must be callable only; "
            "event triggers belong in entry workflows"
        )
        raise SystemExit(msg)


def _validate_entrypoint_workflows() -> None:
    """Require fast feedback, explicit full validation, merge gating, and publication ownership.

    Raises:
        SystemExit: If event-specific workflows do not preserve the required validation gates.
    """
    commit_workflow = COMMIT_VALIDATION_WORKFLOW.read_text(encoding="utf-8")
    merge_workflow = MERGE_VALIDATION_WORKFLOW.read_text(encoding="utf-8")
    publication_workflow = MAIN_PUBLICATION_WORKFLOW.read_text(encoding="utf-8")
    full_validation_workflow = merge_workflow.split("  full-validation:", 1)[1].split(
        "  required-pre-merge-validation:", 1
    )[0]
    merge_gate = merge_workflow.split("  required-pre-merge-validation:", 1)[1]

    required_commit_markers = (
        "pull_request:",
        "execution_mode: fast",
        "explicit-full-validation:",
        "[full-validation]",
        "types: [opened, synchronize, reopened, ready_for_review, edited]",
        "workflow_dispatch:",
    )
    invalid_commit_workflow = (
        any(marker not in commit_workflow for marker in required_commit_markers)
        or "merge_group:" in commit_workflow
    )
    required_merge_markers = (
        "merge_group:",
        "name: Required pre-merge validation",
    )
    invalid_merge_workflow = (
        any(marker not in merge_workflow for marker in required_merge_markers)
        or "workflow_dispatch:" in merge_workflow
        or "pull_request:" in merge_workflow
        or "if: ${{ always() }}" not in merge_gate
        or "needs: [full-validation]" not in merge_gate
    )
    invalid_full_validation = "execution_mode: full" not in full_validation_workflow
    if invalid_commit_workflow or invalid_merge_workflow or invalid_full_validation:
        msg = (
            "commit-validation.yml must provide fast feedback; "
            "merge-validation.yml must gate merge-group full validation"
        )
        raise SystemExit(msg)

    required_publication_markers = (
        "push:",
        "branches: [main]",
        "uses: ./.github/workflows/canonical-execution.yml",
        "execution_mode: publication",
    )
    if (
        any(marker not in publication_workflow for marker in required_publication_markers)
        or "RUN REBASE: PR #" in publication_workflow
    ):
        msg = "main-publication.yml must route all main pushes through canonical publication/rebase selection"
        raise SystemExit(msg)


def _validate_reusable_workflow_trust(text: str) -> None:
    """Reject duplicate concurrency ownership, unsafe triggers, and unvalidated publication.

    Args:
        text: Full canonical reusable workflow source.

    Raises:
        SystemExit: If the reusable workflow bypasses its validation or trust boundaries.
    """
    required_workflow_markers = (
        "Required validation gate",
        "run: python3 tools/ci/find_validated_visual_run.py",
        "execution_mode == 'publication'",
    )
    required_lookup_markers = (
        "No successful full-validation run matched source tree",
        "merge-validation.yml",
        "merge_group",
        "commit-validation.yml",
        "pull_request",
        "Full validation (explicit request) / Required validation gate",
        "workflow_dispatch",
        "Full validation / Required validation gate",
        "event={event}",
        "status=success",
        "candidate_tree == source_tree",
        "HTTP\\s+50[234]",
        "_MAX_RUN_PAGES",
    )
    lookup_text = (ROOT / "tools" / "ci" / "find_validated_visual_run.py").read_text(
        encoding="utf-8"
    )
    merge_workflow = MERGE_VALIDATION_WORKFLOW.read_text(encoding="utf-8")
    if (
        any(marker not in text for marker in required_workflow_markers)
        or any(marker not in lookup_text for marker in required_lookup_markers)
        or "Required pre-merge validation" not in merge_workflow
    ):
        msg = (
            "reusable workflow must enforce mode-specific validation "
            "and refuse unvalidated publication"
        )
        raise SystemExit(msg)
    if "\nconcurrency:\n" in text.split("\njobs:\n", 1)[0]:
        msg = "concurrency belongs to entry workflows, not the shared reusable workflow"
        raise SystemExit(msg)
    if "pull_request_target" in text:
        msg = "pull_request_target is forbidden"
        raise SystemExit(msg)


def _validate_python_quality_contracts(text: str) -> None:
    """Require blocking type, repository-policy, Ruff, and staged coverage gates.

    Args:
        text: Full canonical reusable workflow source.

    Raises:
        SystemExit: If a required quality gate or reviewed type-check scope is missing.
    """
    missing_typecheck = missing_typecheck_commands(text)
    if missing_typecheck:
        raise SystemExit(
            "canonical workflow is missing its standalone blocking strict-quality runner: "
            + ", ".join(missing_typecheck)
        )
    missing_python_policies = missing_python_policy_commands(text)
    if missing_python_policies:
        raise SystemExit(
            "canonical workflow is missing standalone Python policy commands: "
            + ", ".join(missing_python_policies)
        )
    if PYRIGHT_LEGACY_CONFIG.exists():
        msg = "duplicate Pyright config must be removed; maintain only pyrightconfig.json"
        raise SystemExit(msg)
    coverage_violations = pyright_coverage_contract_violations(
        PYRIGHT_CONFIG.read_text(encoding="utf-8")
    )
    if coverage_violations:
        raise SystemExit(
            "Pyright production-module coverage policy is invalid: "
            + ", ".join(coverage_violations)
        )
    if not ty_warnings_are_blocking(TY_CONFIG.read_text(encoding="utf-8")):
        raise SystemExit("ty.toml must make warning-level diagnostics blocking")
    missing_ruff = missing_ruff_commands(text)
    if missing_ruff:
        raise SystemExit(
            "canonical workflow must run Ruff over every tracked Python file: "
            + ", ".join(missing_ruff)
        )
    base_ref = os.environ.get("BASE_REF") or os.environ.get("GITHUB_BASE_REF")
    added_modules = added_production_python_modules(base_ref) if base_ref else ()
    coverage_violations = pyright_coverage_contract_violations(
        PYRIGHT_CONFIG.read_text(encoding="utf-8"), added_modules
    )
    if coverage_violations:
        raise SystemExit(
            "Pyright production-module coverage policy is invalid: "
            + ", ".join(coverage_violations)
        )


def _validate_command_safety(text: str) -> None:
    """Require reusable workflow calls to respect container and checkout boundaries.

    Args:
        text: Full canonical reusable workflow source.

    Raises:
        SystemExit: If workflow code manages Docker directly or skips the FreeCAD test action.
    """
    if re.search(r"\bdocker\s+(run|create|cp)\b", text):
        msg = "Docker lifecycle belongs in .github/actions/freecad-container"
        raise SystemExit(msg)
    allowed_action_references = (
        "uses: ./.github/actions/freecad-test",
        "uses: $/.github/actions/freecad-test",
        "uses: Uhrendoktor/freecad-cloth/.github/actions/freecad-test@",
    )
    if not any(reference in text for reference in allowed_action_references):
        msg = "canonical workflow must use freecad-test"
        raise SystemExit(msg)
    if "Uhrendoktor/freecad-cloth/.github/actions/freecad-test@" in text:
        msg = "canonical workflow must use the checked-out FreeCAD test action"
        raise SystemExit(msg)


def _validate_required_components() -> None:
    """Validate required CI files and immutable PBD/container/timeout policies.

    Raises:
        SystemExit: If a required action, policy marker, or CI helper is missing.
    """
    for path in REQUIRED:
        if not path.is_file():
            msg = f"missing required CI component: {path}"
            raise SystemExit(msg)
    pbd_action = (ROOT / ".github/actions/pbd-image/action.yml").read_text(encoding="utf-8")
    forbidden_pbd_markers = ("upload-artifact", "docker save", "pbd-validation-image")
    if any(marker in pbd_action for marker in forbidden_pbd_markers):
        msg = "PBD validation image must never be serialized as a workflow artifact"
        raise SystemExit(msg)
    container_action = (ROOT / ".github/actions/freecad-container/action.yml").read_text(
        encoding="utf-8"
    )
    if "download-artifact" in container_action or "pbd-validation-image" in container_action:
        msg = "FreeCAD container action must use GHCR only; workflow image artifacts are forbidden"
        raise SystemExit(msg)
    if "180s" not in container_action or "timeout-seconds" not in container_action:
        msg = "FreeCAD container action must retain its 180-second pull contract"
        raise SystemExit(msg)
    workspace_transfer_markers = (
        'git -C "$workspace" archive --format=tar --output="$workspace_archive" HEAD',
        "for relative_path in artifacts docs/images/generated; do",
        'tar -rf "$workspace_archive" -C "$workspace" "$relative_path"',
        'docker cp "$workspace_archive" "$container_id:/tmp/freecad-workspace.tar"',
        'docker cp "$container_id:/workspace/$relative_path/." "$stage_directory/"',
        'copy_back_directory "artifacts" "$output_root/artifacts"',
        'copy_back_directory "docs/images/generated" "$output_root/generated"',
    )
    if any(marker not in container_action for marker in workspace_transfer_markers) or (
        '-v "$GITHUB_WORKSPACE:/workspace:rw"' in container_action
    ):
        msg = (
            "FreeCAD container action must transfer the checkout and restore evidence "
            "without host bind mounts"
        )
        raise SystemExit(msg)
    freecad_action = (ROOT / ".github/actions/freecad-test/action.yml").read_text(encoding="utf-8")
    if (
        'default: "120"' not in freecad_action
        or "timeout-seconds: ${{ inputs.timeout-seconds }}" not in freecad_action
    ):
        msg = "freecad-test must pass its default-120 timeout to the container action"
        raise SystemExit(msg)
    if "FREECAD_APPLICATION_TIMEOUT_SECONDS=" not in freecad_action:
        msg = "freecad-test must scope non-default budgets to the FreeCAD process"
        raise SystemExit(msg)


def _validate_action_pinning() -> None:
    """Require external actions to use full commit SHAs and keep command timeouts bounded.

    Raises:
        SystemExit: If an action reference is mutable or a CI timeout exceeds the approved bound.
    """
    ci_files = [*WORKFLOW_FILES, *sorted((ROOT / ".github/actions").rglob("action.yml"))]
    for ci_file in ci_files:
        ci_text = ci_file.read_text(encoding="utf-8")
        for match in re.finditer(r"uses:\s+([^\s#]+)", ci_text):
            value = match.group(1)
            if value.startswith(("./", "$/", "Uhrendoktor/freecad-cloth/")):
                continue
            if "@" not in value or not re.fullmatch(
                r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}", value
            ):
                msg = f"CI action is not pinned to a full SHA: {ci_file}: {value}"
                raise SystemExit(msg)

        for match in re.finditer(r"timeout[^\n]*?\b(\d+)s\b", ci_text):
            if int(match.group(1)) > MAX_CI_TIMEOUT_SECONDS:
                msg = (
                    f"CI timeout exceeds {MAX_CI_TIMEOUT_SECONDS} seconds: "
                    f"{ci_file}: {match.group(0).strip()}"
                )
                raise SystemExit(msg)


def main() -> int:
    """Validate the repository CI structure and hard runtime contracts.

    Returns:
        Process status indicating whether the CI structure is valid.

    Raises:
        SystemExit: If a required workflow or type-check gate is missing.
    """
    files = tuple(sorted(WORKFLOW_DIR.glob("*.y*ml")))
    if files != WORKFLOW_FILES:
        msg = (
            "expected commit/merge/publication entry points plus one reusable workflow, "
            f"found: {files}"
        )
        raise SystemExit(msg)
    text = WORKFLOW.read_text(encoding="utf-8")
    _validate_workflow_dispatch_contract(text)
    _validate_entrypoint_workflows()
    _validate_reusable_workflow_trust(text)
    _validate_python_quality_contracts(text)
    _validate_command_safety(text)
    _validate_required_components()
    _validate_action_pinning()
    sys.stdout.write(f"ci-structure=passed workflow_lines={len(text.splitlines())}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
