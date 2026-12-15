"""Validate and score immutable, artifact-only CAD scene-reasoning cases.

This module never starts FreeCAD, downloads artifacts, or calls a live model.
Artifacts must be downloaded separately and extracted before local SHA-256 checks.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

SCHEMA = "freecad-cloth.scene-reasoning-benchmark"
SCHEMA_VERSION = 1
CONDITIONS = ("images_only", "scene_map_only", "combined")
IMAGE_ORDER_VARIANTS = ("original", "reversed")
REQUIRED_CASE_FAMILIES = (
    "invalid_sketcher_boundary_vs_valid_geometry",
    "wrong_or_reversed_semantic_seam",
    "local_to_world_transform_or_front_back_error",
    "garment_group_contact_vs_requested_clearance",
    "body_penetration_vs_intercloth_clearance_failure",
    "valid_drape_topology_seams_and_fit_measurements",
)
TECHNICAL_FAILURE_STAGES = (
    "pattern_construction",
    "pattern_topology",
    "sewing_preview",
    "initial_placement",
    "drape",
)
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SHA40 = re.compile(r"^[0-9a-f]{40}$")
type JsonValue = str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None
type JsonObject = dict[str, JsonValue]


def canonical_json_sha256(value: JsonValue) -> str:
    """Return the stable SHA-256 digest of a JSON-compatible value.

    Args:
        value: JSON-compatible value whose canonical encoding is hashed.

    Returns:
        Lowercase SHA-256 digest of the canonical UTF-8 JSON bytes.
    """
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    """Hash a file in bounded chunks without loading it into memory.

    Args:
        path: File whose exact bytes are hashed.

    Returns:
        Lowercase SHA-256 digest of the file contents.
    """
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> JsonObject:
    """Load a JSON object and reject non-object roots.

    Args:
        path: UTF-8 JSON file to read.

    Returns:
        Parsed top-level mapping.

    Raises:
        ValueError: If the JSON root is not an object.
        JSONDecodeError: If the file contains invalid JSON syntax.
    """
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def _mapping(value: JsonValue, label: str, errors: list[str]) -> Mapping[str, JsonValue]:
    """Return an object mapping or record a schema error.

    Args:
        value: Candidate JSON value.
        label: Human-readable schema path for diagnostics.
        errors: Mutable diagnostic list receiving any type mismatch.

    Returns:
        Mapping value, or an empty mapping when the input is not an object.
    """
    if not isinstance(value, Mapping):
        errors.append(f"{label} must be an object")
        return {}
    return value


def _asset_identity(asset: Mapping[str, JsonValue]) -> tuple[str | None, str | None, str | None]:
    """Return the path, digest and type tuple used to compare evidence identity.

    Args:
        asset: Asset record from one evidence condition.

    Returns:
        Stable path, SHA-256 and kind values, with malformed fields represented by None.
    """
    path, digest, kind = asset.get("path"), asset.get("sha256"), asset.get("kind")
    return (
        path if isinstance(path, str) else None,
        digest if isinstance(digest, str) else None,
        kind if isinstance(kind, str) else None,
    )


def _validate_asset_list(
    value: JsonValue, label: str, errors: list[str]
) -> list[Mapping[str, JsonValue]]:
    """Validate and return one evidence asset array.

    Args:
        value: Candidate asset list decoded from JSON.
        label: Human-readable schema path for diagnostics.
        errors: Mutable diagnostic list receiving any invalid entry details.

    Returns:
        Parsed asset mappings; malformed entries become empty mappings.
    """
    if not isinstance(value, list):
        errors.append(f"{label} must be an array")
        return []
    result: list[Mapping[str, JsonValue]] = []
    for index, raw in enumerate(value):
        asset = _mapping(raw, f"{label}[{index}]", errors)
        path = asset.get("path")
        kind = asset.get("kind")
        digest = asset.get("sha256")
        if (
            not isinstance(path, str)
            or not path
            or Path(path).is_absolute()
            or ".." in Path(path).parts
        ):
            errors.append(f"{label}[{index}].path must be a safe artifact-relative path")
        if kind not in {"image", "scene_map", "report", "log"}:
            errors.append(f"{label}[{index}].kind must be image, scene_map, report, or log")
        if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
            errors.append(f"{label}[{index}].sha256 must be a 64-character lowercase SHA-256")
        result.append(asset)
    return result


def validate_dataset(dataset: Mapping[str, JsonValue]) -> tuple[str, ...]:
    """Validate schema, immutable provenance, matched triplets and coverage gaps.

    Args:
        dataset: Parsed benchmark dataset mapping.

    Returns:
        All schema and condition-matching violations; empty when valid.
    """
    errors: list[str] = []
    if dataset.get("schema") != SCHEMA:
        errors.append(f"schema must equal {SCHEMA}")
    if dataset.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must equal {SCHEMA_VERSION}")

    prompt = dataset.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        errors.append("prompt must be a non-empty fixed string")
    elif dataset.get("prompt_sha256") != hashlib.sha256(prompt.encode("utf-8")).hexdigest():
        errors.append("prompt_sha256 does not match the exact prompt bytes")

    answer_schema = _mapping(dataset.get("answer_schema"), "answer_schema", errors)
    if not isinstance(answer_schema.get("id"), str) or not answer_schema.get("id"):
        errors.append("answer_schema.id is required")
    fields = answer_schema.get("required_fields")
    required_fields = {
        "first_failed_stage",
        "technical_status",
        "visual_quality_status",
        "verdict",
        "piece_ids",
        "edge_ids",
        "landmark_ids",
        "group_relations",
        "coordinates_mm",
        "metrics",
        "cross_view_consistent",
        "claims",
        "unsupported_claims",
        "rationale",
    }
    if not isinstance(fields, list) or set(fields) != required_fields:
        errors.append("answer_schema.required_fields must define the fixed response contract")

    coverage = _mapping(dataset.get("case_family_coverage"), "case_family_coverage", errors)
    for family in REQUIRED_CASE_FAMILIES:
        entry = _mapping(coverage.get(family), f"case_family_coverage.{family}", errors)
        if entry.get("status") not in {"not_seeded", "partial", "seeded"}:
            errors.append(f"case_family_coverage.{family}.status is invalid")
        if not isinstance(entry.get("note"), str) or not entry.get("note"):
            errors.append(f"case_family_coverage.{family}.note is required")

    cases = dataset.get("matched_cases")
    if not isinstance(cases, list) or not cases:
        errors.append("matched_cases must contain at least one frozen comparison case")
        cases = []
    seen_ids: set[str] = set()
    for case_index, raw_case in enumerate(cases):
        label = f"matched_cases[{case_index}]"
        case = _mapping(raw_case, label, errors)
        case_id = case.get("case_id")
        if not isinstance(case_id, str) or not case_id.strip():
            errors.append(f"{label}.case_id is required")
        elif case_id in seen_ids:
            errors.append(f"duplicate case_id {case_id}")
        else:
            seen_ids.add(case_id)
        if case.get("matched_case") is not True:
            errors.append(f"{label} must explicitly be marked matched_case=true")
        if not isinstance(case.get("scene_id"), str) or not case.get("scene_id"):
            errors.append(f"{label}.scene_id is required")
        if case.get("prompt_id") != dataset.get("prompt_id"):
            errors.append(f"{label}.prompt_id differs from dataset prompt_id")
        if case.get("answer_schema_id") != answer_schema.get("id"):
            errors.append(f"{label}.answer_schema_id differs from answer schema")

        provenance = _mapping(case.get("provenance"), f"{label}.provenance", errors)
        if (
            not isinstance(provenance.get("source_sha"), str)
            or _SHA40.fullmatch(provenance.get("source_sha", "")) is None
        ):
            errors.append(f"{label}.provenance.source_sha must be a full Git SHA")
        if (
            not isinstance(provenance.get("workflow_run_id"), int)
            or provenance.get("workflow_run_id", 0) <= 0
        ):
            errors.append(f"{label}.provenance.workflow_run_id must be positive")
        if (
            not isinstance(provenance.get("workflow_attempt"), int)
            or provenance.get("workflow_attempt", 0) <= 0
        ):
            errors.append(f"{label}.provenance.workflow_attempt must be positive")
        if (
            not isinstance(provenance.get("artifact_id"), int)
            or provenance.get("artifact_id", 0) <= 0
        ):
            errors.append(f"{label}.provenance.artifact_id must be positive")
        if (
            not isinstance(provenance.get("artifact_sha256"), str)
            or _SHA256.fullmatch(provenance.get("artifact_sha256", "")) is None
        ):
            errors.append(f"{label}.provenance.artifact_sha256 must be a SHA-256 digest")
        if provenance.get("model_version") != "not_run":
            errors.append(
                f"{label}.provenance.model_version must be not_run until inference is actually performed"
            )

        conditions = _mapping(
            case.get("evidence_conditions"), f"{label}.evidence_conditions", errors
        )
        if set(conditions) != set(CONDITIONS):
            errors.append(f"{label} must define exactly the three evidence conditions")
        condition_assets: dict[str, set[tuple[str | None, str | None, str | None]]] = {}
        for condition_name in CONDITIONS:
            condition = _mapping(
                conditions.get(condition_name), f"{label}.{condition_name}", errors
            )
            if condition.get("scene_id") != case.get("scene_id"):
                errors.append(
                    f"{label}.{condition_name}.scene_id must be identical across conditions"
                )
            if condition.get("prompt_id") != dataset.get("prompt_id"):
                errors.append(
                    f"{label}.{condition_name}.prompt_id must be identical across conditions"
                )
            if condition.get("answer_schema_id") != answer_schema.get("id"):
                errors.append(
                    f"{label}.{condition_name}.answer_schema_id must be identical across conditions"
                )
            assets = _validate_asset_list(
                condition.get("assets"), f"{label}.{condition_name}.assets", errors
            )
            kinds = {asset.get("kind") for asset in assets}
            if condition_name == "images_only" and ("image" not in kinds or "scene_map" in kinds):
                errors.append(f"{label}.images_only must contain images and no scene map")
            if condition_name == "scene_map_only" and (
                "scene_map" not in kinds or "image" in kinds
            ):
                errors.append(f"{label}.scene_map_only must contain a scene map and no images")
            if condition_name == "combined" and not {"image", "scene_map"} <= kinds:
                errors.append(f"{label}.combined must contain both images and a scene map")
            condition_assets[condition_name] = {_asset_identity(asset) for asset in assets}
        images_condition = conditions.get("images_only", {})
        raw_images: list[JsonValue] = []
        if isinstance(images_condition, Mapping):
            raw_image_values = images_condition.get("assets", [])
            if isinstance(raw_image_values, list):
                raw_images = raw_image_values
        image_paths = {
            str(asset.get("path"))
            for asset in raw_images
            if isinstance(asset, Mapping) and asset.get("kind") == "image"
        }
        raw_viewpoint_variants = case.get("viewpoint_variants", {})
        if not isinstance(raw_viewpoint_variants, Mapping):
            errors.append(f"{label}.viewpoint_variants must be an object")
        else:
            for variant_name, raw_variant in raw_viewpoint_variants.items():
                variant_label = f"{label}.viewpoint_variants.{variant_name}"
                if (
                    not isinstance(variant_name, str)
                    or not variant_name
                    or variant_name == "all_evidence"
                ):
                    errors.append(f"{variant_label} has an invalid or reserved name")
                variant = _mapping(raw_variant, variant_label, errors)
                if variant.get("view_family") not in {"oblique", "orthographic", "mixed"}:
                    errors.append(f"{variant_label}.view_family is invalid")
                if not isinstance(variant.get("description"), str) or not variant.get(
                    "description"
                ):
                    errors.append(f"{variant_label}.description is required")
                paths = variant.get("asset_paths")
                if (
                    not isinstance(paths, list)
                    or not paths
                    or not all(isinstance(path, str) and path for path in paths)
                ):
                    errors.append(f"{variant_label}.asset_paths must be a non-empty string array")
                else:
                    string_paths = [path for path in paths if isinstance(path, str)]
                    if len(paths) != len(set(string_paths)):
                        errors.append(f"{variant_label}.asset_paths must not contain duplicates")
                    if not set(string_paths) <= image_paths:
                        errors.append(
                            f"{variant_label}.asset_paths must reference frozen image assets"
                        )
                    if variant.get("view_family") in {"oblique", "mixed"} and not any(
                        "axonometric" in path.lower() for path in string_paths
                    ):
                        errors.append(f"{variant_label} must include an axonometric image")
        if (
            "images_only" in condition_assets
            and "scene_map_only" in condition_assets
            and "combined" in condition_assets
        ):
            image_assets = {
                asset for asset in condition_assets["images_only"] if asset[2] == "image"
            }
            map_assets = {
                asset for asset in condition_assets["scene_map_only"] if asset[2] == "scene_map"
            }
            combined_assets = condition_assets["combined"]
            if not image_assets <= combined_assets or not map_assets <= combined_assets:
                errors.append(
                    f"{label}.combined must use the exact same images and scene map assets as the isolated conditions"
                )

        ground_truth = _mapping(case.get("ground_truth"), f"{label}.ground_truth", errors)
        if ground_truth.get("first_failed_stage") not in {
            "pattern_construction",
            "pattern_topology",
            "sewing_preview",
            "initial_placement",
            "drape",
            "fit_review",
            "none",
            "unknown",
        }:
            errors.append(f"{label}.ground_truth.first_failed_stage is invalid")
        if ground_truth.get("technical_status") not in {"pass", "fail", "uncertain"}:
            errors.append(f"{label}.ground_truth.technical_status is invalid")
        if ground_truth.get("visual_quality_status") not in {"accept", "reject", "not_assessed"}:
            errors.append(f"{label}.ground_truth.visual_quality_status is invalid")
        if ground_truth.get("verdict") not in {"accept", "reject", "uncertain"}:
            errors.append(f"{label}.ground_truth.verdict is invalid")

    supplementary = dataset.get("supplementary_cases", [])
    if not isinstance(supplementary, list):
        errors.append("supplementary_cases must be an array")
    else:
        for index, raw in enumerate(supplementary):
            item = _mapping(raw, f"supplementary_cases[{index}]", errors)
            if item.get("matched_case") is not False:
                errors.append(f"supplementary_cases[{index}] must be marked matched_case=false")
            if item.get("scene_map_status") not in {"available", "missing", "partial"}:
                errors.append(f"supplementary_cases[{index}].scene_map_status is invalid")
            _validate_asset_list(item.get("assets"), f"supplementary_cases[{index}].assets", errors)
    return tuple(errors)


def verify_case_assets(
    dataset: Mapping[str, JsonValue], case_id: str, artifact_root: Path
) -> tuple[str, ...]:
    """Verify matched-triplet or supplementary assets against their SHA-256 digests.

    Args:
        dataset: Parsed benchmark dataset.
        case_id: Frozen matched or supplementary case identifier.
        artifact_root: Directory containing the extracted artifact archive tree.

    Returns:
        Missing-asset or digest-mismatch diagnostics; empty when all files verify.
    """
    matched_cases = dataset.get("matched_cases", [])
    matched_case = next(
        (
            item
            for item in matched_cases
            if isinstance(item, Mapping) and item.get("case_id") == case_id
        ),
        None,
    )
    if matched_case is not None:
        conditions = matched_case.get("evidence_conditions", {})
        assets = [
            asset
            for condition_name in CONDITIONS
            for asset in conditions.get(condition_name, {}).get("assets", [])
        ]
    else:
        supplementary_cases = dataset.get("supplementary_cases", [])
        supplementary_case = next(
            (
                item
                for item in supplementary_cases
                if isinstance(item, Mapping) and item.get("case_id") == case_id
            ),
            None,
        )
        if supplementary_case is None:
            return (f"unknown benchmark case: {case_id}",)
        assets = supplementary_case.get("assets", [])

    seen: set[tuple[str, str]] = set()
    errors: list[str] = []
    for asset in assets:
        path_text = str(asset.get("path", ""))
        expected = str(asset.get("sha256", ""))
        key = (path_text, expected)
        if key in seen:
            continue
        seen.add(key)
        path = artifact_root / path_text
        if not path.is_file():
            errors.append(f"missing asset: {path_text}")
        elif sha256_file(path) != expected:
            errors.append(f"SHA-256 mismatch: {path_text}")
    return tuple(errors)


def verify_artifact_archive(path: Path, expected_sha256: str) -> None:
    """Verify a downloaded GitHub artifact ZIP against its pinned digest.

    Args:
        path: Downloaded artifact archive.
        expected_sha256: Digest recorded by the GitHub artifact metadata.

    Raises:
        ValueError: If the expected digest is malformed, the file is absent, or bytes differ.
    """
    if _SHA256.fullmatch(expected_sha256) is None:
        raise ValueError("expected artifact digest must be a 64-character lowercase SHA-256")
    if not path.is_file():
        raise ValueError(f"artifact archive does not exist: {path}")
    actual = sha256_file(path)
    if actual != expected_sha256:
        raise ValueError(
            f"artifact archive SHA-256 mismatch: expected {expected_sha256}, got {actual}"
        )


def validate_response(
    response: Mapping[str, JsonValue], answer_schema: Mapping[str, JsonValue]
) -> tuple[str, ...]:
    """Validate a saved model or human response before scoring it.

    Args:
        response: Parsed response record to check.
        answer_schema: Versioned answer schema defining fields and enumerations.

    Returns:
        All response contract violations; empty when the record is valid.
    """
    errors: list[str] = []
    required = set(answer_schema.get("required_fields", []))
    if set(response) != required:
        missing = sorted(required - set(response))
        extra = sorted(set(response) - required)
        if missing:
            errors.append("response missing fields: " + ", ".join(missing))
        if extra:
            errors.append("response has unexpected fields: " + ", ".join(extra))
    enums = {
        "first_failed_stage": set(answer_schema.get("first_failed_stage_enum", [])),
        "technical_status": set(answer_schema.get("technical_status_enum", [])),
        "visual_quality_status": set(answer_schema.get("visual_quality_status_enum", [])),
        "verdict": set(answer_schema.get("verdict_enum", [])),
    }
    for field, allowed in enums.items():
        if response.get(field) not in allowed:
            errors.append(f"response.{field} is outside the declared enum")
    for field in ("piece_ids", "edge_ids", "landmark_ids", "claims", "unsupported_claims"):
        value = response.get(field)
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            errors.append(f"response.{field} must be an array of strings")
    errors.extend(
        f"response.{field} must be an object"
        for field in ("group_relations", "coordinates_mm", "metrics")
        if not isinstance(response.get(field), Mapping)
    )
    coordinates = response.get("coordinates_mm")
    if isinstance(coordinates, Mapping):
        for name, point in coordinates.items():
            if (
                not isinstance(name, str)
                or not isinstance(point, Sequence)
                or isinstance(point, (str, bytes))
                or len(point) != 3
                or not all(
                    isinstance(value, (int, float)) and math.isfinite(float(value))
                    for value in point
                )
            ):
                errors.append(
                    f"response.coordinates_mm.{name} must be a finite three-number vector"
                )
    metrics = response.get("metrics")
    if isinstance(metrics, Mapping):
        for name, value in metrics.items():
            if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                errors.append(f"response.metrics.{name} must be finite numeric data")
    if not isinstance(response.get("cross_view_consistent"), bool):
        errors.append("response.cross_view_consistent must be a boolean")
    if not isinstance(response.get("rationale"), str):
        errors.append("response.rationale must be a string")
    claims = response.get("claims", [])
    unsupported = response.get("unsupported_claims", [])
    if (
        isinstance(claims, list)
        and isinstance(unsupported, list)
        and not set(unsupported) <= set(claims)
    ):
        errors.append("response.unsupported_claims must be a subset of response.claims")
    return tuple(errors)


def _ordered_assets(condition: Mapping[str, JsonValue], image_order: str) -> list[JsonValue]:
    """Return a copied evidence list with an optional image-only order permutation.

    Args:
        condition: Frozen evidence-condition mapping.
        image_order: Either the canonical order or a complete reversal of image entries.

    Returns:
        A new asset list with identical asset records and non-image positions.

    Raises:
        ValueError: If the order variant is unsupported or no image assets exist.
    """
    if image_order not in IMAGE_ORDER_VARIANTS:
        raise ValueError(f"unknown image order variant: {image_order}")
    raw_assets = condition.get("assets")
    if not isinstance(raw_assets, list):
        raise ValueError("condition assets must be a list")
    assets = list(raw_assets)
    if image_order == "original":
        return assets
    image_positions = [
        index
        for index, asset in enumerate(assets)
        if isinstance(asset, Mapping) and asset.get("kind") == "image"
    ]
    if not image_positions:
        raise ValueError("reversed image order requires image evidence")
    image_assets = [assets[index] for index in image_positions]
    for position, asset in zip(image_positions, reversed(image_assets), strict=True):
        assets[position] = asset
    return assets


def _viewpoint_assets(
    condition: Mapping[str, JsonValue],
    case: Mapping[str, JsonValue],
    condition_name: str,
    viewpoint_variant: str,
) -> list[JsonValue]:
    """Select a frozen viewpoint subset while retaining non-image evidence.

    Args:
        condition: Frozen evidence-condition mapping.
        case: Matched case containing declared viewpoint variants.
        condition_name: Evidence condition being prepared.
        viewpoint_variant: Declared view subset, or all_evidence.

    Returns:
        A new asset list. Scene-map-only keeps its unchanged map asset.

    Raises:
        ValueError: If the requested viewpoint variant is not declared or its
            image assets are absent from this evidence condition.
    """
    raw_assets = condition.get("assets")
    if not isinstance(raw_assets, list):
        raise ValueError("condition assets must be a list")
    if viewpoint_variant == "all_evidence":
        return list(raw_assets)
    variants = case.get("viewpoint_variants", {})
    if not isinstance(variants, Mapping) or viewpoint_variant not in variants:
        raise ValueError(f"unknown viewpoint variant: {viewpoint_variant}")
    if condition_name == "scene_map_only":
        return list(raw_assets)
    variant = variants[viewpoint_variant]
    if not isinstance(variant, Mapping):
        raise ValueError(f"invalid viewpoint variant: {viewpoint_variant}")
    paths = variant.get("asset_paths")
    if (
        not isinstance(paths, list)
        or not paths
        or not all(isinstance(path, str) and path for path in paths)
    ):
        raise ValueError(f"viewpoint variant has no valid image paths: {viewpoint_variant}")
    string_paths = [path for path in paths if isinstance(path, str)]
    wanted = set(string_paths)
    image_assets = {
        str(asset.get("path")): asset
        for asset in raw_assets
        if isinstance(asset, Mapping) and asset.get("kind") == "image"
    }
    if not wanted <= set(image_assets):
        raise ValueError(
            f"viewpoint variant assets are unavailable in {condition_name}: {viewpoint_variant}"
        )
    selected_images = [image_assets[path] for path in string_paths]
    non_image_assets = [
        asset
        for asset in raw_assets
        if not isinstance(asset, Mapping) or asset.get("kind") != "image"
    ]
    return [*selected_images, *non_image_assets]


def build_condition_payload(
    dataset: Mapping[str, JsonValue],
    case_id: str,
    condition_name: str,
    *,
    image_order: str = "original",
    viewpoint_variant: str = "all_evidence",
) -> JsonObject:
    """Build a fixed-prompt evaluation payload for one evidence condition.

    Args:
        dataset: Parsed benchmark dataset.
        case_id: Frozen matched case identifier.
        condition_name: One of the three declared evidence conditions.
        image_order: Canonical or reversed order of the selected image entries.
        viewpoint_variant: Declared image subset, or all_evidence for the full set.

    Returns:
        Prompt, schema, provenance and selected asset references for the condition.

    Raises:
        ValueError: If the condition, case or requested viewpoint variant is invalid.
    """
    if condition_name not in CONDITIONS:
        raise ValueError(f"unknown evidence condition: {condition_name}")
    case = next(
        (item for item in dataset.get("matched_cases", []) if item.get("case_id") == case_id),
        None,
    )
    if case is None:
        raise ValueError(f"unknown matched case: {case_id}")
    condition = case["evidence_conditions"][condition_name]
    return {
        "case_id": case_id,
        "scene_id": case["scene_id"],
        "condition": condition_name,
        "prompt_id": dataset["prompt_id"],
        "prompt": dataset["prompt"],
        "prompt_sha256": dataset["prompt_sha256"],
        "answer_schema_id": dataset["answer_schema"]["id"],
        "answer_schema": dataset["answer_schema"],
        "assets": _ordered_assets(
            {"assets": _viewpoint_assets(condition, case, condition_name, viewpoint_variant)},
            image_order,
        ),
        "image_order_variant": image_order,
        "viewpoint_variant": viewpoint_variant,
        "model_version": case["provenance"]["model_version"],
        "external_inference_performed": False,
    }


def _set_scores(expected: Sequence[str], actual: Sequence[str]) -> dict[str, float]:
    """Calculate precision, recall and F1 for one localized identifier set.

    Args:
        expected: Ground-truth identifier sequence.
        actual: Response identifier sequence.

    Returns:
        Precision, recall and F1 values in the zero-to-one range.
    """
    expected_set, actual_set = set(expected), set(actual)
    if not expected_set and not actual_set:
        precision = recall = f1 = 1.0
    else:
        true_positive = len(expected_set & actual_set)
        precision = true_positive / len(actual_set) if actual_set else 0.0
        recall = true_positive / len(expected_set) if expected_set else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}


def _mapping_key_scores(
    expected: Mapping[str, JsonValue], actual: Mapping[str, JsonValue]
) -> JsonObject:
    """Report key coverage, including missing and unexpected response entries.

    Args:
        expected: Ground-truth mapping whose keys must be represented.
        actual: Response mapping being evaluated against the ground truth.

    Returns:
        Expected/actual key counts, missing and unexpected keys, and precision/recall/F1.
    """
    expected_keys, actual_keys = set(expected), set(actual)
    matched_count = len(expected_keys & actual_keys)
    if not expected_keys and not actual_keys:
        precision = recall = f1 = 1.0
    else:
        precision = matched_count / len(actual_keys) if actual_keys else 0.0
        recall = matched_count / len(expected_keys) if expected_keys else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "expected_count": len(expected_keys),
        "actual_count": len(actual_keys),
        "matched_count": matched_count,
        "missing_keys": sorted(expected_keys - actual_keys),
        "unexpected_keys": sorted(actual_keys - expected_keys),
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def _causal_order_consistent(response: Mapping[str, JsonValue]) -> bool:
    """Check that the reported first-failure stage agrees with technical and visual verdicts.

    Args:
        response: A response mapping that has already passed answer-schema validation.

    Returns:
        True when stage, technical status, visual status, and overall verdict follow
        the repository's technical-before-visual evaluation order.
    """
    stage = response.get("first_failed_stage")
    technical_status = response.get("technical_status")
    visual_status = response.get("visual_quality_status")
    verdict = response.get("verdict")

    if stage in TECHNICAL_FAILURE_STAGES:
        return visual_status == "not_assessed" and (
            (technical_status == "fail" and verdict == "reject")
            or (technical_status == "uncertain" and verdict == "uncertain")
        )
    if stage == "fit_review":
        return (
            technical_status == "pass"
            and (
                (visual_status == "reject" and verdict == "reject")
                or (visual_status == "not_assessed" and verdict == "uncertain")
            )
        )
    if stage == "none":
        return technical_status == "pass" and (
            (visual_status == "accept" and verdict == "accept")
            or (visual_status == "reject" and verdict == "reject")
            or (visual_status == "not_assessed" and verdict == "uncertain")
        )
    return visual_status == "not_assessed" and (
        (technical_status == "fail" and verdict == "reject")
        or (technical_status == "uncertain" and verdict == "uncertain")
    )


def score_response(
    ground_truth: Mapping[str, JsonValue], response: Mapping[str, JsonValue]
) -> JsonObject:
    """Score causal classification, localization, coordinates and unsupported claims.

    Args:
        ground_truth: Frozen adjudicated expectations for the selected case.
        response: Validated response record for one evidence condition.

    Returns:
        Deterministic per-category metrics, errors and false-pass/fail indicators.
    """
    set_scores = {
        field: _set_scores(ground_truth.get(field, []), response.get(field, []))
        for field in ("piece_ids", "edge_ids", "landmark_ids")
    }

    expected_relations_value = ground_truth.get("group_relations", {})
    actual_relations_value = response.get("group_relations", {})
    expected_relations = (
        expected_relations_value if isinstance(expected_relations_value, dict) else {}
    )
    actual_relations = actual_relations_value if isinstance(actual_relations_value, dict) else {}
    relation_key_coverage = _mapping_key_scores(expected_relations, actual_relations)
    relation_keys = set(expected_relations) | set(actual_relations)
    relation_correct = sum(
        key in expected_relations
        and key in actual_relations
        and actual_relations[key] == expected_relations[key]
        for key in relation_keys
    )
    group_relation_accuracy = relation_correct / len(relation_keys) if relation_keys else 1.0

    expected_coordinates_value = ground_truth.get("coordinates_mm", {})
    actual_coordinates_value = response.get("coordinates_mm", {})
    expected_coordinates = (
        expected_coordinates_value if isinstance(expected_coordinates_value, dict) else {}
    )
    actual_coordinates = (
        actual_coordinates_value if isinstance(actual_coordinates_value, dict) else {}
    )
    coordinate_key_coverage = _mapping_key_scores(expected_coordinates, actual_coordinates)
    coordinate_errors: dict[str, float] = {}
    for name, expected in expected_coordinates.items():
        actual = actual_coordinates.get(name)
        if (
            isinstance(expected, Sequence)
            and not isinstance(expected, (str, bytes))
            and len(expected) == 3
            and isinstance(actual, Sequence)
            and not isinstance(actual, (str, bytes))
            and len(actual) == 3
            and all(
                isinstance(value, (int, float)) and math.isfinite(float(value))
                for value in (*expected, *actual)
            )
        ):
            coordinate_errors[name] = math.sqrt(
                sum((float(a) - float(e)) ** 2 for a, e in zip(actual, expected, strict=True))
            )
    coordinate_matched_rmse = (
        math.sqrt(
            sum(error * error for error in coordinate_errors.values()) / len(coordinate_errors)
        )
        if coordinate_errors
        else None
    )
    coordinate_complete = set(expected_coordinates) == set(actual_coordinates) and len(
        coordinate_errors
    ) == len(expected_coordinates)
    coordinate_rmse = coordinate_matched_rmse if coordinate_complete else None

    expected_metrics_value = ground_truth.get("metrics", {})
    actual_metrics_value = response.get("metrics", {})
    expected_metrics = expected_metrics_value if isinstance(expected_metrics_value, dict) else {}
    actual_metrics = actual_metrics_value if isinstance(actual_metrics_value, dict) else {}
    metric_key_coverage = _mapping_key_scores(expected_metrics, actual_metrics)
    metric_errors: dict[str, float] = {}
    for name, expected in expected_metrics.items():
        actual = actual_metrics.get(name)
        if (
            isinstance(expected, (int, float))
            and isinstance(actual, (int, float))
            and math.isfinite(float(expected))
            and math.isfinite(float(actual))
        ):
            metric_errors[name] = float(actual) - float(expected)
    metric_matched_rmse = (
        math.sqrt(sum(error * error for error in metric_errors.values()) / len(metric_errors))
        if metric_errors
        else None
    )
    metric_complete = set(expected_metrics) == set(actual_metrics) and len(metric_errors) == len(
        expected_metrics
    )
    metric_rmse = metric_matched_rmse if metric_complete else None

    claims = response.get("claims", [])
    unsupported = response.get("unsupported_claims", [])
    claim_count = len(claims) if isinstance(claims, list) else 0
    unsupported_count = len(unsupported) if isinstance(unsupported, list) else 0
    unsupported_claim_rate = unsupported_count / max(1, claim_count)

    expected_verdict = ground_truth.get("verdict")
    actual_verdict = response.get("verdict")
    return {
        "first_failed_stage_exact": response.get("first_failed_stage")
        == ground_truth.get("first_failed_stage"),
        "causal_order_consistent": _causal_order_consistent(response),
        "technical_status_exact": response.get("technical_status")
        == ground_truth.get("technical_status"),
        "visual_quality_status_exact": response.get("visual_quality_status")
        == ground_truth.get("visual_quality_status"),
        "verdict_exact": actual_verdict == expected_verdict,
        "false_pass": expected_verdict != "accept" and actual_verdict == "accept",
        "false_fail": expected_verdict == "accept" and actual_verdict == "reject",
        "entity_localization": set_scores,
        "group_relation_accuracy": group_relation_accuracy,
        "group_relation_key_coverage": relation_key_coverage,
        "coordinate_key_coverage": coordinate_key_coverage,
        "coordinate_errors_mm": coordinate_errors,
        "coordinate_matched_rmse_mm": coordinate_matched_rmse,
        "coordinate_rmse_mm": coordinate_rmse,
        "metric_key_coverage": metric_key_coverage,
        "metric_errors": metric_errors,
        "metric_matched_rmse": metric_matched_rmse,
        "metric_rmse": metric_rmse,
        "cross_view_consistent_exact": response.get("cross_view_consistent")
        == ground_truth.get("cross_view_consistent"),
        "unsupported_claim_count": unsupported_count,
        "claim_count": claim_count,
        "unsupported_claim_rate": unsupported_claim_rate,
    }


def _cli() -> int:
    """Run validation, asset verification, payload preparation or response scoring.

    Returns:
        Zero for success, or two when inputs fail validation or cannot be read.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset", type=Path, default=Path("benchmarks/scene-reasoning/v1/dataset.json")
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("validate", help="validate benchmark schema and evidence matching")
    verify = subparsers.add_parser(
        "verify-assets", help="check matched or supplementary extracted assets against SHA-256"
    )
    verify.add_argument("--case-id", required=True)
    verify.add_argument("--artifact-root", type=Path, required=True)
    prepare = subparsers.add_parser("prepare", help="emit a fixed-prompt evaluation payload")
    prepare.add_argument("--case-id", required=True)
    prepare.add_argument("--condition", choices=CONDITIONS, required=True)
    prepare.add_argument("--image-order", choices=IMAGE_ORDER_VARIANTS, default="original")
    prepare.add_argument("--viewpoint-variant", default="all_evidence")
    prepare.add_argument("--output", type=Path, required=True)
    score = subparsers.add_parser(
        "score", help="score a saved response JSON without live inference"
    )
    score.add_argument("--case-id", required=True)
    score.add_argument("--response", type=Path, required=True)
    score.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    try:
        dataset = load_json(args.dataset)
        errors = validate_dataset(dataset)
        if errors:
            print("\n".join(errors), file=sys.stderr)
            return 2
        if args.command == "validate":
            coverage = dataset.get("case_family_coverage", {})
            seeded = sum(item.get("status") == "seeded" for item in coverage.values())
            partial = sum(item.get("status") == "partial" for item in coverage.values())
            missing = sum(item.get("status") == "not_seeded" for item in coverage.values())
            print(
                f"scene-reasoning-benchmark=valid matched_cases={len(dataset['matched_cases'])} coverage_seeded={seeded} partial={partial} missing={missing}"
            )
            return 0
        if args.command == "verify-assets":
            errors = verify_case_assets(dataset, args.case_id, args.artifact_root)
            if errors:
                print("\n".join(errors), file=sys.stderr)
                return 2
            print(f"artifact-assets=verified case={args.case_id}")
            return 0
        if args.command == "prepare":
            payload = build_condition_payload(
                dataset,
                args.case_id,
                args.condition,
                image_order=args.image_order,
                viewpoint_variant=args.viewpoint_variant,
            )
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            print(f"evaluation-payload=written path={args.output}")
            return 0
        if args.command == "score":
            case = next(
                item for item in dataset["matched_cases"] if item["case_id"] == args.case_id
            )
            response = load_json(args.response)
            response_errors = validate_response(response, dataset["answer_schema"])
            if response_errors:
                print("\n".join(response_errors), file=sys.stderr)
                return 2
            result = score_response(case["ground_truth"], response)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            print(f"scoring=complete output={args.output}")
            return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(_cli())
