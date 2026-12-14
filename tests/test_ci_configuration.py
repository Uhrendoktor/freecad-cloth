# Copyright (C) 2026 FreeCAD Cloth contributors
"""Tests for the repository's single-source CI configuration contracts."""

import json
import re
import tomllib
from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path

import pytest

from freecad_cloth.common.JsonTypes import JsonObject
from tests.support.assertions import require
from tests.support.ruff_contract import assert_reviewed_ruff_policy
from tools.ci import maintenance_cleanup
from tools.ci.run_freecad import configured_timeout_seconds
from tools.ci.strict_quality import quality_commands
from tools.ci.validate_ci_structure import (
    PYRIGHT_CONFIG,
    PYRIGHT_EXPECTED_EXCLUDE,
    PYRIGHT_EXPECTED_INCLUDE,
    PYRIGHT_EXPECTED_STRICT,
    PYTHON_POLICY_COMMANDS,
    RUFF_COMMANDS,
    TY_CONFIG,
    TYPECHECK_COMMANDS,
    missing_python_policy_commands,
    missing_ruff_commands,
    missing_typecheck_commands,
    pyright_coverage_contract_violations,
    ty_warnings_are_blocking,
)

ROOT = Path(__file__).resolve().parents[1]
_EXPECTED_FREECAD_APPLICATION_TIMEOUT_SECONDS = 120
_EXPECTED_GRAPHQL_BATCH_COUNT = 3


def test_simulation_quality_readiness_has_native_gui_and_screenshot_gates() -> None:
    """The readiness checklist is exercised in FreeCAD and both rendered states are validated."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    validator = (ROOT / "tools" / "ci" / "validate_acceptance.py").read_text(encoding="utf-8")
    acceptance = (ROOT / "tests" / "freecad_simulation_quality_acceptance.py").read_text(
        encoding="utf-8"
    )
    gui_matrix = workflow.split("  gui-simple:", 1)[1].split("  gui-tunic-visual:", 1)[0]

    assert "case: simulation-quality" in gui_matrix, (
        'Expected "case: simulation-quality" in gui_matrix.'
    )
    assert "tests/freecad_simulation_quality_acceptance.py" in gui_matrix, (
        'Expected "tests/freecad_simulation_quality_acceptance.py" in gui_matrix.'
    )
    assert "python3 tools/ci/validate_acceptance.py simulation-quality" in gui_matrix, (
        "The GUI matrix must run the simulation-quality acceptance gate."
    )
    assert (
        '"simulation-quality": Path("artifacts/simulation-quality-readiness.png")' in validator
    ), (
        'Expected ( \'"simulation-quality": '
        'Path("artifacts/simulation-quality-readiness.png")\' in validator ).'
    )
    stale_image_contract = (
        '"simulation-quality": (Path("artifacts/simulation-quality-stale-target.png"),)'
    )
    assert stale_image_contract in validator, "Expected stale_image_contract in validator."
    assert "simulation-quality-readiness.png" in acceptance, (
        'Expected "simulation-quality-readiness.png" in acceptance.'
    )
    assert "simulation-quality-stale-target.png" in acceptance, (
        'Expected "simulation-quality-stale-target.png" in acceptance.'
    )
    assert 'property("workflowState") != "blocked"' in acceptance, (
        'Expected \'property("workflowState") != "blocked"\' in acceptance.'
    )
    assert 'if __name__ == "__main__"' not in acceptance, (
        "Expected 'if __name__ == \"__main__\"' not in acceptance."
    )
    assert '_progress("entrypoint-entered")' in acceptance, (
        "Expected '_progress(\"entrypoint-entered\")' in acceptance."
    )
    assert "os._exit(0)" in acceptance, 'Expected "os._exit(0)" in acceptance.'
    assert "os._exit(1)" in acceptance, 'Expected "os._exit(1)" in acceptance.'


def test_freecad_timeout_is_positive_and_declared_once() -> None:
    """The application timeout comes from the project configuration."""
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

    configured = tomllib.loads(pyproject)["tool"]["freecad_cloth"]["ci"][
        "freecad_application_timeout_seconds"
    ]
    assert configured == _EXPECTED_FREECAD_APPLICATION_TIMEOUT_SECONDS, (
        "Expected configured == _EXPECTED_FREECAD_APPLICATION_TIMEOUT_SECONDS."
    )
    assert configured_timeout_seconds() == configured, (
        "Expected configured_timeout_seconds() == configured."
    )
    assert pyproject.count("freecad_application_timeout_seconds") == 1, (
        'Expected pyproject.count("freecad_application_timeout_seconds") == 1.'
    )


def test_freecad_timeout_override_accepts_extended_validation_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The layered-outfit acceptance may use the action's 600-second hard limit."""
    monkeypatch.setenv("FREECAD_APPLICATION_TIMEOUT_SECONDS", "600")
    assert configured_timeout_seconds() == 600.0

    monkeypatch.setenv("FREECAD_APPLICATION_TIMEOUT_SECONDS", "601")
    with pytest.raises(RuntimeError, match="between 1 and 600"):
        configured_timeout_seconds()


def test_ci_consumers_do_not_duplicate_the_application_timeout() -> None:
    """Workflow and action surfaces delegate to the project configuration."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    action = (ROOT / ".github" / "actions" / "freecad-test" / "action.yml").read_text(
        encoding="utf-8"
    )
    container_action = (
        ROOT / ".github" / "actions" / "freecad-container" / "action.yml"
    ).read_text(encoding="utf-8")
    realtime_action = (
        ROOT / ".github" / "actions" / "pbd-realtime-diagnostic" / "action.yml"
    ).read_text(encoding="utf-8")
    production_action = (ROOT / ".github" / "actions" / "pbd-tunic-audit" / "action.yml").read_text(
        encoding="utf-8"
    )
    runner = (ROOT / "tools" / "ci" / "run_freecad.py").read_text(encoding="utf-8")

    simulation_ladder = workflow.split("  simulation-ladder:", 1)[1].split("  python:", 1)[0]
    python_validation = workflow.split("  python:", 1)[1].split("  gui-simple:", 1)[0]
    tunic_audit = workflow.split("  gui-tunic-visual:", 1)[1].split("  gui-turntables:", 1)[0]
    turntable_validation = workflow.split("  gui-turntables:", 1)[1].split(
        "  gui-visual-examples:", 1
    )[0]
    blanket_visual = workflow.split("  gui-visual-examples:", 1)[1].split(
        "  publish-pr-simulation-evidence:", 1
    )[0]
    realtime_step = tunic_audit.split("      - uses: ./.github/actions/pbd-realtime-diagnostic", 1)[
        1
    ].split("      - uses: ./.github/actions/pbd-tunic-audit", 1)[0]
    production_tunic_steps = tunic_audit.split("      - uses: ./.github/actions/pbd-tunic-audit")[
        1:
    ]
    # Four paired production-profile runs each have their own explicit 600-second cap.
    assert workflow.count("timeout-seconds:") == 11
    assert tunic_audit.count('timeout-seconds: "600"') == 4
    assert workflow.count('timeout-seconds: "240"') == 1
    assert workflow.count('timeout-seconds: "360"') == 3
    assert "(matrix.group == 'core' || matrix.group == 'pytest') && 360 || 120" in workflow
    assert simulation_ladder.count('timeout-seconds: "360"') == 1
    avatar_ladder_step = simulation_ladder.split(
        "test-script: tests/freecad_pbd_avatar_ladder.py", 1
    )[0].rsplit("      - uses: ./.github/actions/freecad-test", 1)[1]
    assert 'timeout-seconds: "180"' in avatar_ladder_step
    avatar_shape_entry = workflow.split("- {case: avatar-shape-editor", 1)[1].split("\n", 1)[0]
    assert 'timeout: "180"' in avatar_shape_entry
    assert "(matrix.group == 'core' || matrix.group == 'pytest') && 360 || 120" in python_validation
    assert turntable_validation.count('timeout-seconds: "360"') == 1
    assert blanket_visual.count('timeout-seconds: "360"') == 1
    assert "timeout-minutes: 10" in blanket_visual
    assert tunic_audit.count("continue-on-error: true") == 1
    assert "continue-on-error: true" in realtime_step
    assert realtime_action.count("continue-on-error: true") == 2
    assert "CLOTH_REALTIME_FRAMES=120" in realtime_action
    assert "tools/ci/validate_realtime_benchmark.py" in realtime_action
    assert len(production_tunic_steps) == 4
    for step in production_tunic_steps:
        assert "id: " in step
        assert "image:" in step
    assert "id: baseline_1_audit" in production_tunic_steps[0]
    assert 'mode: "0"' in production_tunic_steps[0]
    assert "profile-name: baseline-1" in production_tunic_steps[0]
    assert "id: candidate_1_audit" in production_tunic_steps[1]
    assert 'mode: "1"' in production_tunic_steps[1]
    assert "profile-name: candidate-1" in production_tunic_steps[1]
    assert "id: baseline_2_audit" in production_tunic_steps[2]
    assert "profile-name: baseline-2" in production_tunic_steps[2]
    assert "id: candidate_2_audit" in production_tunic_steps[3]
    assert "profile-name: candidate-2" in production_tunic_steps[3]
    assert 'collect-evidence: "true"' in production_tunic_steps[3]
    assert "test-script: tests/freecad_tunic_audit_production.py" in production_action
    assert 'default: "600"' in production_action
    assert "timeout-seconds: ${{ inputs.timeout-seconds }}" in production_action
    assert "PYTHONPATH=/opt/pypbd-openmp-experiment:/workspace" in production_action
    assert "inputs.mode" in production_action
    assert "CLOTH_PBD_SUBSTEPS=16" in production_action
    assert "CLOTH_PBD_COLLISION_TOLERANCE_MM=2.0" in production_action
    assert "compare_pbd_openmp_team_reuse.py" in tunic_audit
    assert "artifacts/pbd-openmp-team-reuse/comparison.json" in tunic_audit
    assert "Report production tunic audit outcome" in tunic_audit
    for step_id in (
        "baseline_1_audit",
        "candidate_1_audit",
        "baseline_2_audit",
        "candidate_2_audit",
    ):
        assert f"steps.{step_id}.outcome" in tunic_audit
    assert "::error title=Paired production audit failed" in tunic_audit
    assert "freecad_application_timeout_seconds" not in workflow
    assert 'default: "120"' in action
    assert "inputs.timeout-seconds" in action
    assert "FREECAD_APPLICATION_TIMEOUT_SECONDS=" in action
    assert 'default: "120"' in container_action
    assert '[ "$timeout_seconds" -lt 1 ]' in container_action, (
        "The container command must reject zero, which disables GNU timeout."
    )
    assert "timeout-seconds must be between 1 and 600" in container_action
    assert "configured_timeout_seconds()" in runner


def test_timeout_contract_is_documented() -> None:
    """The human documentation points to the authoritative configuration."""
    docs = (ROOT / "docs" / "README.md").read_text(encoding="utf-8")
    configuration = (ROOT / "docs" / "developers" / "CI_CONFIGURATION.md").read_text(
        encoding="utf-8"
    )

    assert "CI configuration" in docs, 'Expected "CI configuration" in docs.'
    assert "pyproject.toml" in configuration, 'Expected "pyproject.toml" in configuration.'
    assert "freecad_application_timeout_seconds" in configuration, (
        'Expected "freecad_application_timeout_seconds" in configuration.'
    )
    assert "per-invocation overrides" in configuration, (
        "CI timeout documentation must describe scoped application overrides."
    )
    normalized_configuration = " ".join(configuration.split())
    assert "600-second maximum" in normalized_configuration, (
        "CI timeout documentation must match the validated runner limit."
    )



def test_guarded_rebase_accepts_pytest_only_simulation_gui_source() -> None:
    """Keep historical conflict recovery compatible with the canonical pytest-only module."""
    resolver = (
        ROOT / "tools" / "ci" / "resolve_guarded_rebase_conflicts.sh"
    ).read_text(encoding="utf-8")
    assert "path_import_count not in (0, 1)" in resolver
    assert "path_import_count != bootstrap_count" in resolver
    assert "if 'sys.stdout.write(\"simulation GUI tests passed\\\\n\")' in source:" in resolver
    assert 'elif "import sys\\\\n" in source:' in resolver

    multi_file_case = resolver.split(
        "  elif [[ \"$conflicts\" ==     """The scheduled cleanup has the token needed for gh API reads and deletes."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    cleanup = workflow.split("  maintenance-cleanup:", 1)[1].split("  artifact-budget:", 1)[0]

    assert "GH_TOKEN: ${{ github.token }}" in cleanup, (
        'Expected "GH_TOKEN: ${{ github.token }}" in cleanup.'
    )
    assert "actions: write" in cleanup, 'Expected "actions: write" in cleanup.'
    assert "contents: write" in cleanup, 'Expected "contents: write" in cleanup.'
    assert "packages: write" in cleanup, 'Expected "packages: write" in cleanup.'


