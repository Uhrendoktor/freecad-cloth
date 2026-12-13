# Copyright (C) 2026 FreeCAD Cloth contributors
"""Check the accumulated artifact size for the current GitHub Actions run."""

from __future__ import annotations

import http.client
import json
import os
import re
import sys
from typing import TYPE_CHECKING, cast
from urllib.parse import urlencode

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

type JSONValue = str | int | float | bool | list[JSONValue] | dict[str, JSONValue] | None

API_VERSION = "2022-11-28"
API_USER_AGENT = "freecad-cloth-artifact-budget/1.0"
MAX_ARTIFACT_BYTES = 10_000_000
DOCUMENTATION_PUBLICATION_ARTIFACTS = frozenset(
    {
        "avatar-documentation-assets",
        "avatar-turntable-documentation-frames",
        "simulation-turntable-documentation-frames",
    }
)
PAGE_SIZE = 100
API_ERROR_BODY_BYTES = 2048
API_ERROR_MESSAGE_CHAR_LIMIT = 256
API_ERROR_BODY_PREVIEW_CHAR_LIMIT = 256


def _safe_error_body_preview(body: bytes) -> str:
    """Return a bounded response preview without exposing common credential formats.

    Args:
        body: Raw HTTP error body, possibly containing arbitrary upstream text.

    Returns:
        Single-line, bounded diagnostic text with common bearer tokens redacted.
    """
    preview = " ".join(body.decode("utf-8", errors="replace").split())
    preview = re.sub(r"(?i)\bBearer\s+\S+", "Bearer [REDACTED]", preview)
    preview = re.sub(
        r"\b(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+)\b",
        "[REDACTED]",
        preview,
    )
    preview = re.sub(
        r"(?i)(authorization\s*[:=]\s*)(?:(?:bearer|token|basic)\s+)?[^,;\s]+",
        r"\1[REDACTED]",
        preview,
    )
    return preview[:API_ERROR_BODY_PREVIEW_CHAR_LIMIT]


def latest_artifacts_by_name(
    artifacts: Iterable[Mapping[str, JSONValue]],
) -> list[Mapping[str, JSONValue]]:
    """Keep the newest upload for each logical artifact name across run attempts.

    Args:
        artifacts: Artifact uploads returned by the workflow-run API.

    Returns:
        The latest upload for each artifact name, sorted by name.

    Raises:
        ValueError: If duplicate uploads cannot be ordered deterministically.
    """
    latest: dict[str, Mapping[str, JSONValue]] = {}
    for artifact in artifacts:
        name = artifact.get("name")
        if not isinstance(name, str) or not name:
            msg = f"artifact has invalid name: {artifact!r}"
            raise ValueError(msg)
        previous = latest.get(name)
        if previous is None:
            latest[name] = artifact
            continue

        current_created = artifact.get("created_at")
        previous_created = previous.get("created_at")
        current_id = artifact.get("id")
        previous_id = previous.get("id")
        if (
            not isinstance(current_created, str)
            or not isinstance(previous_created, str)
            or not isinstance(current_id, int)
            or isinstance(current_id, bool)
            or not isinstance(previous_id, int)
            or isinstance(previous_id, bool)
        ):
            msg = f"duplicate artifact name {name!r} lacks creation time or artifact ID"
            raise ValueError(msg)
        if (current_created, current_id) > (previous_created, previous_id):
            latest[name] = artifact
    return [latest[name] for name in sorted(latest)]


def is_main_branch_publication_run(event_name: str, ref: str) -> bool:
    """Return whether an Actions run is an uncapped push to the main branch."""
    return event_name == "push" and ref == "refs/heads/main"


def artifacts_in_validation_budget(
    artifacts: Iterable[Mapping[str, JSONValue]],
    *,
    exclude_documentation_publication_artifacts: bool = False,
) -> list[Mapping[str, JSONValue]]:
    """Apply the 10 MB evidence budget, with a main-publication-only render exception.

    Only the infrequent push to main may exclude the three temporary README/wiki render
    inputs. Pull-request runs count every artifact, regardless of its name, so rapid
    prototyping cannot evade the 10 MB limit by using a documentation artifact name.

    Args:
        artifacts: Latest upload for each logical artifact name.
        exclude_documentation_publication_artifacts: True only for a push to main.

    Returns:
        Non-documentation artifacts for the main-push size report, or every artifact otherwise.
    """
    if not exclude_documentation_publication_artifacts:
        return list(artifacts)
    return [
        artifact
        for artifact in artifacts
        if artifact.get("name") not in DOCUMENTATION_PUBLICATION_ARTIFACTS
    ]


