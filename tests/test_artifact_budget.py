# Copyright (C) 2026 FreeCAD Cloth contributors
"""Tests for the accumulated GitHub Actions artifact budget."""

import http.client
from unittest.mock import Mock

import pytest

from tools.ci import check_artifact_budget
from tools.ci.check_artifact_budget import (
    API_USER_AGENT,
    MAX_ARTIFACT_BYTES,
    accumulated_size,
    artifacts_in_validation_budget,
    is_main_branch_publication_run,
    latest_artifacts_by_name,
    main,
    request_artifact_payload,
)

EXPECTED_ACCUMULATED_BYTES = 9_500_000
MAX_EXPECTED_ERROR_MESSAGE_LENGTH = 700


@pytest.mark.parametrize(
    ("event_name", "ref", "expected"),
    [
        ("push", "refs/heads/main", True),
        ("pull_request", "refs/pull/3036/merge", False),
        ("push", "refs/heads/prototype", False),
        ("workflow_dispatch", "refs/heads/main", False),
    ],
)
def test_main_push_artifact_budget_exemption_is_main_push_only(
    event_name: str,
    ref: str,
    expected: bool,
) -> None:
    """Scope the uncapped artifact-size policy to pushes on main."""
    assert is_main_branch_publication_run(event_name, ref) is expected


def test_accumulated_size_sums_all_artifacts() -> None:
    """Sum byte counts across every artifact in a workflow run."""
    artifacts = [
        {"name": "first", "size_in_bytes": 2_000_000},
        {"name": "second", "size_in_bytes": 3_500_000},
        {"name": "third", "size_in_bytes": 4_000_000},
    ]
    assert accumulated_size(artifacts) == EXPECTED_ACCUMULATED_BYTES, (
        "artifact sizes should be summed across all records"
    )


def test_main_push_exempts_documentation_renders_but_caps_validation_artifacts(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exclude main-only README renders while retaining the 10 MB evidence limit."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repository")
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    artifacts = [
        {"name": "avatar-pose-ui", "size_in_bytes": 4_000_000},
        {"name": "layered-outfit-acceptance", "size_in_bytes": 2_000_000},
        {"name": "avatar-documentation-assets", "size_in_bytes": 635_118},
        {"name": "avatar-turntable-documentation-frames", "size_in_bytes": 2_819_028},
        {"name": "simulation-turntable-documentation-frames", "size_in_bytes": 1_121_709},
    ]
    monkeypatch.setattr(
        check_artifact_budget,
        "fetch_run_artifacts",
        Mock(return_value=artifacts),
    )

    assert main() == 0

    output = capsys.readouterr().out
    assert "artifact-budget=6000000/10000000 bytes" in output
    assert "documentation_artifacts=3" in output
    assert accumulated_size(artifacts) > MAX_ARTIFACT_BYTES


def test_main_push_still_caps_non_documentation_artifacts(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Reject oversized acceptance evidence on main even when render inputs are exempt."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repository")
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    artifacts = [
        {"name": "acceptance-evidence", "size_in_bytes": 9_000_000},
        {"name": "diagnostic-evidence", "size_in_bytes": 1_000_001},
        {"name": "avatar-documentation-assets", "size_in_bytes": 5_000_000},
    ]
    monkeypatch.setattr(
        check_artifact_budget,
        "fetch_run_artifacts",
        Mock(return_value=artifacts),
    )

    assert main() == 1

    output = capsys.readouterr().out
    assert "artifact-budget=10000001/10000000 bytes" in output

def test_pr_push_enforces_ten_mb_for_every_artifact_name(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Reject PR prototypes above 10 MB, including documentation-named uploads."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repository")
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("GITHUB_REF", "refs/pull/3036/merge")
    artifacts = [
        {"name": "avatar-pose-ui", "size_in_bytes": 4_000_000},
        {"name": "layered-outfit-acceptance", "size_in_bytes": 2_000_000},
        {"name": "avatar-documentation-assets", "size_in_bytes": 635_118},
        {"name": "avatar-turntable-documentation-frames", "size_in_bytes": 2_819_028},
        {"name": "simulation-turntable-documentation-frames", "size_in_bytes": 1_121_709},
    ]
    monkeypatch.setattr(
        check_artifact_budget,
        "fetch_run_artifacts",
        Mock(return_value=artifacts),
    )

    assert main() == 1

    output = capsys.readouterr().out
    assert "artifact-budget=10575855/10000000 bytes" in output