def test_one_shot_retention_run_uses_the_configured_hosted_runner() -> None:
    """Run scheduled retention on the configured hosted runner without a watchdog."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    cleanup_activation = (
        "github.event_name == 'push' && github.ref == 'refs/heads/main' && "
        "startsWith(github.event.head_commit.message, 'RUN MAINTENANCE CLEANUP')"
    )
    reserved_activation = cleanup_activation
    readiness = workflow.split("  local_runner_readiness:", 1)[1].split(
        "  pbd_validation_image:", 1
    )[0]
    image = workflow.split("  pbd_validation_image:", 1)[1].split("  diagnostic-pbd-contact:", 1)[0]
    cleanup = workflow.split("  maintenance-cleanup:", 1)[1].split("  artifact-budget:", 1)[0]
    artifact_budget = workflow.split("  artifact-budget:", 1)[1].split("  benchmark:", 1)[0]
    required_gate = workflow.split("  required-validation-gate:", 1)[1]

    assert f"!({reserved_activation})" in readiness
    assert f"!({cleanup_activation})" in image
    assert "runs-on: ${{ fromJSON(inputs.runner_target) }}" in cleanup
    assert "default: '\"ubuntu-latest\"'" in workflow
    assert "self-hosted" not in workflow
    assert "runner_watchdog" not in workflow
    assert (
        "!startsWith(github.event.head_commit.message, 'RUN MAINTENANCE CLEANUP')"
        in artifact_budget
    )
    assert f"!({cleanup_activation})" in required_gate


def test_dead_code_gate_scans_the_full_static_core_inventory() -> None:
    """The dead-code gate must include unchanged modules, not only PR diffs."""
    quality = (ROOT / "tools" / "ci" / "strict_quality.py").read_text(encoding="utf-8")

    assert (
        'QualityCommand("Dead-code contract", (executable, "tools/check_dead_code.py"))' in quality
    )
    assert "xargs -r python tools/check_dead_code.py" not in quality
    assert "changed-python.txt" not in quality


def test_pbd_validation_tag_matches_workflow_dockerfile_hash() -> None:
    """Verify the PBD validation image tag matches the Dockerfile content hash."""
    contents = b"FROM freecad:stable\n"
    assert maintenance_cleanup.pbd_validation_tag(contents) == sha256(contents).hexdigest()[:32], (
        "Expected maintenance_cleanup.pbd_validation_tag(contents) == "
        "sha256(contents).hexdigest()[:32]."
    )


def test_pbd_validation_tag_hashes_the_native_experiment_patch() -> None:
    """The native C++ patch is part of the immutable image identity."""
    dockerfile = b"FROM freecad:experiment\n"
    patch = b"void TimeStepController::positionConstraintProjection() {}\n"
    expected_manifest = (
        f"{sha256(dockerfile).hexdigest()}  docker/freecad-ci/Dockerfile\n"
        f"{sha256(patch).hexdigest()}  docker/freecad-ci/patches/pypbd-openmp-team-reuse.patch\n"
    ).encode()

    assert (
        maintenance_cleanup.pbd_validation_tag(dockerfile, patch)
        == (sha256(expected_manifest).hexdigest()[:32])
    )


def test_dockerfile_tags_for_shas_batches_graphql_queries() -> None:
    """Verify protected Dockerfile tags are resolved in bounded GraphQL batches."""
    contents_by_sha = {
        "1" * 40: b"FROM freecad:one\n",
        "2" * 40: b"FROM freecad:two\n",
        "3" * 40: b"FROM freecad:three\n",
        "4" * 40: b"FROM freecad:four\n",
        "5" * 40: b"FROM freecad:five\n",
    }
    patch_contents_by_sha = {sha: f"native patch for {sha}\n".encode() for sha in contents_by_sha}
    queries = []

    def fake_gh_json(*args: str) -> JsonObject:
        """Return a mock GraphQL response for protected Dockerfile blobs.

        Args:
            args: GitHub CLI request arguments, including the GraphQL query.

        Returns:
            Mapping containing the protected repository blob contents.
        """
        assert args[:3] == ("api", "graphql", "-f"), (
            'Expected args[:3] == ("api", "graphql", "-f").'
        )
        query_arg = args[3]
        assert query_arg.startswith("query="), 'Expected query_arg.startswith("query=").'
        query = query_arg.removeprefix("query=")
        aliases = re.findall(
            r'(file\d+): object\(expression: "([0-9a-f]{40}):docker/freecad-ci/Dockerfile"\)',
            query,
        )
        patch_aliases = re.findall(
            r'(patch\d+): object\(expression: "([0-9a-f]{40}):docker/freecad-ci/patches/pypbd-openmp-team-reuse\.patch"\)',
            query,
        )
        assert bool(aliases), "Expected bool(aliases)."
        assert len(aliases) == len(patch_aliases), (
            "Every protected Dockerfile must be paired with its experiment-patch lookup."
        )
        queries.append(query)
        repository = {
            alias: {"text": contents_by_sha[sha].decode("utf-8")} for alias, sha in aliases
        }
        repository.update(
            {
                alias: {"text": patch_contents_by_sha[sha].decode("utf-8")}
                for alias, sha in patch_aliases
            }
        )
        return {"data": {"repository": repository}}

    tags = maintenance_cleanup.dockerfile_tags_for_shas(
        "owner/repo", set(contents_by_sha), batch_size=2, fetch_json=fake_gh_json
    )

    assert tags == {
        maintenance_cleanup.pbd_validation_tag(contents_by_sha[sha], patch_contents_by_sha[sha])
        for sha in contents_by_sha
    }, "Protected image tags must include the matching native experiment patch."
    assert len(queries) == _EXPECTED_GRAPHQL_BATCH_COUNT, (
        "Expected len(queries) == _EXPECTED_GRAPHQL_BATCH_COUNT."
    )


def test_dockerfile_tags_fail_closed_when_graphql_omits_a_protected_blob() -> None:
    """Reject cleanup when a protected Dockerfile blob is missing.

    Raises:
        AssertionError: If cleanup accepts a missing protected Dockerfile blob.
    """

    def fake_gh_json(*args: str) -> JsonObject:
        """Return a mock GraphQL response for a missing protected Dockerfile blob.

        Args:
            args: GitHub CLI request arguments, including the GraphQL query.

        Returns:
            Response mapping with the queried protected blob.
        """
        assert args[:3] == ("api", "graphql", "-f"), (
            'Expected args[:3] == ("api", "graphql", "-f").'
        )
        return {"data": {"repository": {"file0": None}}}

    try:
        maintenance_cleanup.dockerfile_tags_for_shas(
            "owner/repo", {"1" * 40}, fetch_json=fake_gh_json
        )
    except TypeError as exc:
        assert "Dockerfile content missing" in str(exc), (
            'Expected "Dockerfile content missing" in str(exc).'
        )
    else:
        msg = "missing protected Dockerfile content must fail closed"
        raise AssertionError(msg)


def test_package_cleanup_uses_configured_authenticated_user_package_endpoint() -> None:
    """Use the authenticated user's package endpoint for image cleanup."""
    requested_endpoints: list[str] = []
    deleted_arguments: list[tuple[str, ...]] = []

    def fake_resolve_tags(repo_name: str, protected_shas: set[str]) -> set[str]:
        """Return protected Dockerfile tags for the requested repository state.

        Args:
            repo_name: Repository whose protected Dockerfiles are resolved.
            protected_shas: Commit SHAs that must remain protected.

        Returns:
            Set of tags that identify protected Dockerfile contents.
        """
        assert repo_name == "Uhrendoktor/freecad-cloth", (
            'Expected repo_name == "Uhrendoktor/freecad-cloth".'
        )
        assert protected_shas == {"1" * 40}, 'Expected protected_shas == {"1" * 40}.'
        return {"protected-dockerfile-tag"}

    def fake_load_items(endpoint: str) -> Iterator[JsonObject]:
        """Return mocked API records for the requested endpoint.

        Args:
            endpoint: GitHub API collection endpoint to emulate.

        Returns:
            Iterator over package records from the requested endpoint.

        Raises:
            AssertionError: If the cleanup requests an unexpected package endpoint.
        """
        requested_endpoints.append(endpoint)
        if endpoint == "user/packages/container/freecad-cloth%2Fpbd-validation/versions":
            return iter([])
        msg = f"unexpected package API endpoint: {endpoint}"
        raise AssertionError(msg)

    def fake_delete(*args: str) -> None:
        """Record an attempted GitHub API deletion.

        Args:
            args: Resource deletion arguments supplied by the cleanup routine.
        """
        deleted_arguments.append(args)

    result = maintenance_cleanup.cleanup_pbd_package_versions(
        "Uhrendoktor/freecad-cloth",
        {"1" * 40},
        maintenance_cleanup.epoch("2026-09-15T00:00:00Z"),
        callbacks=maintenance_cleanup.PackageCleanupCallbacks(
            dockerfile_tags_resolver=fake_resolve_tags,
            api_items_loader=fake_load_items,
            delete_resource=fake_delete,
        ),
    )

    assert result["status"] == "passed", 'Expected result["status"] == "passed".'
    assert result["versions_seen"] == 0, 'Expected result["versions_seen"] == 0.'
    assert result["deleted"] == 0, 'Expected result["deleted"] == 0.'
    assert requested_endpoints == [
        "user/packages/container/freecad-cloth%2Fpbd-validation/versions"
    ], (
        "Expected ( requested_endpoints == [ "
        '"user/packages/container/freecad-cloth%2Fpbd-validation/versions" ] ).'
    )
    assert deleted_arguments == [], "Expected deleted_arguments == []."


def test_stale_package_versions_keep_protected_recent_and_unverifiable_versions() -> None:
    """Keep protected, recent and unverifiable package versions out of deletion candidates."""
    versions = [
        {
            "id": 1,
            "created_at": "2026-08-01T00:00:00Z",
            "updated_at": "2026-08-01T00:00:00Z",
            "metadata": {"container": {"tags": ["old-dockerfile-tag"]}},
        },
        {
            "id": 2,
            "created_at": "2026-08-01T00:00:00Z",
            "updated_at": "2026-08-01T00:00:00Z",
            "metadata": {"container": {"tags": ["protected-dockerfile-tag"]}},
        },
        {
            "id": 3,
            "created_at": "2026-08-01T00:00:00Z",
            "updated_at": "2026-10-01T00:00:00Z",
            "metadata": {"container": {"tags": ["recently-updated-tag"]}},
        },
        {"id": 4, "created_at": "2026-08-01T00:00:00Z"},
    ]
    cutoff = 1_789_430_400  # 2026-09-15T00:00:00Z

    stale = maintenance_cleanup.stale_package_versions(
        versions, {"protected-dockerfile-tag"}, cutoff
    )

    assert [version["id"] for version in stale] == [1], (
        'Expected [version["id"] for version in stale] == [1].'
    )