def accumulated_size(artifacts: Iterable[Mapping[str, JSONValue]]) -> int:
    """Return the accumulated stored size of workflow artifacts in bytes.

    Args:
        artifacts: Workflow artifact records containing stored byte sizes.

    Returns:
        Total stored artifact size measured in bytes.

    Raises:
        ValueError: Raised when an artifact has an invalid stored byte size.
    """
    total = 0
    for artifact in artifacts:
        size = artifact.get("size_in_bytes")
        if not isinstance(size, int) or size < 0:
            msg = f"artifact has invalid size_in_bytes: {artifact!r}"
            raise ValueError(msg)
        total += size
    return total


def _github_error_detail(error_body: bytes) -> str | None:
    """Extract a bounded human-readable message from a GitHub JSON error body.

    Args:
        error_body: Bounded response bytes read from a failed API request.

    Returns:
        A trimmed GitHub error message, or None when the body has no usable message.
    """
    try:
        payload = json.loads(error_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    detail = payload.get("message")
    if not isinstance(detail, str) or not detail.strip():
        return None
    return detail.strip()[:API_ERROR_MESSAGE_CHAR_LIMIT]


def _response_header_suffixes(
    response: http.client.HTTPResponse,
    error_body: bytes,
) -> tuple[str, str]:
    """Format bounded response-header diagnostics for an HTTP API error.

    Args:
        response: HTTP response carrying status and diagnostic headers.
        error_body: Bounded response body read from the failed request.

    Returns:
        Header suffixes for safe, bounded request diagnostics.
    """
    header_details = []
    for header, label in (
        ("X-GitHub-Request-Id", "request_id"),
        ("X-Accepted-GitHub-Permissions", "accepted_permissions"),
        ("X-RateLimit-Resource", "rate_limit_resource"),
        ("X-RateLimit-Remaining", "rate_limit_remaining"),
    ):
        value = response.getheader(header)
        if isinstance(value, str) and value.strip():
            bounded_value = value.strip()[:API_ERROR_MESSAGE_CHAR_LIMIT]
            header_details.append(f"{label}={bounded_value}")
    response_header_names = sorted(
        {
            name.strip().lower()
            for name, _value in response.getheaders()
            if isinstance(name, str) and name.strip()
        }
    )[:20]
    header_suffix = f" headers=[{'; '.join(header_details)}]" if header_details else ""
    response_suffix = (
        f" response_header_names=[{', '.join(response_header_names)}]"
        f" error_body_bytes_read={len(error_body)}"
    )
    return header_suffix, response_suffix


def _artifact_response_error_message(
    response: http.client.HTTPResponse,
    error_body: bytes,
) -> str:
    """Build the bounded diagnostic for a non-success artifact API response.

    Args:
        response: HTTP response returned by the GitHub API.
        error_body: Bounded response bytes read from the failed request.

    Returns:
        A diagnostic message with safe response metadata and redacted body preview.
    """
    header_suffix, response_suffix = _response_header_suffixes(response, error_body)
    status = f"HTTP {response.status} {response.reason}{header_suffix}{response_suffix}"
    detail = _github_error_detail(error_body)
    if detail is not None:
        return f"GitHub artifact API request failed: {status}: {detail}"
    preview = _safe_error_body_preview(error_body)
    body_suffix = f": response_body_preview={preview!r}" if preview else ""
    return f"GitHub artifact API request failed: {status}{body_suffix}"


def request_artifact_payload(
    connection: http.client.HTTPSConnection,
    request_path: str,
    headers: Mapping[str, str],
) -> JSONValue:
    """Request and decode one GitHub artifact API response.

    Args:
        connection: Open HTTPS connection to the GitHub API.
        request_path: API path and query string for the requested artifact page.
        headers: Authentication and version headers sent with the request.

    Returns:
        Decoded JSON payload from a successful HTTP response.

    Raises:
        RuntimeError: If the GitHub API returns a non-success HTTP status.
    """
    request_headers = dict(headers)
    request_headers.setdefault("User-Agent", API_USER_AGENT)
    connection.request("GET", request_path, headers=request_headers)
    response = connection.getresponse()
    if response.status != http.client.OK:
        error_body = response.read(API_ERROR_BODY_BYTES)
        msg = _artifact_response_error_message(response, error_body)
        raise RuntimeError(msg)
    return cast("JSONValue", json.loads(response.read()))


def fetch_artifact_page(
    repository: str, run_id: int, token: str, page: int
) -> list[Mapping[str, JSONValue]]:
    """Fetch one paginated workflow-artifact response.

    Args:
        repository: Owner and repository name for the workflow run.
        run_id: Identifier of the workflow run to inspect.
        token: GitHub API token used for authentication.
        page: One-based artifact page number to request.

    Returns:
        Artifact records returned for the requested page.

    Raises:
        RuntimeError: If HTTPS fails or the API returns an error status.
        TypeError: If the JSON response does not have the expected object/list structure.
    """
    query = urlencode({"per_page": PAGE_SIZE, "page": page})
    request_path = f"/repos/{repository}/actions/runs/{run_id}/artifacts?{query}"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": API_VERSION,
    }
    connection = http.client.HTTPSConnection("api.github.com", timeout=20)
    try:
        payload = request_artifact_payload(connection, request_path, headers)
    except (http.client.HTTPException, OSError) as exc:
        msg = f"GitHub artifact API request failed: {exc}"
        raise RuntimeError(msg) from exc
    except json.JSONDecodeError as exc:
        msg = "GitHub artifact API returned invalid JSON"
        raise RuntimeError(msg) from exc
    finally:
        connection.close()

    if not isinstance(payload, dict):
        msg = "GitHub artifact API response must be an object"
        raise TypeError(msg)
    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, list):
        msg = "GitHub artifact API response has no artifact list"
        raise TypeError(msg)
    normalized: list[Mapping[str, JSONValue]] = []
    for item in artifacts:
        if not isinstance(item, dict):
            msg = "GitHub artifact API returned a malformed artifact list"
            raise TypeError(msg)
        normalized.append(item)
    return normalized