def test_main_push_documentation_captures_are_reported_separately() -> None:
    """Separate temporary README publication frames in the main-push size report."""
    artifacts = [
        {"name": "avatar-pose-ui", "size_in_bytes": 4_000_000},
        {"name": "layered-outfit-acceptance", "size_in_bytes": 2_000_000},
        {"name": "avatar-documentation-assets", "size_in_bytes": 635_118},
        {"name": "avatar-turntable-documentation-frames", "size_in_bytes": 2_819_028},
        {"name": "simulation-turntable-documentation-frames", "size_in_bytes": 1_121_709},
    ]

    validation = artifacts_in_validation_budget(
        artifacts,
        exclude_documentation_publication_artifacts=True,
    )

    assert [item["name"] for item in validation] == [
        "avatar-pose-ui",
        "layered-outfit-acceptance",
    ]
    assert accumulated_size(validation) == 6_000_000
    assert accumulated_size(artifacts) > MAX_ARTIFACT_BYTES


def test_pr_budget_counts_every_artifact_even_documentation_named_uploads() -> None:
    """Do not let PR prototypes evade the 10 MB cap through documentation artifact names."""
    artifacts = [
        {"name": "avatar-pose-ui", "size_in_bytes": 4_000_000},
        {"name": "layered-outfit-acceptance", "size_in_bytes": 2_000_000},
        {"name": "avatar-documentation-assets", "size_in_bytes": 635_118},
        {"name": "avatar-turntable-documentation-frames", "size_in_bytes": 2_819_028},
        {"name": "simulation-turntable-documentation-frames", "size_in_bytes": 1_121_709},
    ]

    validation = artifacts_in_validation_budget(artifacts)

    assert [item["name"] for item in validation] == [
        "avatar-pose-ui",
        "layered-outfit-acceptance",
        "avatar-documentation-assets",
        "avatar-turntable-documentation-frames",
        "simulation-turntable-documentation-frames",
    ]
    assert accumulated_size(validation) > MAX_ARTIFACT_BYTES


def test_unrecognized_large_artifacts_remain_in_validation_budget() -> None:
    """Only the three known publication-input artifacts are excluded."""
    artifacts = [
        {"name": "validation-evidence", "size_in_bytes": 9_000_000},
        {"name": "unexpected-large-upload", "size_in_bytes": 1_000_001},
    ]

    assert accumulated_size(artifacts_in_validation_budget(artifacts)) > MAX_ARTIFACT_BYTES


def test_ten_mb_budget_boundary_is_allowed() -> None:
    """Allow an accumulated artifact size exactly at the configured limit."""
    artifacts = [{"name": "evidence", "size_in_bytes": MAX_ARTIFACT_BYTES}]
    assert accumulated_size(artifacts) == MAX_ARTIFACT_BYTES, (
        "the exact artifact-budget boundary should be accepted"
    )


def test_over_budget_is_detectable() -> None:
    """Detect artifact collections whose combined size exceeds the limit."""
    artifacts = [
        {"name": "one", "size_in_bytes": 6_000_000},
        {"name": "two", "size_in_bytes": 4_000_001},
    ]
    assert accumulated_size(artifacts) > MAX_ARTIFACT_BYTES, (
        "combined artifact sizes above the limit should be detectable"
    )


def test_invalid_artifact_size_fails_closed() -> None:
    """Reject malformed artifact records instead of undercounting their size."""
    with pytest.raises(ValueError, match="invalid size_in_bytes"):
        accumulated_size([{"name": "broken", "size_in_bytes": None}])