def test_package_cleanup_queries_configured_pbd_versions_without_namespace_listing() -> None:
    """Delete stale package versions using only the configured package endpoint."""
    endpoint = "user/packages/container/freecad-cloth%2Fpbd-validation/versions"
    endpoints: list[str] = []
    deleted: list[tuple[str, ...]] = []

    def fake_resolve_tags(_repo_name: str, _protected_shas: set[str]) -> set[str]:
        """Return a stable protected tag set for this package-cleanup test.

        Args:
            _repo_name: Repository name ignored by this controlled fake.
            _protected_shas: Protected commits ignored by this controlled fake.

        Returns:
            Set containing the single tag kept by the test.
        """
        return {"current-tag"}

    def fake_load_items(requested_endpoint: str) -> Iterator[JsonObject]:
        """Record a request and provide the configured stale package version.

        Args:
            requested_endpoint: API endpoint requested by the cleanup routine.

        Returns:
            Iterator containing the configured stale package version.

        Raises:
            AssertionError: If the cleanup requests an unexpected package endpoint.
        """
        endpoints.append(requested_endpoint)
        if requested_endpoint != endpoint:
            msg = f"unexpected package API endpoint: {requested_endpoint}"
            raise AssertionError(msg)
        return iter(
            [
                {
                    "id": 11,
                    "created_at": "2026-08-01T00:00:00Z",
                    "updated_at": "2026-08-01T00:00:00Z",
                    "metadata": {"container": {"tags": ["old-unreferenced-tag"]}},
                }
            ]
        )

    def fake_delete(*args: str) -> None:
        """Record an attempted deletion of a stale package version.

        Args:
            args: Resource deletion arguments supplied by the cleanup routine.
        """
        deleted.append(args)

    result = maintenance_cleanup.cleanup_pbd_package_versions(
        "example-owner/repo",
        {"protected-sha"},
        maintenance_cleanup.epoch("2026-09-15T00:00:00Z"),
        callbacks=maintenance_cleanup.PackageCleanupCallbacks(
            dockerfile_tags_resolver=fake_resolve_tags,
            api_items_loader=fake_load_items,
            delete_resource=fake_delete,
        ),
    )

    assert endpoints == [endpoint], "Expected endpoints == [endpoint]."
    assert result["status"] == "passed", 'Expected result["status"] == "passed".'
    assert result["versions_seen"] == 1, 'Expected result["versions_seen"] == 1.'
    assert result["deleted"] == 1, 'Expected result["deleted"] == 1.'
    assert deleted == [
        (
            "api",
            "--method",
            "DELETE",
            "user/packages/container/freecad-cloth%2Fpbd-validation/versions/11",
        )
    ], (
        'Expected ( deleted == [ ( "api", "--method", "DELETE", '
        '"user/packages/container/freecad-cloth%2Fpbd-validation/versions/11", ) ] ).'
    )


def test_maintenance_cleanup_paginates_until_a_short_page() -> None:
    """Read all cleanup API pages and stop on the first short page."""
    pages = {
        1: [{"id": 1}, {"id": 2}],
        2: [{"id": 3}],
    }
    requested_pages = []

    def fake_gh_json(*args: str) -> dict[str, list[dict[str, int]]]:
        """Return mock paginated GitHub API responses.

        Args:
            args: GitHub CLI command and endpoint arguments.

        Returns:
            Mapping containing the requested page of integer-ID records.
        """
        endpoint = args[1]
        page = int(endpoint.rsplit("page=", maxsplit=1)[1])
        requested_pages.append(page)
        return {"workflow_runs": pages[page]}

    items = list(
        maintenance_cleanup.paginated_api_items(
            "repos/example/repo/actions/runs?status=completed",
            collection_key="workflow_runs",
            page_size=2,
            fetch_json=fake_gh_json,
        )
    )

    assert items == [{"id": 1}, {"id": 2}, {"id": 3}], (
        'Expected items == [{"id": 1}, {"id": 2}, {"id": 3}].'
    )
    assert requested_pages == [1, 2], "Expected requested_pages == [1, 2]."


def test_maintenance_cleanup_prefers_committer_date_for_branch_activity() -> None:
    """Prefer a commit's committer date when determining branch activity age."""
    commit_data: JsonObject = {
        "author": {"date": "2020-01-01T00:00:00Z"},
        "committer": {"date": "2026-10-01T00:00:00Z"},
    }

    activity = maintenance_cleanup.branch_activity_epoch(commit_data)
    cutoff = maintenance_cleanup.epoch("2026-09-26T00:00:00Z")

    assert activity is not None, "Expected activity to be present."
    assert activity > cutoff, "Expected activity > cutoff."


def test_maintenance_cleanup_falls_back_to_author_date_when_needed() -> None:
    """Use the author date when the committer date cannot be parsed."""
    commit_data: JsonObject = {"author": {"date": "2026-10-01T00:00:00Z"}}

    assert maintenance_cleanup.branch_activity_epoch(commit_data) == maintenance_cleanup.epoch(
        "2026-10-01T00:00:00Z"
    ), (
        "Expected ( maintenance_cleanup.branch_activity_epoch(commit_data) == "
        'maintenance_cleanup.epoch( "2026-10-01T00:00:00Z" ) ).'
    )


def test_branch_activity_epochs_resolve_unique_heads_in_bounded_batches() -> None:
    """Resolve unique commit heads in bounded GraphQL batches."""
    dates_by_sha: dict[str, dict[str, str | None]] = {
        "1" * 40: {
            "committedDate": "2026-07-01T00:00:00Z",
            "authoredDate": "2026-06-30T00:00:00Z",
        },
        "2" * 40: {
            "committedDate": "2026-08-01T00:00:00Z",
            "authoredDate": "2026-07-31T00:00:00Z",
        },
        "3" * 40: {
            "committedDate": "2026-09-01T00:00:00Z",
            "authoredDate": "2026-08-31T00:00:00Z",
        },
        "4" * 40: {
            "committedDate": "2026-10-01T00:00:00Z",
            "authoredDate": "2026-09-30T00:00:00Z",
        },
        "5" * 40: {
            "committedDate": None,
            "authoredDate": "2026-10-05T00:00:00Z",
        },
    }
    query_batches: list[str] = []

    def fake_gh_json(*args: str) -> JsonObject:
        """Return mocked commit activity data for a batch query.

        Args:
            args: GitHub CLI command and GraphQL query arguments.

        Returns:
            Mapping from query aliases to commit date objects.
        """
        assert args[:3] == ("api", "graphql", "-f"), (
            'Expected args[:3] == ("api", "graphql", "-f").'
        )
        query_arg = args[3]
        assert query_arg.startswith("query="), 'Expected query_arg.startswith("query=").'
        query = query_arg.removeprefix("query=")
        aliases = re.findall(r'(commit\d+): object\(expression: "([0-9a-f]{40})"\)', query)
        assert bool(aliases), "Expected bool(aliases)."
        query_batches.append(query)
        repository_data: JsonObject = {alias: dates_by_sha[sha] for alias, sha in aliases}
        return {"data": {"repository": repository_data}}

    shas = set(dates_by_sha)
    activities = maintenance_cleanup.branch_activity_epochs(
        "owner/repo", shas, batch_size=2, fetch_json=fake_gh_json
    )

    assert activities == {
        "1" * 40: maintenance_cleanup.epoch("2026-07-01T00:00:00Z"),
        "2" * 40: maintenance_cleanup.epoch("2026-08-01T00:00:00Z"),
        "3" * 40: maintenance_cleanup.epoch("2026-09-01T00:00:00Z"),
        "4" * 40: maintenance_cleanup.epoch("2026-10-01T00:00:00Z"),
        "5" * 40: maintenance_cleanup.epoch("2026-10-05T00:00:00Z"),
    }, (
        'Expected ( activities == { "1" * 40: '
        'maintenance_cleanup.epoch("2026-07-01T00:00:00Z"), "2" * 40: '
        'maintenance_cleanup.epoch("2026-08-01T00:00:00Z"), "3" * 40: '
        'maintenance_cleanup.epoch("2026-09-01T00:00:00Z"), "4" * 40: '
        'maintenance_cleanup.epoch("2026-10-01T00:00:00Z"), "5" * 40: '
        'maintenance_cleanup.epoch("2026-10-05T00:00:00Z"), } ).'
    )
    assert len(query_batches) == _EXPECTED_GRAPHQL_BATCH_COUNT, (
        "Expected len(query_batches) == _EXPECTED_GRAPHQL_BATCH_COUNT."
    )


def test_branch_activity_epochs_fail_closed_when_a_commit_is_missing() -> None:
    """Fail closed when a requested branch commit has no activity record.

    Raises:
        AssertionError: If missing commit activity is accepted.
    """

    def fake_gh_json(*args: str) -> JsonObject:
        """Return a mock response that omits a requested commit object.

        Args:
            args: GitHub CLI command and GraphQL query arguments.

        Returns:
            Mapping whose queried alias does not contain commit data.
        """
        assert args[:3] == ("api", "graphql", "-f"), (
            'Expected args[:3] == ("api", "graphql", "-f").'
        )
        return {"data": {"repository": {"commit0": None}}}

    try:
        maintenance_cleanup.branch_activity_epochs(
            "owner/repo", {"1" * 40}, fetch_json=fake_gh_json
        )
    except TypeError as exc:
        assert "commit activity missing" in str(exc), (
            'Expected "commit activity missing" in str(exc).'
        )
    else:
        msg = "missing branch activity must fail closed"
        raise AssertionError(msg)


def test_closed_pr_head_lookup_matches_only_unchanged_same_repo_heads() -> None:
    """Match closed pull requests only to unchanged heads in the same repository."""
    cutoff = maintenance_cleanup.epoch("2026-10-01T00:00:00Z")
    activity = {
        "1" * 40: maintenance_cleanup.epoch("2026-10-10T00:00:00Z"),
        "2" * 40: maintenance_cleanup.epoch("2026-10-10T00:00:00Z"),
        "3" * 40: maintenance_cleanup.epoch("2026-10-10T00:00:00Z"),
        "4" * 40: maintenance_cleanup.epoch("2026-10-10T00:00:00Z"),
    }
    branches: list[JsonObject] = [
        {"name": "main", "protected": True, "commit": {"sha": "1" * 40}},
        {
            "name": "simulation-evidence/pr-2500",
            "protected": False,
            "commit": {"sha": "2" * 40},
        },
        {
            "name": "fix/closed-pr-head",
            "protected": False,
            "commit": {"sha": "1" * 40},
        },
        {
            "name": "fix/recent-unsubmitted-work",
            "protected": False,
            "commit": {"sha": "3" * 40},
        },
        {
            "name": "docs/screenshots",
            "protected": False,
            "commit": {"sha": "4" * 40},
        },
    ]
    endpoints: list[str] = []

    def fake_load_items(endpoint: str) -> Iterator[JsonObject]:
        """Return mock closed pull requests for the supplied API endpoint.

        Args:
            endpoint: GitHub pull-request listing endpoint to emulate.

        Returns:
            Iterator over mock pull-request records.
        """
        endpoints.append(endpoint)
        if endpoint.endswith("head=owner:fix%2Fclosed-pr-head"):
            return iter(
                [
                    {
                        "state": "closed",
                        "head": {
                            "ref": "fix/closed-pr-head",
                            "sha": "1" * 40,
                            "repo": {"full_name": "owner/repo"},
                        },
                    }
                ]
            )
        return iter([])

    lookup = maintenance_cleanup.ClosedPullRequestLookup(
        "owner/repo", set(), "main", activity, cutoff, set()
    )
    matched = maintenance_cleanup.closed_pr_head_shas_by_branch(
        branches, lookup, api_items_loader=fake_load_items
    )

    assert matched == {"fix/closed-pr-head": {"1" * 40}}, (
        'Expected matched == {"fix/closed-pr-head": {"1" * 40}}.'
    )
    assert endpoints == [
        "repos/owner/repo/pulls?state=closed&head=owner:fix%2Fclosed-pr-head",
        "repos/owner/repo/pulls?state=closed&head=owner:fix%2Frecent-unsubmitted-work",
    ], (
        "Expected ( endpoints == [ "
        '"repos/owner/repo/pulls?state=closed&head=owner:fix%2Fclosed-pr-head", '
        '"repos/owner/repo/pulls?state=closed&head=owner:fix%2Frecent-unsubmitted-wor'
        'k", ] ).'
    )