def fetch_run_artifacts(repository: str, run_id: int, token: str) -> list[Mapping[str, JSONValue]]:
    """Fetch every artifact belonging to one workflow run.

    Args:
        repository: Owner and repository name for the workflow run.
        run_id: Identifier of the workflow run to inspect.
        token: GitHub API token used for authentication.

    Returns:
        All artifact records from the workflow run.
    """
    artifacts: list[Mapping[str, JSONValue]] = []
    page = 1
    while True:
        batch = fetch_artifact_page(repository, run_id, token, page)
        artifacts.extend(batch)
        if len(batch) < PAGE_SIZE:
            return artifacts
        page += 1


def main() -> int:
    """Report artifact sizes and enforce the limit for every non-main run.

    Returns:
        Process status indicating whether the artifact budget was satisfied.
    """
    repository = os.environ.get("GITHUB_REPOSITORY", "").strip()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    run_id_text = os.environ.get("GITHUB_RUN_ID", "").strip()
    if not repository or not token or not run_id_text:
        sys.stderr.write("GITHUB_REPOSITORY, GITHUB_TOKEN, and GITHUB_RUN_ID are required\n")
        return 2
    try:
        run_id = int(run_id_text)
    except ValueError:
        sys.stderr.write(f"GITHUB_RUN_ID is not an integer: {run_id_text!r}\n")
        return 2

    uploads = fetch_run_artifacts(repository, run_id, token)
    artifacts = latest_artifacts_by_name(uploads)
    is_main_branch_publication = is_main_branch_publication_run(
        os.environ.get("GITHUB_EVENT_NAME", "").strip(),
        os.environ.get("GITHUB_REF", "").strip(),
    )
    documentation = [
        artifact
        for artifact in artifacts
        if is_main_branch_publication
        and artifact.get("name") in DOCUMENTATION_PUBLICATION_ARTIFACTS
    ]
    validation_artifacts = artifacts_in_validation_budget(
        artifacts,
        exclude_documentation_publication_artifacts=is_main_branch_publication,
    )
    total = accumulated_size(validation_artifacts)
    documentation_total = accumulated_size(documentation)
    if is_main_branch_publication:
        sys.stdout.write(
            f"artifact-budget=not-enforced "
            f"main_push_artifact_bytes={total + documentation_total} "
            f"other_artifacts={len(validation_artifacts)} "
            f"documentation_artifacts={len(documentation)} "
            f"documentation_bytes={documentation_total} uploads={len(uploads)}\n"
        )
    else:
        sys.stdout.write(
            f"artifact-budget={total}/{MAX_ARTIFACT_BYTES} bytes "
            f"validation_artifacts={len(validation_artifacts)} "
            f"uploads={len(uploads)}\n"
        )
    for artifact in sorted(validation_artifacts, key=lambda item: str(item.get("name", ""))):
        sys.stdout.write(
            f"artifact={artifact.get('name', '<unnamed>')} size={artifact['size_in_bytes']} bytes\n"
        )
    for artifact in sorted(documentation, key=lambda item: str(item.get("name", ""))):
        sys.stdout.write(
            f"documentation-artifact={artifact.get('name', '<unnamed>')} "
            f"size={artifact['size_in_bytes']} bytes (main-push documentation render)\n"
        )

    if not is_main_branch_publication and total > MAX_ARTIFACT_BYTES:
        sys.stderr.write(
            "Accumulated artifact size exceeds the 10 MB limit by "
            f"{total - MAX_ARTIFACT_BYTES} bytes.\n"
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