def test_artifact_api_permission_error_includes_github_message() -> None:
    """Expose GitHub's safe error message so permission failures are diagnosable."""
    connection = Mock()
    response = Mock()
    response.status = http.client.FORBIDDEN
    response.reason = "Forbidden"
    response.read.return_value = b'{"message":"Resource not accessible by integration"}'
    response.getheader.side_effect = {
        "X-GitHub-Request-Id": "GH-REQUEST-123",
        "X-Accepted-GitHub-Permissions": "actions=read",
    }.get
    response.getheaders.return_value = [
        ("X-GitHub-Request-Id", "GH-REQUEST-123"),
        ("X-Accepted-GitHub-Permissions", "actions=read"),
        ("Content-Type", "application/json"),
    ]
    connection.getresponse.return_value = response

    with pytest.raises(
        RuntimeError,
        match=r"GH-REQUEST-123.*actions=read.*Resource not accessible by integration",
    ):
        request_artifact_payload(
            connection,
            "/repos/owner/repository/actions/runs/42/artifacts",
            {},
        )

    request_headers = connection.request.call_args.kwargs["headers"]
    assert request_headers.get("User-Agent") == API_USER_AGENT, (
        "GitHub REST requests must send an explicit User-Agent header"
    )


def test_artifact_api_error_redacts_and_bounds_non_json_body_preview() -> None:
    """Expose useful upstream text without logging common bearer-token formats."""
    connection = Mock()
    response = Mock()
    response.status = http.client.FORBIDDEN
    response.reason = "Forbidden"
    response.read.return_value = (
        b"upstream gateway refused request; Bearer ghp_example_secret_token; "
        b"Authorization: token plain_secret_value"
    )
    response.getheader.return_value = None
    response.getheaders.return_value = [("Content-Type", "text/plain")]
    connection.getresponse.return_value = response

    with pytest.raises(RuntimeError) as error:
        request_artifact_payload(
            connection,
            "/repos/owner/repository/actions/runs/42/artifacts",
            {},
        )

    message = str(error.value)
    assert "upstream gateway refused request" in message, (
        "the body preview should explain a non-JSON response"
    )
    assert (
        "ghp_example_secret_token" not in message
        and "plain_secret_value" not in message
        and "[REDACTED]" in message
    ), "the body preview must redact credential-shaped strings"
    assert len(message) < MAX_EXPECTED_ERROR_MESSAGE_LENGTH, "the error report must remain bounded"


def test_artifact_api_error_reports_empty_response_metadata() -> None:
    """Expose empty response metadata when GitHub returns a bodyless HTTP failure."""
    connection = Mock()
    response = Mock()
    response.status = http.client.FORBIDDEN
    response.reason = "Forbidden"
    response.read.return_value = b""
    response.getheader.return_value = None
    response.getheaders.return_value = []
    connection.getresponse.return_value = response

    with pytest.raises(
        RuntimeError,
        match=r"response_header_names=\[\].*error_body_bytes_read=0",
    ):
        request_artifact_payload(
            connection,
            "/repos/owner/repository/actions/runs/42/artifacts",
            {},
        )


def test_retry_uploads_count_only_the_latest_artifact_with_each_name() -> None:
    """Count the newest upload when a workflow retry duplicates artifact names."""
    artifacts = [
        {
            "id": 10,
            "name": "realtime-preview",
            "size_in_bytes": 3_500,
            "created_at": "2026-11-14T12:24:05Z",
        },
        {
            "id": 20,
            "name": "tunic-audit",
            "size_in_bytes": 2_239_912,
            "created_at": "2026-11-14T12:26:16Z",
        },
        {
            "id": 30,
            "name": "realtime-preview",
            "size_in_bytes": 2_995,
            "created_at": "2026-11-14T12:29:44Z",
        },
        {
            "id": 40,
            "name": "tunic-audit",
            "size_in_bytes": 2_244_914,
            "created_at": "2026-11-14T12:31:47Z",
        },
    ]

    latest = latest_artifacts_by_name(artifacts)

    assert [item["name"] for item in latest] == ["realtime-preview", "tunic-audit"]
    assert accumulated_size(latest) == 2_247_909


def test_duplicate_artifact_name_requires_creation_metadata() -> None:
    """Fail closed when duplicate uploads cannot be ordered deterministically."""
    artifacts = [
        {"id": 1, "name": "evidence", "size_in_bytes": 100, "created_at": "2026-11-14T12:00:00Z"},
        {"id": 2, "name": "evidence", "size_in_bytes": 200},
    ]
    with pytest.raises(ValueError, match="lacks creation time or artifact ID"):
        latest_artifacts_by_name(artifacts)