def test_stale_unprotected_branches_cover_all_namespaces_and_preserve_live_refs() -> None:
    """Keep live and protected references while selecting stale unprotected branches."""
    cutoff = maintenance_cleanup.epoch("2026-10-01T00:00:00Z")
    branches: list[JsonObject] = [
        {
            "name": "main",
            "protected": True,
            "commit": {"sha": "1" * 40},
        },
        {
            "name": "simulation-evidence/pr-2500",
            "protected": False,
            "commit": {"sha": "2" * 40},
        },
        {
            "name": "simulation-evidence/pr-2847",
            "protected": False,
            "commit": {"sha": "9" * 40},
        },
        {
            "name": "fix/old-closed-work",
            "protected": False,
            "commit": {"sha": "3" * 40},
        },
        {
            "name": "agent/open-pr",
            "protected": False,
            "commit": {"sha": "4" * 40},
        },
        {
            "name": "fix/recent-work",
            "protected": False,
            "commit": {"sha": "5" * 40},
        },
        {
            "name": "release/protected-by-github",
            "protected": True,
            "commit": {"sha": "6" * 40},
        },
        {
            "name": "docs/unverifiable",
            "protected": False,
            "commit": {"sha": "7" * 40},
        },
        {
            "name": "maintenance/old-closed-work",
            "protected": False,
            "commit": {"sha": "8" * 40},
        },
        {
            "name": "docs/screenshots",
            "protected": False,
            "commit": {"sha": "a" * 40},
        },
    ]
    activity = {
        "2" * 40: maintenance_cleanup.epoch("2026-07-01T00:00:00Z"),
        "3" * 40: maintenance_cleanup.epoch("2026-08-01T00:00:00Z"),
        "4" * 40: maintenance_cleanup.epoch("2026-08-15T00:00:00Z"),
        "5" * 40: maintenance_cleanup.epoch("2026-10-10T00:00:00Z"),
        "6" * 40: maintenance_cleanup.epoch("2026-06-01T00:00:00Z"),
        "8" * 40: maintenance_cleanup.epoch("2026-06-15T00:00:00Z"),
        "9" * 40: maintenance_cleanup.epoch("2026-07-01T00:00:00Z"),
        "a" * 40: maintenance_cleanup.epoch("2026-06-01T00:00:00Z"),
    }

    retention = maintenance_cleanup.BranchRetentionPolicy(activity, cutoff, {}, {2847})
    stale = maintenance_cleanup.stale_unprotected_branches(
        branches, {"agent/open-pr"}, "main", retention
    )

    assert [branch["name"] for branch in stale] == [
        "maintenance/old-closed-work",
        "simulation-evidence/pr-2500",
        "fix/old-closed-work",
    ], (
        'Expected ( [branch["name"] for branch in stale] == [ '
        '"maintenance/old-closed-work", "simulation-evidence/pr-2500", "fix/old-closed-work", ] ).'
    )


def test_workflow_run_cap_deletes_oldest_completed_runs_and_keeps_newest_ten() -> None:
    """Prune only the oldest completed runs until ten remain."""
    runs = [
        {"id": run_id, "created_at": f"2026-10-{run_id:02d}T00:00:00Z"} for run_id in range(1, 13)
    ]
    deleted_paths: list[str] = []
    result = maintenance_cleanup.cleanup_workflow_runs_to_cap(
        "owner/repo",
        keep=10,
        now=maintenance_cleanup.datetime(2026, 11, 16, tzinfo=maintenance_cleanup.UTC),
        total_count_loader=lambda *_args: {"total_count": 12},
        completed_runs_loader=lambda _repo, _cutoff: runs,
        delete_resource=lambda *_args: deleted_paths.append(str(_args[-1])),
    )
    deleted_ids = sorted(int(path.rsplit("/", maxsplit=1)[1]) for path in deleted_paths)
    assert deleted_ids == [1, 2]
    assert result == {
        "total_before": 12,
        "keep": 10,
        "deleted": 2,
        "remaining_estimate": 10,
        "pending": 0,
    }


def test_workflow_run_cap_reserves_slot_for_current_cleanup_run() -> None:
    """Leave nine completed runs so the current cleanup workflow becomes number ten."""
    runs = [
        {"id": run_id, "created_at": f"2026-10-{run_id:02d}T00:00:00Z"} for run_id in range(1, 13)
    ]
    deleted_paths: list[str] = []
    result = maintenance_cleanup.cleanup_workflow_runs_to_cap(
        "owner/repo",
        keep=9,
        now=maintenance_cleanup.datetime(2026, 11, 16, tzinfo=maintenance_cleanup.UTC),
        total_count_loader=lambda *_args: {"total_count": 12},
        completed_runs_loader=lambda _repo, _cutoff: runs,
        delete_resource=lambda *_args: deleted_paths.append(str(_args[-1])),
    )
    deleted_ids = sorted(int(path.rsplit("/", maxsplit=1)[1]) for path in deleted_paths)
    assert deleted_ids == [1, 2, 3]
    assert result["remaining_estimate"] == 9


def test_workflow_run_cap_does_not_delete_when_completed_inventory_is_within_ten() -> None:
    """A completed-run inventory already within the cap is left untouched."""
    deleted_paths: list[str] = []
    result = maintenance_cleanup.cleanup_workflow_runs_to_cap(
        "owner/repo",
        total_count_loader=lambda *_args: {"total_count": 10},
        completed_runs_loader=lambda _repo, _cutoff: [],
        delete_resource=lambda *_args: deleted_paths.append(str(_args[-1])),
    )
    assert result["deleted"] == 0
    assert result["remaining_estimate"] == 10
    assert deleted_paths == []


def test_maintenance_cleanup_filters_and_orders_runs_before_cutoff() -> None:
    """Filter completed workflow runs by cutoff and preserve chronological ordering."""
    runs = [
        {"id": 3, "created_at": "2026-10-01T00:00:00Z"},
        {"id": 1, "created_at": "2026-08-01T00:00:00Z"},
        {"id": 2, "created_at": "2026-09-01T00:00:00Z"},
    ]
    cutoff = maintenance_cleanup.epoch("2026-09-15T00:00:00Z")

    stale = maintenance_cleanup.stale_completed_runs(runs, cutoff)

    assert [run["id"] for run in stale] == [1, 2], (
        'Expected [run["id"] for run in stale] == [1, 2].'
    )


def test_ruff_covers_every_tracked_python_file_without_auto_fixing() -> None:
    """Pass every tracked Python source and stub to read-only Ruff commands under reviewed rules."""
    # The functional FreeCAD container is an exported tree without .git metadata;
    # test command construction against a representative tracked-source inventory.
    tracked_files = ("freecad_cloth/common/JsonTypes.py", "tests/test_ci_configuration.py")
    executable = Path("/quality/venv/bin/python")
    commands = quality_commands(executable, tracked_files)
    format_command = next(command for command in commands if command.label == "Ruff format")
    lint_command = next(command for command in commands if command.label == "Ruff lint")
    require(
        condition=bool(tracked_files) and len(tracked_files) == len(set(tracked_files)),
        message="The strict runner must collect a non-empty, duplicate-free tracked Python inventory.",
    )
    require(
        condition=all(path.endswith((".py", ".pyi")) for path in tracked_files),
        message="The tracked Python inventory must contain only .py and .pyi files.",
    )
    require(
        condition=format_command.arguments
        == (str(executable), "-m", "ruff", "format", "--check", *tracked_files),
        message="Ruff formatting must check all tracked Python source and stubs without modifying them.",
    )
    require(
        condition=lint_command.arguments
        == (str(executable), "-m", "ruff", "check", *tracked_files),
        message="Ruff lint must check all tracked Python source and stubs without auto-fixing.",
    )
    assert_reviewed_ruff_policy(ROOT / "pyproject.toml")


def test_pyright_uses_the_reviewed_staged_production_inventory() -> None:
    """Keep standard analysis broad within reviewed core paths and strict on solver kernels."""
    config = json.loads((ROOT / "pyrightconfig.json").read_text(encoding="utf-8"))
    require(
        condition=config.get("include") == list(PYRIGHT_EXPECTED_INCLUDE),
        message="Pyright include inventory differs from reviewed production modules.",
    )
    require(
        condition=config.get("exclude") == list(PYRIGHT_EXPECTED_EXCLUDE),
        message="Pyright exclusions differ from documented dynamic host adapters.",
    )
    require(
        condition=config.get("strict") == list(PYRIGHT_EXPECTED_STRICT),
        message="Only the three deterministic simulation kernels may remain globally strict.",
    )
    require(
        condition=config.get("typeCheckingMode") == "standard",
        message="Pyright standard mode is the reviewed default outside the strict simulation core.",
    )
    require(
        condition=config.get("reportMissingImports") == "none"
        and config.get("reportMissingModuleSource") == "none",
        message="Pyright import diagnostics must follow the reviewed host-boundary profile.",
    )
    quality_runner = (ROOT / "tools" / "ci" / "strict_quality.py").read_text(encoding="utf-8")
    require(
        condition='QualityCommand("Pyright production inventory", ("pyright", "-p", "pyrightconfig.json"))'
        in quality_runner,
        message="The canonical strict-quality runner must retain one blocking Pyright profile.",
    )
    require(
        condition='"Typed simulation core"' in quality_runner,
        message="The ty core gate must remain independently blocking.",
    )


def test_ty_warning_diagnostics_remain_blocking() -> None:
    """Keep warning-level ty diagnostics fatal for the curated simulation core."""
    config = TY_CONFIG.read_text(encoding="utf-8")
    require(condition=ty_warnings_are_blocking(config), message="ty warnings must fail validation.")
    tampered = config.replace("error-on-warning = true", "error-on-warning = false")
    require(
        condition=not ty_warnings_are_blocking(tampered),
        message="Disabling ty warning failures must be detected.",
    )


def test_readme_gallery_uses_bounded_fit_steps_without_raising_freecad_timeout() -> None:
    """Verify the main-only gallery generation keeps a bounded avatar fitting budget."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    gallery_job = workflow.split("  gui-documentation-assets:", maxsplit=1)[1].split(
        "  publish-readme-turntables:", maxsplit=1
    )[0]
    gallery_invocation = gallery_job.split(
        "log-file: artifacts/avatar-documentation-progress.log", maxsplit=1
    )[1].split("      - uses:", maxsplit=1)[0]

    require(
        condition="CLOTH_AVATAR_SCREENSHOT_MODE=documentation" in gallery_invocation,
        message="Documentation gallery invocation must select documentation capture mode.",
    )
    require(
        condition=(
            "FREECAD_CLOTH_ANNY_FIT_STEPS=${{ env.CLOTH_DOC_AVATAR_FIT_STEPS }}"
            in gallery_invocation
        ),
        message="Documentation gallery must use the bounded fit-step environment value.",
    )
    require(
        condition="CLOTH_DOC_AVATAR_FIT_STEPS:" in workflow,
        message="Workflow must declare the documentation fit-step budget.",
    )
    require(
        condition="FREECAD_CLOTH_ANNY_FIT_STEPS=18" not in gallery_invocation,
        message="Documentation gallery must not override the fit-step budget with 18.",
    )
    require(
        condition="freecad_application_timeout_seconds" not in gallery_job,
        message="Gallery generation must not override the shared FreeCAD application timeout.",
    )
    require(
        condition="timeout-minutes: 12" in gallery_job,
        message="Gallery generation must retain its bounded 12-minute job timeout.",
    )


def test_pr_simulation_evidence_uses_layered_outfit_acceptance_artifact() -> None:
    """PR review evidence must come from the validated layered outfit, not the tunic demo."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    action = (ROOT / ".github" / "actions" / "publish-visual-evidence" / "action.yml").read_text(
        encoding="utf-8"
    )
    publisher = (ROOT / "tools" / "ci" / "publish_pr_simulation_evidence.py").read_text(
        encoding="utf-8"
    )
    job = workflow.split("  publish-pr-simulation-evidence:\n", maxsplit=1)[1].split(
        "\n  find-validation-artifacts:", maxsplit=1
    )[0]

    assert "needs: [agent-quality, gui-simple]" in job
    assert "needs.gui-simple.result == 'success'" in job
    assert "needs.gui-tunic-visual" not in job
    assert "uses: ./.github/actions/publish-visual-evidence" in job
    layered_outfit = workflow.split("  gui-simple:", 1)[1].split("  gui-tunic-visual:", 1)[0]
    assert "timeout-minutes: 15" in layered_outfit
    assert (
        'timeout: "360"'
        in layered_outfit.split("case: simulation-quality", 1)[1].split("case: layered-outfit", 1)[
            0
        ]
    )
    assert 'timeout: "600"' in layered_outfit.split("case: layered-outfit", 1)[1]
    assert 'timeout: "600"' in layered_outfit
    assert "name: layered-outfit-acceptance" in action
    assert "path: layered-outfit" in action
    assert 'review_root = Path("layered-outfit")' in publisher
    assert 'review_root = Path("tunic")' not in publisher


