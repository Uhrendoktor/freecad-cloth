"""Tests for the artifact-only CAD scene-reasoning benchmark contract."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from tools.ci.scene_reasoning_benchmark import (
    CONDITIONS,
    JsonObject,
    build_condition_payload,
    canonical_json_sha256,
    score_response,
    validate_dataset,
    validate_response,
    verify_artifact_archive,
    verify_case_assets,
)

DATASET_PATH = Path("benchmarks/scene-reasoning/v1/dataset.json")


@pytest.fixture
def dataset() -> JsonObject:
    return json.loads(DATASET_PATH.read_text(encoding="utf-8"))


def test_frozen_dataset_satisfies_schema_and_condition_matching(dataset: JsonObject) -> None:
    assert validate_dataset(dataset) == ()
    assert len(dataset["matched_cases"]) == 3
    case = dataset["matched_cases"][0]
    assert set(case["evidence_conditions"]) == set(CONDITIONS)
    assert case["provenance"]["model_version"] == "not_run"


def test_prompt_hash_is_exact_utf8_digest(dataset: JsonObject) -> None:
    assert dataset["prompt_sha256"] == hashlib.sha256(dataset["prompt"].encode("utf-8")).hexdigest()


def test_condition_payload_uses_same_prompt_and_answer_schema(dataset: JsonObject) -> None:
    payloads = [
        build_condition_payload(dataset, "layered-outfit-metric-pass-visual-reject", name)
        for name in CONDITIONS
    ]
    assert {payload["prompt_sha256"] for payload in payloads} == {dataset["prompt_sha256"]}
    assert {payload["answer_schema_id"] for payload in payloads} == {dataset["answer_schema"]["id"]}
    assert [payload["condition"] for payload in payloads] == list(CONDITIONS)


def test_reversed_image_order_preserves_assets_and_scene_map(dataset: JsonObject) -> None:
    case_id = "layered-outfit-metric-pass-visual-reject"
    canonical = build_condition_payload(dataset, case_id, "combined")
    reversed_payload = build_condition_payload(dataset, case_id, "combined", image_order="reversed")
    canonical_assets = canonical["assets"]
    reversed_assets = reversed_payload["assets"]
    canonical_images = [asset for asset in canonical_assets if asset["kind"] == "image"]
    reversed_images = [asset for asset in reversed_assets if asset["kind"] == "image"]
    canonical_maps = [asset for asset in canonical_assets if asset["kind"] != "image"]
    reversed_maps = [asset for asset in reversed_assets if asset["kind"] != "image"]
    assert reversed_images == list(reversed(canonical_images))
    assert reversed_maps == canonical_maps
    assert {asset["sha256"] for asset in canonical_images} == {
        asset["sha256"] for asset in reversed_images
    }
    for field in ("scene_id", "prompt_id", "prompt", "prompt_sha256", "answer_schema_id"):
        assert reversed_payload[field] == canonical[field]
    assert reversed_payload["image_order_variant"] == "reversed"
    with pytest.raises(ValueError, match="requires image evidence"):
        build_condition_payload(dataset, case_id, "scene_map_only", image_order="reversed")


def test_dataset_declares_image_order_variants_without_claiming_model_evaluation(
    dataset: JsonObject,
) -> None:
    protocol = dataset["evaluation_protocol"]
    assert protocol["image_reordering_check"] == "seeded_payload_order_variants_not_evaluated"
    assert protocol["image_order_variants"] == ["original", "reversed"]
    assert protocol["live_model_inference_performed"] is False


def test_combined_condition_reuses_exact_isolated_assets(dataset: JsonObject) -> None:
    case = dataset["matched_cases"][0]
    images = {
        (asset["path"], asset["sha256"])
        for asset in case["evidence_conditions"]["images_only"]["assets"]
    }
    scene_map = {
        (asset["path"], asset["sha256"])
        for asset in case["evidence_conditions"]["scene_map_only"]["assets"]
    }
    combined = {
        (asset["path"], asset["sha256"])
        for asset in case["evidence_conditions"]["combined"]["assets"]
    }
    assert images | scene_map == combined


def test_incomplete_matched_case_is_rejected(dataset: JsonObject) -> None:
    broken = copy.deepcopy(dataset)
    del broken["matched_cases"][0]["evidence_conditions"]["scene_map_only"]
    assert any(
        "exactly the three evidence conditions" in error for error in validate_dataset(broken)
    )


def test_changed_prompt_without_updated_hash_is_rejected(dataset: JsonObject) -> None:
    broken = copy.deepcopy(dataset)
    broken["prompt"] += " Return JSON."
    assert any("prompt_sha256" in error for error in validate_dataset(broken))


def test_case_condition_cannot_change_scene_identity(dataset: JsonObject) -> None:
    broken = copy.deepcopy(dataset)
    broken["matched_cases"][0]["evidence_conditions"]["combined"]["scene_id"] = "different-scene"
    assert any("scene_id must be identical" in error for error in validate_dataset(broken))


def test_unseeded_case_families_are_reported_not_hidden(dataset: JsonObject) -> None:
    statuses = {value["status"] for value in dataset["case_family_coverage"].values()}
    assert "not_seeded" in statuses
    assert dataset["benchmark_status"] == "seeded_partial_not_accepted"


def test_asset_hash_verification_detects_missing_and_corrupt_files(
    dataset: JsonObject, tmp_path: Path
) -> None:
    case = dataset["matched_cases"][0]
    asset = case["evidence_conditions"]["scene_map_only"]["assets"][0]
    missing = verify_case_assets(dataset, case["case_id"], tmp_path)
    assert any("missing asset" in error for error in missing)
    asset_path = tmp_path / asset["path"]
    asset_path.parent.mkdir(parents=True)
    asset_path.write_bytes(b"not the pinned manifest")
    corrupt = verify_case_assets(dataset, case["case_id"], tmp_path)
    assert any("SHA-256 mismatch" in error for error in corrupt)


def test_asset_hash_verification_accepts_exact_extracted_file(
    dataset: JsonObject, tmp_path: Path
) -> None:
    broken = copy.deepcopy(dataset)
    case = broken["matched_cases"][0]
    image_bytes = b"frozen-image-fixture"
    map_bytes = b"frozen-scene-map-fixture"
    image_path = "artifact/final-front.png"
    map_path = "artifact/manifest.json"
    image_sha = hashlib.sha256(image_bytes).hexdigest()
    map_sha = hashlib.sha256(map_bytes).hexdigest()
    for condition_name in CONDITIONS:
        assets = []
        if condition_name in {"images_only", "combined"}:
            assets.append({"path": image_path, "kind": "image", "sha256": image_sha})
        if condition_name in {"scene_map_only", "combined"}:
            assets.append({"path": map_path, "kind": "scene_map", "sha256": map_sha})
        case["evidence_conditions"][condition_name]["assets"] = assets
    (tmp_path / image_path).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / image_path).write_bytes(image_bytes)
    (tmp_path / map_path).write_bytes(map_bytes)
    assert verify_case_assets(broken, case["case_id"], tmp_path) == ()


def test_artifact_archive_hash_verification(tmp_path: Path) -> None:
    archive = tmp_path / "artifact.zip"
    content = b"immutable-github-artifact-bytes"
    archive.write_bytes(content)
    verify_artifact_archive(archive, hashlib.sha256(content).hexdigest())
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        verify_artifact_archive(archive, "0" * 64)


def test_exact_case_response_scores_per_category(dataset: JsonObject) -> None:
    ground_truth = dataset["matched_cases"][0]["ground_truth"]
    response = {
        **{
            key: ground_truth[key]
            for key in (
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
            )
        },
        "claims": ["seams are within tolerance"],
        "unsupported_claims": [],
        "rationale": "The response exactly matches the frozen adjudication.",
    }
    result = score_response(ground_truth, response)
    assert result["first_failed_stage_exact"] is True
    assert result["entity_localization"]["piece_ids"]["f1"] == 1.0
    assert result["coordinate_rmse_mm"] == 0.0
    assert result["group_relation_accuracy"] == 1.0
    assert result["coordinate_key_coverage"]["f1"] == 1.0
    assert result["metric_key_coverage"]["f1"] == 1.0
    assert result["group_relation_key_coverage"]["f1"] == 1.0
    assert result["verdict_exact"] is True
    assert result["false_pass"] is False


def test_response_score_penalizes_missing_and_unexpected_mapping_keys(dataset: JsonObject) -> None:
    """Do not let partial geometry or metric maps receive complete-response scores."""
    truth = dataset["matched_cases"][0]["ground_truth"]
    response: JsonObject = {
        "group_relations": copy.deepcopy(truth["group_relations"]),
        "coordinates_mm": copy.deepcopy(truth["coordinates_mm"]),
        "metrics": copy.deepcopy(truth["metrics"]),
    }
    assert isinstance(response["group_relations"], dict)
    assert isinstance(response["coordinates_mm"], dict)
    assert isinstance(response["metrics"], dict)
    response["group_relations"].pop("shirt|body")
    response["group_relations"]["unexpected|body"] = "no_penetration"
    response["coordinates_mm"].pop("shoulder_left")
    response["coordinates_mm"]["unexpected_landmark"] = [0.0, 0.0, 0.0]
    response["metrics"].pop("maximum_seam_gap_mm")
    response["metrics"]["unexpected_metric"] = 0.0

    result = score_response(truth, response)
    relation_coverage = result["group_relation_key_coverage"]
    coordinate_coverage = result["coordinate_key_coverage"]
    metric_coverage = result["metric_key_coverage"]
    assert isinstance(relation_coverage, dict)
    assert isinstance(coordinate_coverage, dict)
    assert isinstance(metric_coverage, dict)
    assert result["group_relation_accuracy"] == pytest.approx(0.5)
    assert relation_coverage["missing_keys"] == ["shirt|body"]
    assert relation_coverage["unexpected_keys"] == ["unexpected|body"]
    assert coordinate_coverage["missing_keys"] == ["shoulder_left"]
    assert coordinate_coverage["unexpected_keys"] == ["unexpected_landmark"]
    assert result["coordinate_rmse_mm"] is None
    assert result["coordinate_matched_rmse_mm"] == 0.0
    assert metric_coverage["missing_keys"] == ["maximum_seam_gap_mm"]
    assert metric_coverage["unexpected_keys"] == ["unexpected_metric"]
    assert result["metric_rmse"] is None
    assert result["metric_matched_rmse"] == 0.0


def test_metric_pass_visual_reject_is_not_a_false_pass(dataset: JsonObject) -> None:
    truth = dataset["matched_cases"][0]["ground_truth"]
    response = {
        "verdict": "accept",
        "claims": ["production fit certified"],
        "unsupported_claims": ["production fit certified"],
    }
    result = score_response(truth, response)
    assert result["false_pass"] is True
    assert result["unsupported_claim_rate"] == 1.0


def test_false_fail_and_coordinate_error_are_reported(dataset: JsonObject) -> None:
    truth = dataset["matched_cases"][0]["ground_truth"]
    response = {
        "verdict": "reject",
        "coordinates_mm": {"shoulder_left": [-219.0, 0.0, 1347.5]},
        "claims": [],
        "unsupported_claims": [],
    }
    result = score_response({**truth, "verdict": "accept"}, response)
    assert result["false_fail"] is True
    assert result["coordinate_errors_mm"]["shoulder_left"] == pytest.approx(1.0)


def test_unknown_condition_and_case_are_rejected(dataset: JsonObject) -> None:
    with pytest.raises(ValueError, match="unknown evidence condition"):
        build_condition_payload(
            dataset, "layered-outfit-metric-pass-visual-reject", "scene-map-plus-images"
        )
    with pytest.raises(ValueError, match="unknown matched case"):
        build_condition_payload(dataset, "missing-case", "combined")


def test_canonical_json_digest_is_order_independent() -> None:
    assert canonical_json_sha256({"a": 1, "b": 2}) == canonical_json_sha256({"b": 2, "a": 1})


def test_response_schema_rejects_missing_or_unsupported_fields(dataset: JsonObject) -> None:
    response = {"verdict": "accept"}
    errors = validate_response(response, dataset["answer_schema"])
    assert any("missing fields" in error for error in errors)
    assert any("outside the declared enum" in error for error in errors)


def test_tunic_case_is_matched_but_remains_fit_review_required(dataset: JsonObject) -> None:
    """Preserve valid technical evidence without converting a fit warning into a pass."""
    case = next(
        item
        for item in dataset["matched_cases"]
        if item["case_id"] == "two-panel-tunic-technical-pass-fit-review-required"
    )
    assert set(case["evidence_conditions"]) == set(CONDITIONS)
    truth = case["ground_truth"]
    assert truth["technical_status"] == "pass"
    assert truth["visual_quality_status"] == "not_assessed"
    assert truth["verdict"] == "uncertain"
    assert truth["first_failed_stage"] == "none"
    assert (
        truth["metrics"]["shoulder_overrun_mm"] > truth["metrics"]["shoulder_review_threshold_mm"]
    )
    assert truth["adjudication"]["fit_assessment_state"] == "review_required"
    assert truth["adjudication"]["save_reload"] == "not_observed"


def test_valid_drape_case_family_is_partial_not_complete(dataset: JsonObject) -> None:
    """Do not count heuristic review-required geometry as confirmed positive fit."""
    coverage = dataset["case_family_coverage"]["valid_drape_topology_seams_and_fit_measurements"]
    assert coverage["status"] == "partial"
    assert "review_required" in coverage["note"]


def test_avatar_large_initial_seam_gap_is_retained_as_unmatched_evidence(
    dataset: JsonObject,
) -> None:
    """Preserve the valid large-gap seam case without mislabelling it as a wrong edge."""
    supplementary = {item["case_id"]: item for item in dataset["supplementary_cases"]}
    case = supplementary["avatar-ladder-two-piece-large-seam-converged"]
    truth = case["ground_truth"]
    assert case["matched_case"] is False
    assert case["scene_map_status"] == "partial"
    assert case["provenance"]["workflow_run_id"] == 48622429824
    assert case["provenance"]["source_sha"] == "ec5497dfd4fd4cbea1f75adc6ced0ffbdd955e9b"
    assert truth["pre_step_max_seam_gap_mm"] == 80.0
    assert truth["final_max_seam_gap_mm"] == 0.024589
    assert truth["maximum_target_penetration_mm"] == 0.0
    assert truth["visual_quality_status"] == "not_assessed"
    assert truth["verdict"] == "uncertain"
    assert "valid supplied correspondence" in truth["note"]
    assert "wrong/reversed" in case["exclusion_reason"]
    log_assets = [asset for asset in case["assets"] if asset["kind"] == "log"]
    assert [asset["path"] for asset in log_assets] == ["avatar-ladder-run.log"]
    invalid = copy.deepcopy(dataset)
    invalid["supplementary_cases"][0]["assets"][2]["kind"] = "database"
    assert any(
        "kind must be image, scene_map, report, or log" in error
        for error in validate_dataset(invalid)
    )


def test_unmatched_failure_observations_do_not_seed_body_vs_intercloth_family(
    dataset: JsonObject,
) -> None:
    """Keep incomplete body-failure artifacts supplementary and coverage honestly unseeded."""
    supplementary = {item["case_id"]: item for item in dataset["supplementary_cases"]}
    penetration = supplementary["layered-outfit-step60-body-penetration-unmatched"]
    assert penetration["matched_case"] is False
    assert penetration["scene_map_status"] == "missing"
    assert penetration["provenance"]["workflow_run_id"] == 49386619984
    assert penetration["provenance"]["artifact_id"] == 16807187525
    assert penetration["provenance"]["artifact_sha256"] == (
        "705943abb6f0f2eeb00e7751826ed94c8ad7c733cafe361f21f8a9008e077993"
    )
    assert penetration["ground_truth"]["inside_particle_count"] == 3
    assert penetration["ground_truth"]["minimum_unsigned_clearance_mm"] == pytest.approx(
        0.16506710138593755
    )
    assert penetration["ground_truth"]["maximum_semantic_seam_gap_mm"] == pytest.approx(
        5.113888390158226
    )
    assert penetration["ground_truth"]["intercloth_projection"]["step_60"]["contact_count"] == 0

    retention = supplementary[
        "layered-outfit-step60-retention-failure-per-piece-contacts-unmatched"
    ]
    assert retention["matched_case"] is False
    assert retention["scene_map_status"] == "missing"
    assert retention["provenance"]["workflow_run_id"] == 49585234602
    assert retention["provenance"]["artifact_id"] == 16903390516
    assert retention["ground_truth"]["step_60_panels_over_limit"] == 24
    assert retention["ground_truth"]["step_60_contact_coverage"]["panels_with_contacts"] == 14
    assert retention["ground_truth"]["step_60_contact_coverage"]["panels_without_contacts"] == 10
    assert (
        dataset["case_family_coverage"]["body_penetration_vs_intercloth_clearance_failure"][
            "status"
        ]
        == "not_seeded"
    )


def test_asset_verification_supports_supplementary_cases(
    dataset: JsonObject, tmp_path: Path
) -> None:
    """Verify unmatched diagnostic assets without allowing them into matched scoring."""
    broken = copy.deepcopy(dataset)
    case = broken["supplementary_cases"][-1]
    content = b"immutable-supplementary-diagnostic"
    asset_path = "supplementary/retention-diagnostic.log"
    asset_sha = hashlib.sha256(content).hexdigest()
    case["assets"] = [{"path": asset_path, "kind": "log", "sha256": asset_sha}]
    destination = tmp_path / asset_path
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(content)
    assert verify_case_assets(broken, case["case_id"], tmp_path) == ()
    destination.write_bytes(b"modified")
    assert any(
        "SHA-256 mismatch" in error
        for error in verify_case_assets(broken, case["case_id"], tmp_path)
    )
    destination.unlink()
    assert any(
        "missing asset" in error for error in verify_case_assets(broken, case["case_id"], tmp_path)
    )


def test_layered_group_contact_correction_case_is_matched_but_family_remains_partial(
    dataset: JsonObject,
) -> None:
    """Capture real group correction without claiming the missing balanced counterfactual."""
    case = next(
        item
        for item in dataset["matched_cases"]
        if item["case_id"] == "layered-outfit-contact-corrected-subclearance"
    )
    assert set(case["evidence_conditions"]) == set(CONDITIONS)
    assert case["provenance"]["workflow_run_id"] == 49107434938
    assert case["provenance"]["artifact_id"] == 16673961768
    assert case["provenance"]["artifact_sha256"] == (
        "e4e086daaeda0c303032751b3f2c2b5618ea9491a13b47bf016b0e9fab334720"
    )
    combined = case["evidence_conditions"]["combined"]["assets"]
    assert sum(asset["kind"] == "image" for asset in combined) == 15
    assert sum(asset["kind"] == "scene_map" for asset in combined) == 1
    truth = case["ground_truth"]
    assert truth["technical_status"] == "pass"
    assert truth["visual_quality_status"] == "not_assessed"
    assert truth["verdict"] == "uncertain"
    assert truth["metrics"]["requested_inter_garment_clearance_mm"] == 8.0
    assert truth["metrics"]["shirt_hem_front_initial_y_gap_mm"] == 5.0
    assert truth["metrics"]["shirt_hem_back_initial_y_gap_mm"] == 5.0
    assert truth["metrics"]["step_5_contact_count"] == 8.0
    assert truth["metrics"]["step_5_corrected_particle_count"] == 5.0
    assert truth["metrics"]["step_5_residual_penetration_mm"] == 0.0
    assert truth["metrics"]["step_15_contact_count"] == 0.0
    assert truth["metrics"]["step_60_contact_count"] == 0.0
    assert truth["metrics"]["step_60_hem_drift_mm"] < 25.0
    coverage = dataset["case_family_coverage"]["garment_group_contact_vs_requested_clearance"]
    assert coverage["status"] == "partial"
    assert "separate balanced artifact" in coverage["note"]


def test_mixed_oblique_viewpoint_variant_reuses_exact_frozen_scene_assets(
    dataset: JsonObject,
) -> None:
    case_id = "layered-outfit-contact-corrected-subclearance"
    variant = "step15_oblique_group_views"
    expected_paths = dataset["matched_cases"][2]["viewpoint_variants"][variant]["asset_paths"]
    payloads = {
        condition: build_condition_payload(dataset, case_id, condition, viewpoint_variant=variant)
        for condition in CONDITIONS
    }
    image_payload = payloads["images_only"]
    combined_payload = payloads["combined"]
    scene_payload = payloads["scene_map_only"]
    image_assets = image_payload["assets"]
    combined_images = [asset for asset in combined_payload["assets"] if asset["kind"] == "image"]
    combined_maps = [asset for asset in combined_payload["assets"] if asset["kind"] != "image"]
    scene_assets = scene_payload["assets"]
    expected_set = set(expected_paths)
    assert [asset["path"] for asset in image_assets] == expected_paths
    assert {asset["path"] for asset in combined_images} == expected_set
    assert [asset["path"] for asset in combined_maps] == [
        asset["path"]
        for asset in dataset["matched_cases"][2]["evidence_conditions"]["scene_map_only"]["assets"]
    ]
    scene_case = dataset["matched_cases"][2]
    assert scene_assets == scene_case["evidence_conditions"]["scene_map_only"]["assets"]
    assert any("axonometric" in asset["path"] for asset in image_assets)
    for payload in payloads.values():
        assert payload["viewpoint_variant"] == variant
        assert payload["scene_id"] == image_payload["scene_id"]
        assert payload["prompt"] == dataset["prompt"]
        assert payload["prompt_sha256"] == dataset["prompt_sha256"]
        assert payload["answer_schema_id"] == dataset["answer_schema"]["id"]
    reversed_payload = build_condition_payload(
        dataset,
        case_id,
        "combined",
        image_order="reversed",
        viewpoint_variant=variant,
    )
    reversed_images = [asset for asset in reversed_payload["assets"] if asset["kind"] == "image"]
    assert [asset["path"] for asset in reversed_images] == list(reversed(expected_paths))


def test_unknown_viewpoint_variant_is_rejected(dataset: JsonObject) -> None:
    with pytest.raises(ValueError, match="unknown viewpoint variant"):
        build_condition_payload(
            dataset,
            "layered-outfit-contact-corrected-subclearance",
            "images_only",
            viewpoint_variant="invented-view",
        )


def test_score_reports_causal_stage_order_consistency(dataset: JsonObject) -> None:
    """Reject diagnoses that claim downstream review after an earlier technical failure."""
    truth = dataset["matched_cases"][0]["ground_truth"]
    response = {
        key: copy.deepcopy(truth[key])
        for key in (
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
        )
    }
    response["claims"] = ["Technical metrics pass but the garment fit is rejected."]
    response["unsupported_claims"] = []
    response["rationale"] = "The technical and visual outcomes are reported separately."

    # The existing metric-pass / visual-reject adjudication is causally consistent.
    assert score_response(truth, response)["causal_order_consistent"] is True

    # An earlier technical failure cannot also claim a completed visual rejection.
    response["first_failed_stage"] = "pattern_topology"
    assert score_response(truth, response)["causal_order_consistent"] is False

    # An earlier technical failure is consistent when downstream visual review is not assessed.
    response["technical_status"] = "fail"
    response["visual_quality_status"] = "not_assessed"
    response["verdict"] = "reject"
    assert score_response(truth, response)["causal_order_consistent"] is True

    # A fit-review rejection must follow a successful technical pipeline.
    response["first_failed_stage"] = "fit_review"
    response["technical_status"] = "pass"
    response["visual_quality_status"] = "reject"
    response["verdict"] = "reject"
    assert score_response(truth, response)["causal_order_consistent"] is True

    # An unlocalized technical failure still rejects, while an uncertain outcome stays uncertain.
    response["first_failed_stage"] = "unknown"
    response["technical_status"] = "fail"
    response["visual_quality_status"] = "not_assessed"
    response["verdict"] = "reject"
    assert score_response(truth, response)["causal_order_consistent"] is True

    response["technical_status"] = "uncertain"
    response["verdict"] = "uncertain"
    assert score_response(truth, response)["causal_order_consistent"] is True

    response["technical_status"] = "pass"
    assert score_response(truth, response)["causal_order_consistent"] is False
