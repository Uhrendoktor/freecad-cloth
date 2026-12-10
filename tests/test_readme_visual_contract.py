# Copyright (C) 2026 FreeCAD Cloth contributors
"""Contracts for the published README/wiki visual validation path."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_readme_turntable_uses_pbd_backend():
    source = (ROOT / "tests" / "freecad_simulation_turntable.py").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )

    assert "backend=pbd" in source
    assert "CLOTH_SIMULATION_BACKEND: position-based-dynamics" in workflow


def test_blanket_visual_fixture_has_no_runtime_backend_selector():
    source = (ROOT / "tests" / "freecad_visual_examples.py").read_text(encoding="utf-8")

    assert "CLOTH_SIMULATION_BACKEND" not in source


def test_interactive_arrange_gifs_use_a_bounded_palette_for_pr_evidence() -> None:
    source = (ROOT / "tests" / "freecad_interactive_arrange_acceptance.py").read_text(
        encoding="utf-8"
    )
    recorder = (ROOT / "tests" / "support" / "freecad_input.py").read_text(encoding="utf-8")

    assert source.count("stop(max_colors=40)") == 2
    assert source.count("scale=0.5") == 2
    assert "max_colors: int = 64" in recorder
    assert "write_gif(self.frames, self.path, fps=self.fps, max_colors=max_colors)" in recorder
    pose = (ROOT / "tests" / "freecad_avatar_pose_ui_acceptance.py").read_text(encoding="utf-8")
    assert "recorder.stop(max_colors=40)" in pose

    shape_editor = (ROOT / "tests" / "freecad_avatar_shape_editor_acceptance.py").read_text(
        encoding="utf-8"
    )
    assert shape_editor.count("stop(max_colors=40)") == 2


def test_turntable_still_uses_persistent_drape_target():
    source = (ROOT / "tests" / "freecad_simulation_turntable.py").read_text(encoding="utf-8")
    target = (ROOT / "freecad_cloth" / "simulation" / "DrapeTarget.py").read_text(encoding="utf-8")

    assert "set_drape_target_source" in source
    assert "def create_drape_target(" in target
    assert "def assign_drape_target(" in target


def test_readme_turntable_builds_real_motion():
    source = (ROOT / "tests" / "freecad_simulation_turntable.py").read_text(encoding="utf-8")

    assert "BLANKET_PARTICLE_DISTANCE" in source
    assert "simulation-pass" in source
    assert "draped-render-pass" in source


def test_simulation_visual_presentation_is_shaded_and_axonometric():
    runtime = (ROOT / "freecad_cloth" / "simulation" / "SimulationQualityRuntime.py").read_text(
        encoding="utf-8"
    )
    turntable = (ROOT / "tests" / "freecad_simulation_turntable.py").read_text(encoding="utf-8")
    visual = (ROOT / "tests" / "freecad_visual_examples.py").read_text(encoding="utf-8")

    assert 'view.DisplayMode = "Shaded"' in runtime
    assert "view.viewAxonometric()" in turntable
    assert 'panel.ViewObject.DisplayMode = "Shaded"' in visual
    assert "mode=Shaded" in visual


def test_human_visual_validation_gallery_covers_the_full_flow():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    screenshot_source = (ROOT / "tests" / "freecad_screenshot_source.py").read_text(
        encoding="utf-8"
    )
    avatar_screenshot = (ROOT / "tests" / "freecad_avatar_screenshot.py").read_text(
        encoding="utf-8"
    )
    publisher = (ROOT / "tools" / "ci" / "publish_visual_evidence.py").read_text(encoding="utf-8")

    for asset in (
        "cloth-pattern-design.png",
        "cloth-sewing.png",
        "interactive-arrange.png",
        "avatar-pose-mode.png",
        "cloth-simulation-arranged.png",
        "cloth-simulation-draped.png",
    ):
        assert asset in readme
    assert "cloth-tunic-mannequin-motion-frames" in screenshot_source
    assert "simulation-ladder:" in workflow
    assert "artifact: avatar-pose-ui" in workflow
    assert "artifact: interactive-arrange" in workflow
    assert "frame_count=TURNTABLE_FRAMES" in avatar_screenshot
    assert (
        'TURNTABLE_FRAMES = max(12, min(72, int(os.environ.get("CLOTH_TURNTABLE_FRAMES", "72"))))'
        in avatar_screenshot
    )
    assert "expected = documented_assets(source_root)" in publisher
    assert "for asset in sorted(expected):" in publisher
    assert "find_asset(asset)" in publisher


def test_turntable_job_has_no_orphaned_or_legacy_tunic_screenshot_step():
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    block = workflow.split("  gui-turntables:", 1)[1].split("  gui-visual-examples:", 1)[0]
    action = "      - uses: Uhrendoktor/freecad-cloth/.github/actions/freecad-test@9ebd3adbca798a46363904d1ba94c9b267cf52d9"
    assert "tests/freecad_screenshot_source.py" not in block
    assert action + "\n" + action not in block


def test_readme_pattern_and_3d_views_share_the_same_sketch_profiles():
    import json

    screenshot_source = (ROOT / "tests" / "freecad_screenshot_source.py").read_text(
        encoding="utf-8"
    )
    publisher = (ROOT / "tools" / "ci" / "publish_visual_evidence.py").read_text(encoding="utf-8")
    manifest = json.loads(
        (ROOT / "tools" / "ci" / "visual_asset_sources.json").read_text(encoding="utf-8")
    )["assets"]

    assert "capture_tunic_pattern_view(doc, front, back, hem_width)" in screenshot_source
    assert "same native Sketcher profiles used by the canonical 3D tunic audit" in screenshot_source
    capture = screenshot_source.split("def capture_tunic_pattern_view(", 1)[1].split(
        "\ndef simulation():", 1
    )[0]
    assert capture.index("close_task()") < capture.index('"cloth-pattern-design.png"')
    assert screenshot_source.rindex(
        "capture_tunic_pattern_view(doc, front, back, hem_width)"
    ) > screenshot_source.index("front, front_outline = make_piece")
    assert (
        "capture_tunic_sewing_view(doc, front, back, hem_width, seam_records)" in screenshot_source
    )
    assert (
        "flat display copies of canonical Sketcher profiles with persistent source sketches "
        "and seam references unchanged"
    ) in screenshot_source
    sewing_capture = screenshot_source.split("def capture_tunic_sewing_view(", 1)[1].split(
        "\ndef simulation()", 1
    )[0]
    assert "VisualTunicFrontSewingPreviewSketch" in sewing_capture
    assert "VisualTunicBackSewingPreviewSketch" in sewing_capture
    assert "front.Sketch.Placement = front_placement" not in sewing_capture
    assert "back.Sketch.Placement = back_placement" not in sewing_capture
    assert "def pattern_and_sewing(" not in screenshot_source
    for name in (
        "cloth-pattern-design.png",
        "cloth-sewing.png",
        "cloth-simulation-arranged.png",
    ):
        assert manifest[name]["artifact"] == "tunic-visual-audit"
        assert manifest[name]["producers"] == ["tests/freecad_tunic_audit_production.py"]
    assert publisher.index('Path("tunic")') < publisher.index('Path("turntables")')


def test_visual_asset_contract_follows_nested_local_producer_actions() -> None:
    """Visual producer discovery must follow reusable local composite actions transitively."""
    from tools.ci.check_visual_asset_contract import _local_action_sources

    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    action_sources = _local_action_sources(workflow)

    expected_artifact_name = (
        "artifact-name: ${{ inputs.collect-evidence == 'true' && 'tunic-visual-audit' || '' }}"
    )
    assert any(
        "test-script: tests/freecad_tunic_audit_production.py" in source
        and expected_artifact_name in source
        for source in action_sources
    )
    assert any("name: FreeCAD container" in source for source in action_sources)


def test_hosted_fallback_visual_publication_is_a_release_gate():
    contract = (ROOT / "tools" / "ci" / "check_visual_asset_contract.py").read_text(
        encoding="utf-8"
    )
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )

    assert "VISUAL_PUBLISH_REQUIRED" in workflow
    assert 'os.environ.get("VISUAL_PUBLISH_REQUIRED"' in contract


def test_pose_visual_audit_exposes_all_avatar_renders():
    pose = (ROOT / "docs" / "users" / "wiki" / "04-pose.md").read_text(encoding="utf-8")
    publisher = (ROOT / "tools" / "ci" / "publish_visual_evidence.py").read_text(encoding="utf-8")

    for asset in (
        "cloth-avatar-front.png",
        "cloth-avatar-rear.png",
        "cloth-avatar-left.png",
        "cloth-avatar-right.png",
        "cloth-avatar-top.png",
        "cloth-avatar-bottom.png",
        "cloth-avatar-turntable.gif",
    ):
        assert asset in pose
    assert "find_asset(asset)" in publisher


def test_visual_publisher_removes_stale_public_images_before_publish():
    publisher = (ROOT / "tools" / "ci" / "publish_visual_evidence.py").read_text(encoding="utf-8")

    assert "path.suffix.lower() in IMAGE_SUFFIXES" in publisher
    assert "path.unlink()" in publisher
    assert "for asset in sorted(expected):" in publisher
    assert "write_provenance(" in publisher
    assert "errors = verify(source_root, published, provenance, metadata.source_sha)" in publisher


def test_visual_publisher_preserves_script_local_import_invocation():
    publisher = (ROOT / "tools" / "ci" / "publish_visual_evidence.py").read_text(encoding="utf-8")
    action = (ROOT / ".github" / "actions" / "publish-visual-evidence" / "action.yml").read_text(
        encoding="utf-8"
    )

    assert "from visual_evidence import documented_assets, verify, write_provenance" in publisher
    assert "python3 tools/ci/publish_visual_evidence.py" in action


print("GUI visual contract checks passed")


def test_pull_request_turntable_validation_skips_wiki_only_avatar_renders() -> None:
    avatar_screenshot = (ROOT / "tests" / "freecad_avatar_screenshot.py").read_text(
        encoding="utf-8"
    )
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )

    assert (
        'if mode in ("all", "turntable", "turntable-validation", "documentation-turntable"):'
        in avatar_screenshot
    )
    validation_capture = avatar_screenshot.split(
        'if mode in ("all", "turntable", "turntable-validation", "documentation-turntable"):', 1
    )[1].split('if mode in ("all", "gallery", "documentation"):', 1)[0]
    assert '"cloth-avatar-turntable-frames"' in validation_capture
    assert "render_turntable(" in validation_capture

    validation_job = workflow.split("  gui-turntables:", 1)[1].split("  gui-visual-examples:", 1)[0]
    assert "CLOTH_AVATAR_SCREENSHOT_MODE=turntable-validation" in validation_job
    assert "Generate wiki-only avatar body-shape gallery" not in validation_job
    assert "build_visual_gifs.py" not in validation_job
    assert "cloth-avatar-turntable-frames/**" not in validation_job

    documentation_job = workflow.split("  gui-documentation-assets:", 1)[1].split(
        "  publish-readme-turntables:", 1
    )[0]
    assert "CLOTH_AVATAR_SCREENSHOT_MODE=documentation" in documentation_job
    assert "CLOTH_AVATAR_SCREENSHOT_MODE=documentation-turntable" in documentation_job
    assert "CLOTH_DOCUMENTATION_CAPTURE_ONLY=true" in documentation_job
    assert "CLOTH_TURNTABLE_FRAMES=${{ env.CLOTH_TURNTABLE_FRAMES }}" in documentation_job


def test_wiki_visual_generation_is_publication_only() -> None:
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )

    assert "CLOTH_WIKI_VISUALS_REQUIRED" not in workflow
    for setting in (
        "CLOTH_TURNTABLE_FRAMES:",
        "CLOTH_BLANKET_STEPS:",
        "CLOTH_TURNTABLE_PBD_SUBSTEPS:",
        "CLOTH_DOC_AVATAR_FIT_STEPS:",
    ):
        assert setting in workflow
    validation_jobs = workflow.split("  gui-turntables:", 1)[1].split(
        "  publish-pr-simulation-evidence:", 1
    )[0]
    assert "ImageMagick for main GIF publication" not in validation_jobs
    assert "build_visual_gifs.py" not in validation_jobs
    documentation_job = workflow.split("  gui-documentation-assets:", 1)[1].split(
        "  publish-readme-turntables:", 1
    )[0]
    assert 'if: "${{' in documentation_job
    assert "inputs.execution_mode == 'publication'" in documentation_job


def test_documentation_turntable_capture_does_not_run_simulation_release_gates() -> None:
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    simulation = (ROOT / "tests" / "freecad_simulation_turntable.py").read_text(encoding="utf-8")
    assert "CLOTH_DOCUMENTATION_CAPTURE_ONLY=true" in workflow
    assert "if documentation_capture_only:" in simulation
    assert "stage=documentation-capture-only" in simulation


def test_ci_workflow_entry_points_keep_triggers_and_configuration_centralized() -> None:
    workflows = ROOT / ".github" / "workflows"
    shared = (workflows / "canonical-execution.yml").read_text(encoding="utf-8")
    commits = (workflows / "commit-validation.yml").read_text(encoding="utf-8")
    merge = (workflows / "merge-validation.yml").read_text(encoding="utf-8")
    publication = (workflows / "main-publication.yml").read_text(encoding="utf-8")
    trigger_header = shared.split("\nenv:", 1)[0]

    assert "workflow_call:" in trigger_header
    assert "\nconcurrency:\n" not in shared.split("\njobs:\n", 1)[0]
    assert "  push:" not in trigger_header
    assert "  pull_request:" not in trigger_header
    assert "  merge_group:" not in trigger_header
    assert "pull_request:" in commits
    assert "merge_group:" not in commits
    assert "execution_mode: fast" in commits
    assert "[full-validation]" in commits
    assert "explicit-full-validation:" in commits
    assert "name: Required pre-merge validation" not in commits
    assert "merge_group:" in merge
    assert "pull_request:" not in merge
    assert "execution_mode: full" in merge
    assert "if: ${{ always() }}" in merge
    assert "needs: [full-validation]" in merge
    assert "name: Required pre-merge validation" in merge
    assert "  push:" not in commits
    assert "  pull_request:" not in publication
    assert "  merge_group:" not in publication
    assert "workflow_dispatch:" not in shared
    assert "push:" in publication
    assert "branches: [main]" in publication
    assert "execution_mode: publication" in publication
    assert "workflow_run:" not in commits
    assert "workflow_run:" not in merge
    assert "workflow_run:" not in publication
    assert "\nenv:\n" not in commits
    assert "\nenv:\n" not in merge
    assert "\nenv:\n" not in publication
    assert "CLOTH_SIMULATION_BACKEND: position-based-dynamics" in shared
    assert "Required validation gate" in shared
    assert "runs-on: ${{ fromJSON(inputs.runner_target) }}" in shared
    assert "default: '\"ubuntu-latest\"'" in shared
    assert "runs-on: ubuntu-latest" in shared
    assert "self-hosted" not in shared
    assert "runner_watchdog" not in shared
    assert "needs: [local_runner_readiness]" in shared


def test_main_publication_requires_artifacts_from_a_matching_full_validation_tree() -> None:
    """Require exact-tree full validation before publishing main documentation assets."""
    workflow = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(
        encoding="utf-8"
    )
    lookup = (ROOT / "tools" / "ci" / "find_validated_visual_run.py").read_text(encoding="utf-8")
    publisher = (ROOT / "tools" / "ci" / "publish_visual_evidence.py").read_text(encoding="utf-8")
    assert "python3 tools/ci/find_validated_visual_run.py" in workflow
    lookup_job = workflow.split("  find-validation-artifacts:", 1)[1].split(
        "  gui-documentation-assets:", 1
    )[0]
    checkout_step = "uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
    assert checkout_step in lookup_job
    assert "ref: ${{ github.sha }}" in lookup_job
    assert "persist-credentials: false" in lookup_job
    assert lookup_job.index(checkout_step) < lookup_job.index(
        "run: python3 tools/ci/find_validated_visual_run.py"
    )
    assert "source_tree" in lookup
    assert "candidate_tree == source_tree" in lookup
    assert "No successful full-validation run matched source tree" in lookup
    assert "merge_group" in lookup
    assert "workflow_dispatch" in lookup
    assert "pull_request" in lookup
    assert "event={event}" in lookup
    assert "status=success" in lookup
    assert "HTTP\\s+50[234]" in lookup
    assert "_MAX_RUN_PAGES" in lookup
    assert "Full validation / Required validation gate" in lookup
    assert "Full validation (explicit request) / Required validation gate" in lookup
    assert "Explicit full validation / Required validation gate" not in lookup
    merge_workflow = (ROOT / ".github" / "workflows" / "merge-validation.yml").read_text(
        encoding="utf-8"
    )
    assert "Required pre-merge validation" in merge_workflow
    doc_assets = workflow.split("  gui-documentation-assets:", 1)[1].split(
        "  publish-readme-turntables:", 1
    )[0]
    assert (
        "needs: [find-validation-artifacts, local_runner_readiness, pbd_validation_image]"
        in doc_assets
    )
    pbd_image = workflow.split("  pbd_validation_image:", 1)[1].split(
        "  diagnostic-pbd-contact:", 1
    )[0]
    assert 'if: "${{' in pbd_image
    assert "inputs.execution_mode != 'publication'" in pbd_image
    assert "github.event_name == 'push'" in pbd_image
    assert "github.ref == 'refs/heads/main'" in pbd_image
    assert "startsWith(github.event.head_commit.message, 'RUN MAINTENANCE CLEANUP')" in pbd_image
    assert 'build_visual_gif_set("turntables", Path("turntable-doc-assets"))' in publisher
    assert 'build_visual_gif_set("blanket", Path("blanket"))' in publisher


def test_blanket_publication_restores_flattened_artifact_directory(tmp_path: Path) -> None:
    """The publisher restores the directory prefix stripped by artifact upload."""
    from tools.ci import publish_visual_evidence

    artifact_root = tmp_path / "blanket"
    artifact_root.mkdir()
    for index in range(16):
        (artifact_root / f"motion-{index:03d}.png").write_bytes(b"motion frame")
    for index in range(5):
        (artifact_root / f"checkpoint-{index:03d}.png").write_bytes(b"checkpoint")
    (artifact_root / "blanket-visual.log").write_text("validated\n", encoding="utf-8")

    normalized = publish_visual_evidence.normalize_visual_artifact("blanket", artifact_root)

    assert normalized == artifact_root / "docs" / "images" / "generated" / "blanket-example"
    assert len(list(normalized.glob("motion-*.png"))) == 16
    assert len(list(normalized.glob("checkpoint-*.png"))) == 5
    assert (normalized / "blanket-visual.log").is_file()
    assert not list(artifact_root.glob("motion-*.png"))