def test_blanket_artifact_preserves_example_directory_for_gif_publisher() -> None:
    """The publisher rebuilds the blanket GIF from frames under blanket-example/."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    blanket_job = workflow.split("  gui-visual-examples:\n", maxsplit=1)[1].split(
        "\n  publish-pr-simulation-evidence:", maxsplit=1
    )[0]

    # Keep the generated-directory prefix outside the upload wildcard so the
    # artifact ZIP retains blanket-example/motion-*.png rather than flattening it.
    assert "artifact-path: docs/images/generated/**" in blanket_job, (
        'Expected "artifact-path: docs/images/generated/**" in blanket_job.'
    )
    assert "artifact-path: docs/images/generated/blanket-example/**" not in blanket_job, (
        'Expected "artifact-path: docs/images/generated/blanket-example/**" not in blanket_job.'
    )


def test_ruff_command_parser_accepts_standalone_run_fields() -> None:
    """Accept YAML inline run fields and a standalone multiline Ruff command."""
    workflow = f"run: {RUFF_COMMANDS[0]}\n"
    assert missing_ruff_commands(workflow) == (), (
        "The pinned strict-quality runner must be recognized as the Ruff gate."
    )


def test_ruff_command_parser_rejects_and_chained_commands() -> None:
    """Reject a Ruff command chained with another shell expression."""
    workflow = f"run: {RUFF_COMMANDS[0]} && true\n"
    assert missing_ruff_commands(workflow) == RUFF_COMMANDS, (
        "Only the chained Ruff command must be reported missing."
    )


def test_pyright_coverage_contract_rejects_narrowed_or_weakened_scope() -> None:
    """Reject drift from the reviewed staged Pyright inventory and host-boundary policy."""
    config = json.loads(PYRIGHT_CONFIG.read_text(encoding="utf-8"))
    config["include"] = ["freecad_cloth"]
    require(
        condition=pyright_coverage_contract_violations(json.dumps(config))
        == ("<Pyright include scope differs from the reviewed inventory>",),
        message="The selected production inventory must not be narrowed or replaced.",
    )

    config = json.loads(PYRIGHT_CONFIG.read_text(encoding="utf-8"))
    config["exclude"] = ["tests"]
    require(
        condition=pyright_coverage_contract_violations(json.dumps(config))
        == ("<Pyright exclude scope differs from the reviewed inventory>",),
        message="Dynamic host exclusions must remain limited to the reviewed paths.",
    )

    config = json.loads(PYRIGHT_CONFIG.read_text(encoding="utf-8"))
    config["typeCheckingMode"] = "strict"
    require(
        condition=pyright_coverage_contract_violations(json.dumps(config))
        == ("<Pyright default mode must remain standard outside the strict core>",),
        message="Only the curated simulation core uses strict Pyright mode.",
    )

    config = json.loads(PYRIGHT_CONFIG.read_text(encoding="utf-8"))
    config["reportMissingImports"] = "warning"
    require(
        condition=pyright_coverage_contract_violations(json.dumps(config))
        == ("<Pyright missing-import policy differs from the reviewed host boundary>",),
        message="The reviewed host boundary must retain blocking missing-import diagnostics.",
    )

    config = json.loads(PYRIGHT_CONFIG.read_text(encoding="utf-8"))
    config["reportMissingModuleSource"] = "warning"
    require(
        condition=pyright_coverage_contract_violations(json.dumps(config))
        == ("<Pyright missing-module-source policy differs from the reviewed host boundary>",),
        message="The reviewed host boundary must retain its explicit missing-module policy.",
    )


def test_new_python_modules_must_be_explicitly_reviewed_for_pyright() -> None:
    """Require new production modules to enter the reviewed inventory or an explicit host exclusion."""
    config = PYRIGHT_CONFIG.read_text(encoding="utf-8")
    included = (
        "freecad_cloth/common/new_model.py",
        "freecad_cloth/shared/new_contract.py",
        "tools/ci/repository_paths.py",
    )
    require(
        condition=pyright_coverage_contract_violations(config, included) == (),
        message="Existing reviewed directory coverage must include new modules inside its selected paths.",
    )
    uncovered = ("freecad_cloth/avatar/NewFeature.py",)
    require(
        condition=pyright_coverage_contract_violations(config, uncovered)
        == (
            "<new Python module is outside Pyright include/exclude scope: freecad_cloth/avatar/NewFeature.py>",
        ),
        message="New production modules outside the reviewed Pyright inventory require deliberate inclusion.",
    )


def test_typecheck_and_policy_commands_must_be_standalone() -> None:
    """Detect removed or shell-chained blocking quality commands."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    assert missing_typecheck_commands(workflow) == (), (
        "The Pyright gate must be a standalone blocking command."
    )
    assert missing_python_policy_commands(workflow) == (), (
        "The source-rewriting gate must be a standalone blocking command."
    )
    chained_typecheck = f"lint-imports && {TYPECHECK_COMMANDS[0]}"
    assert missing_typecheck_commands(chained_typecheck) == TYPECHECK_COMMANDS, (
        "A chained Pyright command must be treated as missing."
    )
    assert missing_python_policy_commands("") == PYTHON_POLICY_COMMANDS, (
        "Removing the pinned quality runner must be detected for both Python policies."
    )
    commands = {
        command.label: command.arguments for command in quality_commands(Path("python"), ())
    }
    assert commands["Source-rewriting policy"][-1] == "tools/ci/check_no_source_rewriting.py"
    assert commands["Python documentation contract"][-1] == "tools/check_documentation_contract.py"
    assert commands["Pyright production inventory"] == ("pyright", "-p", "pyrightconfig.json")
    assert commands["Ruff format"][1:5] == ("-m", "ruff", "format", "--check")
    assert commands["Ruff lint"][1:4] == ("-m", "ruff", "check")


def test_ruff_precommit_hook_matches_the_project_dev_pin() -> None:
    """The CLI and pre-commit hook must run the same Ruff release."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dev_requirements = pyproject["project"]["optional-dependencies"]["dev"]
    ruff_requirement = next(item for item in dev_requirements if item.startswith("ruff=="))
    project_version = ruff_requirement.removeprefix("ruff==")

    precommit = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    ruff_hook = precommit.split(
        "  - repo: https://github.com/astral-sh/ruff-pre-commit\n", maxsplit=1
    )[1].split("\n\n", maxsplit=1)[0]
    match = re.search(r"(?m)^    rev: v([^\s]+)$", ruff_hook)
    assert match is not None
    assert match.group(1) == project_version
freecad_cloth/pattern/PatternTopologyRepairGui.py",
        1,
    )[1].split('if len(sim.splitlines()) < 150:', 1)[0]
    assert "origin/main:tests/test_simulation_gui.py" not in multi_file_case



def test_maintenance_cleanup_receives_github_cli_token() -> None:
    """The scheduled cleanup has the token needed for gh API reads and deletes."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    cleanup = workflow.split("  maintenance-cleanup:", 1)[1].split("  artifact-budget:", 1)[0]

    assert "GH_TOKEN: ${{ github.token }}" in cleanup, (
        'Expected "GH_TOKEN: ${{ github.token }}" in cleanup.'
    )
    assert "actions: write" in cleanup, 'Expected "actions: write" in cleanup.'
    assert "contents: write" in cleanup, 'Expected "contents: write" in cleanup.'
    assert "packages: write" in cleanup, 'Expected "packages: write" in cleanup.'


def test_one_shot_retention_run_uses_the_configured_hosted_runner() -> None:
    """Run scheduled retention on the configured hosted runner without a watchdog."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    cleanup_activation = (
        "github.event_name == 'push' && github.ref == 'refs/heads/main' && "
        "startsWith(github.event.head_commit.message, 'RUN MAINTENANCE CLEANUP')"
    )
    reserved_activation = cleanup_activation
    readiness = workflow.split("  local_runner_readiness:", 1)[1].split(
        "  pbd_validation_image:", 1
    )[0]
    image = workflow.split("  pbd_validation_image:", 1)[1].split("  diagnostic-pbd-contact:", 1)[0]
    cleanup = workflow.split("  maintenance-cleanup:", 1)[1].split("  artifact-budget:", 1)[0]
    artifact_budget = workflow.split("  artifact-budget:", 1)[1].split("  benchmark:", 1)[0]
    required_gate = workflow.split("  required-validation-gate:", 1)[1]

    assert f"!({reserved_activation})" in readiness
    assert f"!({cleanup_activation})" in image
    assert "runs-on: ${{ fromJSON(inputs.runner_target) }}" in cleanup
    assert "default: '\"ubuntu-latest\"'" in workflow
    assert "self-hosted" not in workflow
    assert "runner_watchdog" not in workflow
    assert (
        "!startsWith(github.event.head_commit.message, 'RUN MAINTENANCE CLEANUP')"
        in artifact_budget
    )
    assert f"!({cleanup_activation})" in required_gate


def test_dead_code_gate_scans_the_full_static_core_inventory() -> None:
    """The dead-code gate must include unchanged modules, not only PR diffs."""
    quality = (ROOT / "tools" / "ci" / "strict_quality.py").read_text(encoding="utf-8")

    assert (
        'QualityCommand("Dead-code contract", (executable, "tools/check_dead_code.py"))' in quality
    )
    assert "xargs -r python tools/check_dead_code.py" not in quality
    assert "changed-python.txt" not in quality


def test_pbd_validation_tag_matches_workflow_dockerfile_hash() -> None:
    """Verify the PBD validation image tag matches the Dockerfile content hash."""
    contents = b"FROM freecad:stable\n"
    assert maintenance_cleanup.pbd_validation_tag(contents) == sha256(contents).hexdigest()[:32], (
        "Expected maintenance_cleanup.pbd_validation_tag(contents) == "
        "sha256(contents).hexdigest()[:32]."
    )


def test_pbd_validation_tag_hashes_the_native_experiment_patch() -> None:
    """The native C++ patch is part of the immutable image identity."""
    dockerfile = b"FROM freecad:experiment\n"
    patch = b"void TimeStepController::positionConstraintProjection() {}\n"
    expected_manifest = (
        f"{sha256(dockerfile).hexdigest()}  docker/freecad-ci/Dockerfile\n"
        f"{sha256(patch).hexdigest()}  docker/freecad-ci/patches/pypbd-openmp-team-reuse.patch\n"
    ).encode()

    assert (
        maintenance_cleanup.pbd_validation_tag(dockerfile, patch)
        == (sha256(expected_manifest).hexdigest()[:32])
    )


def test_dockerfile_tags_for_shas_batches_graphql_queries() -> None:
    """Verify protected Dockerfile tags are resolved in bounded GraphQL batches."""
    contents_by_sha = {
        "1" * 40: b"FROM freecad:one\n",
        "2" * 40: b"FROM freecad:two\n",
        "3" * 40: b"FROM freecad:three\n",
        "4" * 40: b"FROM freecad:four\n",
        "5" * 40: b"FROM freecad:five\n",
    }
    patch_contents_by_sha = {sha: f"native patch for {sha}\n".encode() for sha in contents_by_sha}
    queries = []

    def fake_gh_json(*args: str) -> JsonObject:
        """Return a mock GraphQL response for protected Dockerfile blobs.

        Args:
            args: GitHub CLI request arguments, including the GraphQL query.

        Returns:
            Mapping containing the protected repository blob contents.
        """
        assert args[:3] == ("api", "graphql", "-f"), (
            'Expected args[:3] == ("api", "graphql", "-f").'
        )
        query_arg = args[3]
        assert query_arg.startswith("query="), 'Expected query_arg.startswith("query=").'
        query = query_arg.removeprefix("query=")
        aliases = re.findall(
            r'(file\d+): object\(expression: "([0-9a-f]{40}):docker/freecad-ci/Dockerfile"\)',
            query,
        )
        patch_aliases = re.findall(
            r'(patch\d+): object\(expression: "([0-9a-f]{40}):docker/freecad-ci/patches/pypbd-openmp-team-reuse\.patch"\)',
            query,
        )
        assert bool(aliases), "Expected bool(aliases)."
        assert len(aliases) == len(patch_aliases), (
            "Every protected Dockerfile must be paired with its experiment-patch lookup."
        )
        queries.append(query)
        repository = {
            alias: {"text": contents_by_sha[sha].decode("utf-8")} for alias, sha in aliases
        }
        repository.update(
            {
                alias: {"text": patch_contents_by_sha[sha].decode("utf-8")}
                for alias, sha in patch_aliases
            }
        )
        return {"data": {"repository": repository}}

    tags = maintenance_cleanup.dockerfile_tags_for_shas(
        "owner/repo", set(contents_by_sha), batch_size=2, fetch_json=fake_gh_json
    )

    assert tags == {
        maintenance_cleanup.pbd_validation_tag(contents_by_sha[sha], patch_contents_by_sha[sha])
        for sha in contents_by_sha
    }, "Protected image tags must include the matching native experiment patch."
    assert len(queries) == _EXPECTED_GRAPHQL_BATCH_COUNT, (
        "Expected len(queries) == _EXPECTED_GRAPHQL_BATCH_COUNT."
    )


def test_dockerfile_tags_fail_closed_when_graphql_omits_a_protected_blob() -> None:
    """Reject cleanup when a protected Dockerfile blob is missing.

    Raises:
        AssertionError: If cleanup accepts a missing protected Dockerfile blob.
    """

    def fake_gh_json(*args: str) -> JsonObject:
        """Return a mock GraphQL response for a missing protected Dockerfile blob.

        Args:
            args: GitHub CLI request arguments, including the GraphQL query.

        Returns:
            Response mapping with the queried protected blob.
        """
        assert args[:3] == ("api", "graphql", "-f"), (
            'Expected args[:3] == ("api", "graphql", "-f").'
        )
        return {"data": {"repository": {"file0": None}}}

    try:
        maintenance_cleanup.dockerfile_tags_for_shas(
            "owner/repo", {"1" * 40}, fetch_json=fake_gh_json
        )
    except TypeError as exc:
        assert "Dockerfile content missing" in str(exc), (
            'Expected "Dockerfile content missing" in str(exc).'
        )
    else:
        msg = "missing protected Dockerfile content must fail closed"
        raise AssertionError(msg)


def test_package_cleanup_uses_configured_authenticated_user_package_endpoint() -> None:
    """Use the authenticated user's package endpoint for image cleanup."""
    requested_endpoints: list[str] = []
    deleted_arguments: list[tuple[str, ...]] = []

    def fake_resolve_tags(repo_name: str, protected_shas: set[str]) -> set[str]:
        """Return protected Dockerfile tags for the requested repository state.

        Args:
            repo_name: Repository whose protected Dockerfiles are resolved.
            protected_shas: Commit SHAs that must remain protected.

        Returns:
            Set of tags that identify protected Dockerfile contents.
        """
        assert repo_name == "Uhrendoktor/freecad-cloth", (
            'Expected repo_name == "Uhrendoktor/freecad-cloth".'
        )
        assert protected_shas == {"1" * 40}, 'Expected protected_shas == {"1" * 40}.'
        return {"protected-dockerfile-tag"}

    def fake_load_items(endpoint: str) -> Iterator[JsonObject]:
        """Return mocked API records for the requested endpoint.

        Args:
            endpoint: GitHub API collection endpoint to emulate.

        Returns:
            Iterator over package records from the requested endpoint.

        Raises:
            AssertionError: If the cleanup requests an unexpected package endpoint.
        """
        requested_endpoints.append(endpoint)
        if endpoint == "user/packages/container/freecad-cloth%2Fpbd-validation/versions":
            return iter([])
        msg = f"unexpected package API endpoint: {endpoint}"
        raise AssertionError(msg)

    def fake_delete(*args: str) -> None:
        """Record an attempted GitHub API deletion.

        Args:
            args: Resource deletion arguments supplied by the cleanup routine.
        """
        deleted_arguments.append(args)

    result = maintenance_cleanup.cleanup_pbd_package_versions(
        "Uhrendoktor/freecad-cloth",
        {"1" * 40},
        maintenance_cleanup.epoch("2026-09-15T00:00:00Z"),
        callbacks=maintenance_cleanup.PackageCleanupCallbacks(
            dockerfile_tags_resolver=fake_resolve_tags,
            api_items_loader=fake_load_items,
            delete_resource=fake_delete,
        ),
    )

    assert result["status"] == "passed", 'Expected result["status"] == "passed".'
    assert result["versions_seen"] == 0, 'Expected result["versions_seen"] == 0.'
    assert result["deleted"] == 0, 'Expected result["deleted"] == 0.'
    assert requested_endpoints == [
        "user/packages/container/freecad-cloth%2Fpbd-validation/versions"
    ], (
        "Expected ( requested_endpoints == [ "
        '"user/packages/container/freecad-cloth%2Fpbd-validation/versions" ] ).'
    )
    assert deleted_arguments == [], "Expected deleted_arguments == []."


def test_stale_package_versions_keep_protected_recent_and_unverifiable_versions() -> None:
    """Keep protected, recent and unverifiable package versions out of deletion candidates."""
    versions = [
        {
            "id": 1,
            "created_at": "2026-08-01T00:00:00Z",
            "updated_at": "2026-08-01T00:00:00Z",
            "metadata": {"container": {"tags": ["old-dockerfile-tag"]}},
        },
        {
            "id": 2,
            "created_at": "2026-08-01T00:00:00Z",
            "updated_at": "2026-08-01T00:00:00Z",
            "metadata": {"container": {"tags": ["protected-dockerfile-tag"]}},
        },
        {
            "id": 3,
            "created_at": "2026-08-01T00:00:00Z",
            "updated_at": "2026-10-01T00:00:00Z",
            "metadata": {"container": {"tags": ["recently-updated-tag"]}},
        },
        {"id": 4, "created_at": "2026-08-01T00:00:00Z"},
    ]
    cutoff = 1_789_430_400  # 2026-09-15T00:00:00Z

    stale = maintenance_cleanup.stale_package_versions(
        versions, {"protected-dockerfile-tag"}, cutoff
    )

    assert [version["id"] for version in stale] == [1], (
        'Expected [version["id"] for version in stale] == [1].'
    )


def test_package_cleanup_queries_configured_pbd_versions_without_namespace_listing() -> None:
    """Delete stale package versions using only the configured package endpoint."""
    endpoint = "user/packages/container/freecad-cloth%2Fpbd-validation/versions"
    endpoints: list[str] = []
    deleted: list[tuple[str, ...]] = []

    def fake_resolve_tags(_repo_name: str, _protected_shas: set[str]) -> set[str]:
        """Return a stable protected tag set for this package-cleanup test.

        Args:
            _repo_name: Repository name ignored by this controlled fake.
            _protected_shas: Protected commits ignored by this controlled fake.

        Returns:
            Set containing the single tag kept by the test.
        """
        return {"current-tag"}

    def fake_load_items(requested_endpoint: str) -> Iterator[JsonObject]:
        """Record a request and provide the configured stale package version.

        Args:
            requested_endpoint: API endpoint requested by the cleanup routine.

        Returns:
            Iterator containing the configured stale package version.

        Raises:
            AssertionError: If the cleanup requests an unexpected package endpoint.
        """
        endpoints.append(requested_endpoint)
        if requested_endpoint != endpoint:
            msg = f"unexpected package API endpoint: {requested_endpoint}"
            raise AssertionError(msg)
        return iter(
            [
                {
                    "id": 11,
                    "created_at": "2026-08-01T00:00:00Z",
                    "updated_at": "2026-08-01T00:00:00Z",
                    "metadata": {"container": {"tags": ["old-unreferenced-tag"]}},
                }
            ]
        )

    def fake_delete(*args: str) -> None:
        """Record an attempted deletion of a stale package version.

        Args:
            args: Resource deletion arguments supplied by the cleanup routine.
        """
        deleted.append(args)

    result = maintenance_cleanup.cleanup_pbd_package_versions(
        "example-owner/repo",
        {"protected-sha"},
        maintenance_cleanup.epoch("2026-09-15T00:00:00Z"),
        callbacks=maintenance_cleanup.PackageCleanupCallbacks(
            dockerfile_tags_resolver=fake_resolve_tags,
            api_items_loader=fake_load_items,
            delete_resource=fake_delete,
        ),
    )

    assert endpoints == [endpoint], "Expected endpoints == [endpoint]."
    assert result["status"] == "passed", 'Expected result["status"] == "passed".'
    assert result["versions_seen"] == 1, 'Expected result["versions_seen"] == 1.'
    assert result["deleted"] == 1, 'Expected result["deleted"] == 1.'
    assert deleted == [
        (
            "api",
            "--method",
            "DELETE",
            "user/packages/container/freecad-cloth%2Fpbd-validation/versions/11",
        )
    ], (
        'Expected ( deleted == [ ( "api", "--method", "DELETE", '
        '"user/packages/container/freecad-cloth%2Fpbd-validation/versions/11", ) ] ).'
    )


def test_maintenance_cleanup_paginates_until_a_short_page() -> None:
    """Read all cleanup API pages and stop on the first short page."""
    pages = {
        1: [{"id": 1}, {"id": 2}],
        2: [{"id": 3}],
    }
    requested_pages = []

    def fake_gh_json(*args: str) -> dict[str, list[dict[str, int]]]:
        """Return mock paginated GitHub API responses.

        Args:
            args: GitHub CLI command and endpoint arguments.

        Returns:
            Mapping containing the requested page of integer-ID records.
        """
        endpoint = args[1]
        page = int(endpoint.rsplit("page=", maxsplit=1)[1])
        requested_pages.append(page)
        return {"workflow_runs": pages[page]}

    items = list(
        maintenance_cleanup.paginated_api_items(
            "repos/example/repo/actions/runs?status=completed",
            collection_key="workflow_runs",
            page_size=2,
            fetch_json=fake_gh_json,
        )
    )

    assert items == [{"id": 1}, {"id": 2}, {"id": 3}], (
        'Expected items == [{"id": 1}, {"id": 2}, {"id": 3}].'
    )
    assert requested_pages == [1, 2], "Expected requested_pages == [1, 2]."


def test_maintenance_cleanup_prefers_committer_date_for_branch_activity() -> None:
    """Prefer a commit's committer date when determining branch activity age."""
    commit_data: JsonObject = {
        "author": {"date": "2020-01-01T00:00:00Z"},
        "committer": {"date": "2026-10-01T00:00:00Z"},
    }

    activity = maintenance_cleanup.branch_activity_epoch(commit_data)
    cutoff = maintenance_cleanup.epoch("2026-09-26T00:00:00Z")

    assert activity is not None, "Expected activity to be present."
    assert activity > cutoff, "Expected activity > cutoff."


def test_maintenance_cleanup_falls_back_to_author_date_when_needed() -> None:
    """Use the author date when the committer date cannot be parsed."""
    commit_data: JsonObject = {"author": {"date": "2026-10-01T00:00:00Z"}}

    assert maintenance_cleanup.branch_activity_epoch(commit_data) == maintenance_cleanup.epoch(
        "2026-10-01T00:00:00Z"
    ), (
        "Expected ( maintenance_cleanup.branch_activity_epoch(commit_data) == "
        'maintenance_cleanup.epoch( "2026-10-01T00:00:00Z" ) ).'
    )


def test_branch_activity_epochs_resolve_unique_heads_in_bounded_batches() -> None:
    """Resolve unique commit heads in bounded GraphQL batches."""
    dates_by_sha: dict[str, dict[str, str | None]] = {
        "1" * 40: {
            "committedDate": "2026-07-01T00:00:00Z",
            "authoredDate": "2026-06-30T00:00:00Z",
        },
        "2" * 40: {
            "committedDate": "2026-08-01T00:00:00Z",
            "authoredDate": "2026-07-31T00:00:00Z",
        },
        "3" * 40: {
            "committedDate": "2026-09-01T00:00:00Z",
            "authoredDate": "2026-08-31T00:00:00Z",
        },
        "4" * 40: {
            "committedDate": "2026-10-01T00:00:00Z",
            "authoredDate": "2026-09-30T00:00:00Z",
        },
        "5" * 40: {
            "committedDate": None,
            "authoredDate": "2026-10-05T00:00:00Z",
        },
    }
    query_batches: list[str] = []

    def fake_gh_json(*args: str) -> JsonObject:
        """Return mocked commit activity data for a batch query.

        Args:
            args: GitHub CLI command and GraphQL query arguments.

        Returns:
            Mapping from query aliases to commit date objects.
        """
        assert args[:3] == ("api", "graphql", "-f"), (
            'Expected args[:3] == ("api", "graphql", "-f").'
        )
        query_arg = args[3]
        assert query_arg.startswith("query="), 'Expected query_arg.startswith("query=").'
        query = query_arg.removeprefix("query=")
        aliases = re.findall(r'(commit\d+): object\(expression: "([0-9a-f]{40})"\)', query)
        assert bool(aliases), "Expected bool(aliases)."
        query_batches.append(query)
        repository_data: JsonObject = {alias: dates_by_sha[sha] for alias, sha in aliases}
        return {"data": {"repository": repository_data}}

    shas = set(dates_by_sha)
    activities = maintenance_cleanup.branch_activity_epochs(
        "owner/repo", shas, batch_size=2, fetch_json=fake_gh_json
    )

    assert activities == {
        "1" * 40: maintenance_cleanup.epoch("2026-07-01T00:00:00Z"),
        "2" * 40: maintenance_cleanup.epoch("2026-08-01T00:00:00Z"),
        "3" * 40: maintenance_cleanup.epoch("2026-09-01T00:00:00Z"),
        "4" * 40: maintenance_cleanup.epoch("2026-10-01T00:00:00Z"),
        "5" * 40: maintenance_cleanup.epoch("2026-10-05T00:00:00Z"),
    }, (
        'Expected ( activities == { "1" * 40: '
        'maintenance_cleanup.epoch("2026-07-01T00:00:00Z"), "2" * 40: '
        'maintenance_cleanup.epoch("2026-08-01T00:00:00Z"), "3" * 40: '
        'maintenance_cleanup.epoch("2026-09-01T00:00:00Z"), "4" * 40: '
        'maintenance_cleanup.epoch("2026-10-01T00:00:00Z"), "5" * 40: '
        'maintenance_cleanup.epoch("2026-10-05T00:00:00Z"), } ).'
    )
    assert len(query_batches) == _EXPECTED_GRAPHQL_BATCH_COUNT, (
        "Expected len(query_batches) == _EXPECTED_GRAPHQL_BATCH_COUNT."
    )


def test_branch_activity_epochs_fail_closed_when_a_commit_is_missing() -> None:
    """Fail closed when a requested branch commit has no activity record.

    Raises:
        AssertionError: If missing commit activity is accepted.
    """

    def fake_gh_json(*args: str) -> JsonObject:
        """Return a mock response that omits a requested commit object.

        Args:
            args: GitHub CLI command and GraphQL query arguments.

        Returns:
            Mapping whose queried alias does not contain commit data.
        """
        assert args[:3] == ("api", "graphql", "-f"), (
            'Expected args[:3] == ("api", "graphql", "-f").'
        )
        return {"data": {"repository": {"commit0": None}}}

    try:
        maintenance_cleanup.branch_activity_epochs(
            "owner/repo", {"1" * 40}, fetch_json=fake_gh_json
        )
    except TypeError as exc:
        assert "commit activity missing" in str(exc), (
            'Expected "commit activity missing" in str(exc).'
        )
    else:
        msg = "missing branch activity must fail closed"
        raise AssertionError(msg)


def test_closed_pr_head_lookup_matches_only_unchanged_same_repo_heads() -> None:
    """Match closed pull requests only to unchanged heads in the same repository."""
    cutoff = maintenance_cleanup.epoch("2026-10-01T00:00:00Z")
    activity = {
        "1" * 40: maintenance_cleanup.epoch("2026-10-10T00:00:00Z"),
        "2" * 40: maintenance_cleanup.epoch("2026-10-10T00:00:00Z"),
        "3" * 40: maintenance_cleanup.epoch("2026-10-10T00:00:00Z"),
        "4" * 40: maintenance_cleanup.epoch("2026-10-10T00:00:00Z"),
    }
    branches: list[JsonObject] = [
        {"name": "main", "protected": True, "commit": {"sha": "1" * 40}},
        {
            "name": "simulation-evidence/pr-2500",
            "protected": False,
            "commit": {"sha": "2" * 40},
        },
        {
            "name": "fix/closed-pr-head",
            "protected": False,
            "commit": {"sha": "1" * 40},
        },
        {
            "name": "fix/recent-unsubmitted-work",
            "protected": False,
            "commit": {"sha": "3" * 40},
        },
        {
            "name": "docs/screenshots",
            "protected": False,
            "commit": {"sha": "4" * 40},
        },
    ]
    endpoints: list[str] = []

    def fake_load_items(endpoint: str) -> Iterator[JsonObject]:
        """Return mock closed pull requests for the supplied API endpoint.

        Args:
            endpoint: GitHub pull-request listing endpoint to emulate.

        Returns:
            Iterator over mock pull-request records.
        """
        endpoints.append(endpoint)
        if endpoint.endswith("head=owner:fix%2Fclosed-pr-head"):
            return iter(
                [
                    {
                        "state": "closed",
                        "head": {
                            "ref": "fix/closed-pr-head",
                            "sha": "1" * 40,
                            "repo": {"full_name": "owner/repo"},
                        },
                    }
                ]
            )
        return iter([])

    lookup = maintenance_cleanup.ClosedPullRequestLookup(
        "owner/repo", set(), "main", activity, cutoff, set()
    )
    matched = maintenance_cleanup.closed_pr_head_shas_by_branch(
        branches, lookup, api_items_loader=fake_load_items
    )

    assert matched == {"fix/closed-pr-head": {"1" * 40}}, (
        'Expected matched == {"fix/closed-pr-head": {"1" * 40}}.'
    )
    assert endpoints == [
        "repos/owner/repo/pulls?state=closed&head=owner:fix%2Fclosed-pr-head",
        "repos/owner/repo/pulls?state=closed&head=owner:fix%2Frecent-unsubmitted-work",
    ], (
        "Expected ( endpoints == [ "
        '"repos/owner/repo/pulls?state=closed&head=owner:fix%2Fclosed-pr-head", '
        '"repos/owner/repo/pulls?state=closed&head=owner:fix%2Frecent-unsubmitted-wor'
        'k", ] ).'
    )


def test_stale_unprotected_branches_cover_all_namespaces_and_preserve_live_refs() -> None:
    """Keep live and protected references while selecting stale unprotected branches."""
    cutoff = maintenance_cleanup.epoch("2026-10-01T00:00:00Z")
    branches: list[JsonObject] = [
        {
            "name": "main",
            "protected": True,
            "commit": {"sha": "1" * 40},
        },
        {
            "name": "simulation-evidence/pr-2500",
            "protected": False,
            "commit": {"sha": "2" * 40},
        },
        {
            "name": "simulation-evidence/pr-2847",
            "protected": False,
            "commit": {"sha": "9" * 40},
        },
        {
            "name": "fix/old-closed-work",
            "protected": False,
            "commit": {"sha": "3" * 40},
        },
        {
            "name": "agent/open-pr",
            "protected": False,
            "commit": {"sha": "4" * 40},
        },
        {
            "name": "fix/recent-work",
            "protected": False,
            "commit": {"sha": "5" * 40},
        },
        {
            "name": "release/protected-by-github",
            "protected": True,
            "commit": {"sha": "6" * 40},
        },
        {
            "name": "docs/unverifiable",
            "protected": False,
            "commit": {"sha": "7" * 40},
        },
        {
            "name": "maintenance/old-closed-work",
            "protected": False,
            "commit": {"sha": "8" * 40},
        },
        {
            "name": "docs/screenshots",
            "protected": False,
            "commit": {"sha": "a" * 40},
        },
    ]
    activity = {
        "2" * 40: maintenance_cleanup.epoch("2026-07-01T00:00:00Z"),
        "3" * 40: maintenance_cleanup.epoch("2026-08-01T00:00:00Z"),
        "4" * 40: maintenance_cleanup.epoch("2026-08-15T00:00:00Z"),
        "5" * 40: maintenance_cleanup.epoch("2026-10-10T00:00:00Z"),
        "6" * 40: maintenance_cleanup.epoch("2026-06-01T00:00:00Z"),
        "8" * 40: maintenance_cleanup.epoch("2026-06-15T00:00:00Z"),
        "9" * 40: maintenance_cleanup.epoch("2026-07-01T00:00:00Z"),
        "a" * 40: maintenance_cleanup.epoch("2026-06-01T00:00:00Z"),
    }

    retention = maintenance_cleanup.BranchRetentionPolicy(activity, cutoff, {}, {2847})
    stale = maintenance_cleanup.stale_unprotected_branches(
        branches, {"agent/open-pr"}, "main", retention
    )

    assert [branch["name"] for branch in stale] == [
        "maintenance/old-closed-work",
        "simulation-evidence/pr-2500",
        "fix/old-closed-work",
    ], (
        'Expected ( [branch["name"] for branch in stale] == [ '
        '"maintenance/old-closed-work", "simulation-evidence/pr-2500", "fix/old-closed-work", ] ).'
    )


def test_workflow_run_cap_deletes_oldest_completed_runs_and_keeps_newest_ten() -> None:
    """Prune only the oldest completed runs until ten remain."""
    runs = [
        {"id": run_id, "created_at": f"2026-10-{run_id:02d}T00:00:00Z"} for run_id in range(1, 13)
    ]
    deleted_paths: list[str] = []
    result = maintenance_cleanup.cleanup_workflow_runs_to_cap(
        "owner/repo",
        keep=10,
        now=maintenance_cleanup.datetime(2026, 11, 16, tzinfo=maintenance_cleanup.UTC),
        total_count_loader=lambda *_args: {"total_count": 12},
        completed_runs_loader=lambda _repo, _cutoff: runs,
        delete_resource=lambda *_args: deleted_paths.append(str(_args[-1])),
    )
    deleted_ids = sorted(int(path.rsplit("/", maxsplit=1)[1]) for path in deleted_paths)
    assert deleted_ids == [1, 2]
    assert result == {
        "total_before": 12,
        "keep": 10,
        "deleted": 2,
        "remaining_estimate": 10,
        "pending": 0,
    }


def test_workflow_run_cap_reserves_slot_for_current_cleanup_run() -> None:
    """Leave nine completed runs so the current cleanup workflow becomes number ten."""
    runs = [
        {"id": run_id, "created_at": f"2026-10-{run_id:02d}T00:00:00Z"} for run_id in range(1, 13)
    ]
    deleted_paths: list[str] = []
    result = maintenance_cleanup.cleanup_workflow_runs_to_cap(
        "owner/repo",
        keep=9,
        now=maintenance_cleanup.datetime(2026, 11, 16, tzinfo=maintenance_cleanup.UTC),
        total_count_loader=lambda *_args: {"total_count": 12},
        completed_runs_loader=lambda _repo, _cutoff: runs,
        delete_resource=lambda *_args: deleted_paths.append(str(_args[-1])),
    )
    deleted_ids = sorted(int(path.rsplit("/", maxsplit=1)[1]) for path in deleted_paths)
    assert deleted_ids == [1, 2, 3]
    assert result["remaining_estimate"] == 9


def test_workflow_run_cap_does_not_delete_when_completed_inventory_is_within_ten() -> None:
    """A completed-run inventory already within the cap is left untouched."""
    deleted_paths: list[str] = []
    result = maintenance_cleanup.cleanup_workflow_runs_to_cap(
        "owner/repo",
        total_count_loader=lambda *_args: {"total_count": 10},
        completed_runs_loader=lambda _repo, _cutoff: [],
        delete_resource=lambda *_args: deleted_paths.append(str(_args[-1])),
    )
    assert result["deleted"] == 0
    assert result["remaining_estimate"] == 10
    assert deleted_paths == []


def test_maintenance_cleanup_filters_and_orders_runs_before_cutoff() -> None:
    """Filter completed workflow runs by cutoff and preserve chronological ordering."""
    runs = [
        {"id": 3, "created_at": "2026-10-01T00:00:00Z"},
        {"id": 1, "created_at": "2026-08-01T00:00:00Z"},
        {"id": 2, "created_at": "2026-09-01T00:00:00Z"},
    ]
    cutoff = maintenance_cleanup.epoch("2026-09-15T00:00:00Z")

    stale = maintenance_cleanup.stale_completed_runs(runs, cutoff)

    assert [run["id"] for run in stale] == [1, 2], (
        'Expected [run["id"] for run in stale] == [1, 2].'
    )


def test_ruff_covers_every_tracked_python_file_without_auto_fixing() -> None:
    """Pass every tracked Python source and stub to read-only Ruff commands under reviewed rules."""
    # The functional FreeCAD container is an exported tree without .git metadata;
    # test command construction against a representative tracked-source inventory.
    tracked_files = ("freecad_cloth/common/JsonTypes.py", "tests/test_ci_configuration.py")
    executable = Path("/quality/venv/bin/python")
    commands = quality_commands(executable, tracked_files)
    format_command = next(command for command in commands if command.label == "Ruff format")
    lint_command = next(command for command in commands if command.label == "Ruff lint")
    require(
        condition=bool(tracked_files) and len(tracked_files) == len(set(tracked_files)),
        message="The strict runner must collect a non-empty, duplicate-free tracked Python inventory.",
    )
    require(
        condition=all(path.endswith((".py", ".pyi")) for path in tracked_files),
        message="The tracked Python inventory must contain only .py and .pyi files.",
    )
    require(
        condition=format_command.arguments
        == (str(executable), "-m", "ruff", "format", "--check", *tracked_files),
        message="Ruff formatting must check all tracked Python source and stubs without modifying them.",
    )
    require(
        condition=lint_command.arguments
        == (str(executable), "-m", "ruff", "check", *tracked_files),
        message="Ruff lint must check all tracked Python source and stubs without auto-fixing.",
    )
    assert_reviewed_ruff_policy(ROOT / "pyproject.toml")


def test_pyright_uses_the_reviewed_staged_production_inventory() -> None:
    """Keep standard analysis broad within reviewed core paths and strict on solver kernels."""
    config = json.loads((ROOT / "pyrightconfig.json").read_text(encoding="utf-8"))
    require(
        condition=config.get("include") == list(PYRIGHT_EXPECTED_INCLUDE),
        message="Pyright include inventory differs from reviewed production modules.",
    )
    require(
        condition=config.get("exclude") == list(PYRIGHT_EXPECTED_EXCLUDE),
        message="Pyright exclusions differ from documented dynamic host adapters.",
    )
    require(
        condition=config.get("strict") == list(PYRIGHT_EXPECTED_STRICT),
        message="Only the three deterministic simulation kernels may remain globally strict.",
    )
    require(
        condition=config.get("typeCheckingMode") == "standard",
        message="Pyright standard mode is the reviewed default outside the strict simulation core.",
    )
    require(
        condition=config.get("reportMissingImports") == "none"
        and config.get("reportMissingModuleSource") == "none",
        message="Pyright import diagnostics must follow the reviewed host-boundary profile.",
    )
    quality_runner = (ROOT / "tools" / "ci" / "strict_quality.py").read_text(encoding="utf-8")
    require(
        condition='QualityCommand("Pyright production inventory", ("pyright", "-p", "pyrightconfig.json"))'
        in quality_runner,
        message="The canonical strict-quality runner must retain one blocking Pyright profile.",
    )
    require(
        condition='"Typed simulation core"' in quality_runner,
        message="The ty core gate must remain independently blocking.",
    )


def test_ty_warning_diagnostics_remain_blocking() -> None:
    """Keep warning-level ty diagnostics fatal for the curated simulation core."""
    config = TY_CONFIG.read_text(encoding="utf-8")
    require(condition=ty_warnings_are_blocking(config), message="ty warnings must fail validation.")
    tampered = config.replace("error-on-warning = true", "error-on-warning = false")
    require(
        condition=not ty_warnings_are_blocking(tampered),
        message="Disabling ty warning failures must be detected.",
    )


def test_readme_gallery_uses_bounded_fit_steps_without_raising_freecad_timeout() -> None:
    """Verify the main-only gallery generation keeps a bounded avatar fitting budget."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    gallery_job = workflow.split("  gui-documentation-assets:", maxsplit=1)[1].split(
        "  publish-readme-turntables:", maxsplit=1
    )[0]
    gallery_invocation = gallery_job.split(
        "log-file: artifacts/avatar-documentation-progress.log", maxsplit=1
    )[1].split("      - uses:", maxsplit=1)[0]

    require(
        condition="CLOTH_AVATAR_SCREENSHOT_MODE=documentation" in gallery_invocation,
        message="Documentation gallery invocation must select documentation capture mode.",
    )
    require(
        condition=(
            "FREECAD_CLOTH_ANNY_FIT_STEPS=${{ env.CLOTH_DOC_AVATAR_FIT_STEPS }}"
            in gallery_invocation
        ),
        message="Documentation gallery must use the bounded fit-step environment value.",
    )
    require(
        condition="CLOTH_DOC_AVATAR_FIT_STEPS:" in workflow,
        message="Workflow must declare the documentation fit-step budget.",
    )
    require(
        condition="FREECAD_CLOTH_ANNY_FIT_STEPS=18" not in gallery_invocation,
        message="Documentation gallery must not override the fit-step budget with 18.",
    )
    require(
        condition="freecad_application_timeout_seconds" not in gallery_job,
        message="Gallery generation must not override the shared FreeCAD application timeout.",
    )
    require(
        condition="timeout-minutes: 12" in gallery_job,
        message="Gallery generation must retain its bounded 12-minute job timeout.",
    )


def test_pr_simulation_evidence_uses_layered_outfit_acceptance_artifact() -> None:
    """PR review evidence must come from the validated layered outfit, not the tunic demo."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    action = (ROOT / ".github" / "actions" / "publish-visual-evidence" / "action.yml").read_text(
        encoding="utf-8"
    )
    publisher = (ROOT / "tools" / "ci" / "publish_pr_simulation_evidence.py").read_text(
        encoding="utf-8"
    )
    job = workflow.split("  publish-pr-simulation-evidence:\n", maxsplit=1)[1].split(
        "\n  find-validation-artifacts:", maxsplit=1
    )[0]

    assert "needs: [agent-quality, gui-simple]" in job
    assert "needs.gui-simple.result == 'success'" in job
    assert "needs.gui-tunic-visual" not in job
    assert "uses: ./.github/actions/publish-visual-evidence" in job
    layered_outfit = workflow.split("  gui-simple:", 1)[1].split("  gui-tunic-visual:", 1)[0]
    assert "timeout-minutes: 15" in layered_outfit
    assert (
        'timeout: "360"'
        in layered_outfit.split("case: simulation-quality", 1)[1].split("case: layered-outfit", 1)[
            0
        ]
    )
    assert 'timeout: "600"' in layered_outfit.split("case: layered-outfit", 1)[1]
    assert 'timeout: "600"' in layered_outfit
    assert "name: layered-outfit-acceptance" in action
    assert "path: layered-outfit" in action
    assert 'review_root = Path("layered-outfit")' in publisher
    assert 'review_root = Path("tunic")' not in publisher


def test_blanket_artifact_preserves_example_directory_for_gif_publisher() -> None:
    """The publisher rebuilds the blanket GIF from frames under blanket-example/."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    blanket_job = workflow.split("  gui-visual-examples:\n", maxsplit=1)[1].split(
        "\n  publish-pr-simulation-evidence:", maxsplit=1
    )[0]

    # Keep the generated-directory prefix outside the upload wildcard so the
    # artifact ZIP retains blanket-example/motion-*.png rather than flattening it.
    assert "artifact-path: docs/images/generated/**" in blanket_job, (
        'Expected "artifact-path: docs/images/generated/**" in blanket_job.'
    )
    assert "artifact-path: docs/images/generated/blanket-example/**" not in blanket_job, (
        'Expected "artifact-path: docs/images/generated/blanket-example/**" not in blanket_job.'
    )


def test_ruff_command_parser_accepts_standalone_run_fields() -> None:
    """Accept YAML inline run fields and a standalone multiline Ruff command."""
    workflow = f"run: {RUFF_COMMANDS[0]}\n"
    assert missing_ruff_commands(workflow) == (), (
        "The pinned strict-quality runner must be recognized as the Ruff gate."
    )


def test_ruff_command_parser_rejects_and_chained_commands() -> None:
    """Reject a Ruff command chained with another shell expression."""
    workflow = f"run: {RUFF_COMMANDS[0]} && true\n"
    assert missing_ruff_commands(workflow) == RUFF_COMMANDS, (
        "Only the chained Ruff command must be reported missing."
    )


def test_pyright_coverage_contract_rejects_narrowed_or_weakened_scope() -> None:
    """Reject drift from the reviewed staged Pyright inventory and host-boundary policy."""
    config = json.loads(PYRIGHT_CONFIG.read_text(encoding="utf-8"))
    config["include"] = ["freecad_cloth"]
    require(
        condition=pyright_coverage_contract_violations(json.dumps(config))
        == ("<Pyright include scope differs from the reviewed inventory>",),
        message="The selected production inventory must not be narrowed or replaced.",
    )

    config = json.loads(PYRIGHT_CONFIG.read_text(encoding="utf-8"))
    config["exclude"] = ["tests"]
    require(
        condition=pyright_coverage_contract_violations(json.dumps(config))
        == ("<Pyright exclude scope differs from the reviewed inventory>",),
        message="Dynamic host exclusions must remain limited to the reviewed paths.",
    )

    config = json.loads(PYRIGHT_CONFIG.read_text(encoding="utf-8"))
    config["typeCheckingMode"] = "strict"
    require(
        condition=pyright_coverage_contract_violations(json.dumps(config))
        == ("<Pyright default mode must remain standard outside the strict core>",),
        message="Only the curated simulation core uses strict Pyright mode.",
    )

    config = json.loads(PYRIGHT_CONFIG.read_text(encoding="utf-8"))
    config["reportMissingImports"] = "warning"
    require(
        condition=pyright_coverage_contract_violations(json.dumps(config))
        == ("<Pyright missing-import policy differs from the reviewed host boundary>",),
        message="The reviewed host boundary must retain blocking missing-import diagnostics.",
    )

    config = json.loads(PYRIGHT_CONFIG.read_text(encoding="utf-8"))
    config["reportMissingModuleSource"] = "warning"
    require(
        condition=pyright_coverage_contract_violations(json.dumps(config))
        == ("<Pyright missing-module-source policy differs from the reviewed host boundary>",),
        message="The reviewed host boundary must retain its explicit missing-module policy.",
    )


def test_new_python_modules_must_be_explicitly_reviewed_for_pyright() -> None:
    """Require new production modules to enter the reviewed inventory or an explicit host exclusion."""
    config = PYRIGHT_CONFIG.read_text(encoding="utf-8")
    included = (
        "freecad_cloth/common/new_model.py",
        "freecad_cloth/shared/new_contract.py",
        "tools/ci/repository_paths.py",
    )
    require(
        condition=pyright_coverage_contract_violations(config, included) == (),
        message="Existing reviewed directory coverage must include new modules inside its selected paths.",
    )
    uncovered = ("freecad_cloth/avatar/NewFeature.py",)
    require(
        condition=pyright_coverage_contract_violations(config, uncovered)
        == (
            "<new Python module is outside Pyright include/exclude scope: freecad_cloth/avatar/NewFeature.py>",
        ),
        message="New production modules outside the reviewed Pyright inventory require deliberate inclusion.",
    )


def test_typecheck_and_policy_commands_must_be_standalone() -> None:
    """Detect removed or shell-chained blocking quality commands."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    assert missing_typecheck_commands(workflow) == (), (
        "The Pyright gate must be a standalone blocking command."
    )
    assert missing_python_policy_commands(workflow) == (), (
        "The source-rewriting gate must be a standalone blocking command."
    )
    chained_typecheck = f"lint-imports && {TYPECHECK_COMMANDS[0]}"
    assert missing_typecheck_commands(chained_typecheck) == TYPECHECK_COMMANDS, (
        "A chained Pyright command must be treated as missing."
    )
    assert missing_python_policy_commands("") == PYTHON_POLICY_COMMANDS, (
        "Removing the pinned quality runner must be detected for both Python policies."
    )
    commands = {
        command.label: command.arguments for command in quality_commands(Path("python"), ())
    }
    assert commands["Source-rewriting policy"][-1] == "tools/ci/check_no_source_rewriting.py"
    assert commands["Python documentation contract"][-1] == "tools/check_documentation_contract.py"
    assert commands["Pyright production inventory"] == ("pyright", "-p", "pyrightconfig.json")
    assert commands["Ruff format"][1:5] == ("-m", "ruff", "format", "--check")
    assert commands["Ruff lint"][1:4] == ("-m", "ruff", "check")


def test_ruff_precommit_hook_matches_the_project_dev_pin() -> None:
    """The CLI and pre-commit hook must run the same Ruff release."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dev_requirements = pyproject["project"]["optional-dependencies"]["dev"]
    ruff_requirement = next(item for item in dev_requirements if item.startswith("ruff=="))
    project_version = ruff_requirement.removeprefix("ruff==")

    precommit = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    ruff_hook = precommit.split(
        "  - repo: https://github.com/astral-sh/ruff-pre-commit\n", maxsplit=1
    )[1].split("\n\n", maxsplit=1)[0]
    match = re.search(r"(?m)^    rev: v([^\s]+)$", ruff_hook)
    assert match is not None
    assert match.group(1) == project_version
