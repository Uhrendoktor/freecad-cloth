# Copyright (C) 2026 FreeCAD Cloth contributors
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_agent_context_contract_stays_compact_and_current_first() -> None:
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert len(text.splitlines()) <= 110
    assert "current-state-first" in text
    assert (
        "Closed issues/PRs, old branches, old commits, old workflow runs, and old artifacts" in text
    )
    assert "read the smallest set of files needed" in text


def test_issue_agent_metadata_is_not_project_state() -> None:
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "YAML front matter or agent-routing fields" in text
    assert "not repository state" in text


def test_repository_has_one_canonical_roadmap_and_no_duplicate_packaging_proposal() -> None:
    root_roadmap = (ROOT / "ROADMAP.md").read_text(encoding="utf-8")
    assert root_roadmap.count("docs/developers/ROADMAP.md") == 1
    assert "2026 Supervisor Replan" not in root_roadmap
    assert not (ROOT / "PACKAGING_PROPOSAL.md").exists()


def test_planning_template_is_durable_and_live_task_state_stays_in_github() -> None:
    docs_readme = (ROOT / "docs" / "README.md").read_text(encoding="utf-8")
    roadmap = (ROOT / "docs" / "developers" / "ROADMAP.md").read_text(encoding="utf-8")
    research = (ROOT / "docs" / "developers" / "RESEARCH.md").read_text(encoding="utf-8")
    plan = (ROOT / ".agent" / "PLANS.md").read_text(encoding="utf-8")
    assert "Use this page as the documentation map." in docs_readme
    assert "historical baseline" in roadmap
    assert "not a current implementation or release-status record" in research
    assert "# Bounded execution plan" in plan
    headings = (
        "Objective",
        "Current evidence",
        "Authoritative source",
        "Scope",
        "Non-goals / frozen behavior",
        "Acceptance",
        "Falsifier or stop condition",
    )
    for heading in headings:
        assert f"## {heading}" in plan


def test_agent_instructions_use_the_governing_github_task_record() -> None:
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "governing GitHub issue or pull request" in text
    assert "AGENT_STATUS.md" not in text
    assert "TOOL_STATE.md" not in text
    assert not re.search(r"#[0-9]+", text)


def test_architecture_distinguishes_persisted_authority_from_headless_value_types() -> None:
    """Architecture distinguishes persisted authority from headless value types."""
    architecture = (ROOT / "docs" / "developers" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    model = (ROOT / "freecad_cloth" / "pattern" / "PatternModel.py").read_text(encoding="utf-8")
    assert "persisted FreeCAD Seam object is the document-level source of truth" in architecture
    assert "canonical immutable in-memory/value representation" in architecture
    assert "persisted" in model.lower()
    assert "in-memory/headless" in model.lower()


def test_packaging_metadata_has_explicit_authority_split() -> None:
    architecture = (ROOT / "docs" / "developers" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    manifest = (ROOT / "package.xml").read_text(encoding="utf-8")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "package.xml" in architecture
    assert "pyproject.toml" in architecture
    assert "Do not assume their version values or content entries must match." in architecture
    assert "<classname>ClothPatternWorkbench</classname>" in manifest
    assert 'version = "0.1.0.dev0"' in pyproject


def test_historical_planning_docs_do_not_present_closed_issues_as_active_work() -> None:
    feature_matrix = (ROOT / "docs" / "developers" / "FEATURE_MATRIX.md").read_text(
        encoding="utf-8"
    )
    library = (ROOT / "docs" / "developers" / "LIBRARY_EVALUATION.md").read_text(encoding="utf-8")
    benchmark = (ROOT / "docs" / "developers" / "BENCHMARK_DRIVEN_IMPROVEMENTS.md").read_text(
        encoding="utf-8"
    )
    assert "not a live implementation-status record" in feature_matrix

    assert "# Feature capability matrix" in feature_matrix
    assert "[UI style guide](UI_STYLE_GUIDE.md)" in feature_matrix
    assert "[UI/UX review](UI_UX_REVIEW.md)" in feature_matrix
    assert "[Architecture](ARCHITECTURE.md)" in feature_matrix
    assert "[Roadmap](ROADMAP.md)" in feature_matrix
    assert "## UI/UX principles" not in feature_matrix
    assert "## Conceptual maturity sequencing" not in feature_matrix
    assert "### Prototype" not in feature_matrix
    assert "Those issues are closed" in library
    assert "not a live task list" in benchmark


def test_live_coordination_documents_do_not_hardcode_a_specific_issue() -> None:
    paths = (
        ROOT / "docs" / "developers" / "DEVELOPMENT.md",
        ROOT / ".github" / "ISSUE_TEMPLATE" / "simulation-review.md",
    )
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"#[0-9]+", text)
        assert "governing GitHub issue or pull request" in text


def test_agent_guidelines_point_to_the_canonical_prompt_schema() -> None:
    path = ROOT / "docs" / "agents" / "WORKFLOW_GUIDELINES.md"
    text = path.read_text(encoding="utf-8")
    assert "seven-field prompt contract in the root `AGENTS.md`" in text
    assert "1. Objective." not in text
    assert "2. Current evidence and exact commit/head." not in text
    assert "7. Falsifier or stop condition." not in text


def test_path_specific_agent_instructions_are_narrow_and_scoped() -> None:
    root = ROOT / ".github" / "instructions"
    simulation = (root / "simulation.instructions.md").read_text(encoding="utf-8")
    workflows = (root / "workflows.instructions.md").read_text(encoding="utf-8")
    scoped_instructions = (
        (simulation, "freecad_cloth/simulation"),
        (workflows, ".github/workflows"),
    )
    for text, marker in scoped_instructions:
        assert text.startswith("---\napplyTo:")
        assert marker in text
        assert len(text.splitlines()) <= 16
    assert "AGENTS.md" not in simulation
    assert "AGENTS.md" not in workflows
    assert "single reusable execution engine" in workflows
    assert "commit-validation.yml" in workflows
    assert "main-publication.yml" in workflows
    assert "merge_group" in workflows
    assert "merge-validation.yml" not in workflows
    assert "only event-driven workflow" not in workflows


def test_documentation_indexes_keep_one_ui_decision_source() -> None:
    style = (ROOT / "docs" / "developers" / "UI_STYLE_GUIDE.md").read_text(encoding="utf-8")
    developer_index = (ROOT / "docs" / "developers" / "README.md").read_text(encoding="utf-8")
    assert "[UI/UX review](UI_UX_REVIEW.md)" in style
    assert "Feature-by-feature UX audit" not in style
    assert "[UI/UX review](UI_UX_REVIEW.md)" in developer_index


def test_ci_documentation_distinguishes_shared_engine_from_entrypoints() -> None:
    development = (ROOT / "docs" / "developers" / "DEVELOPMENT.md").read_text(encoding="utf-8")
    validation = (ROOT / "docs" / "developers" / "VALIDATION.md").read_text(encoding="utf-8")
    for name in (
        "canonical-execution.yml",
        "commit-validation.yml",
        "main-publication.yml",
    ):
        assert name in development
    assert (
        "[Development guide's CI contract](DEVELOPMENT.md#non-negotiable-ci-contract)" in validation
    )
    assert "commit-validation.yml" not in validation
    assert "one reusable workflow engine" in development
    assert "Two thin entrypoints" in development
    assert "merge-queue candidate" in development
    assert "merge-validation.yml" not in development
    assert "Required merge validation" in development
    assert "temporary" in development
    assert "one event-driven workflow" not in development
    assert "## Composite action boundaries" in development
    assert "Canonical CI structure" not in development
    assert "[UI style guide](UI_STYLE_GUIDE.md)" in development


def test_agent_and_research_indexes_do_not_describe_deleted_status_files() -> None:
    agent_index = (ROOT / "docs" / "agents" / "README.md").read_text(encoding="utf-8")
    research = (ROOT / "docs" / "developers" / "RESEARCH.md").read_text(encoding="utf-8")
    assert "state-file hygiene" not in agent_index
    assert "current-state records" not in research
    assert "relevant GitHub issue or pull request" in research
    assert "UI/UX research consolidation" in research
    assert "[UI style guide](UI_STYLE_GUIDE.md)" in research
    assert "[UI/UX review](UI_UX_REVIEW.md)" in research
    assert "MakeHuman provider supplies a posed, landmark-aware rigged target" in research
    assert "clad-body" in research and "stomach_cm" in research
    assert "## Product maturity and sequencing" in research
    assert "## Release order" not in research
    assert "## UI/UX model" in research
    assert "UI style guide" in research
    assert "Feature matrix" in research and "Roadmap" in research
    assert "## Avatar-specific implementation decisions" in (
        ROOT / "docs" / "developers" / "UI_STYLE_GUIDE.md"
    ).read_text(encoding="utf-8")
    assert "Avatar editor interaction pattern" not in (
        ROOT / "docs" / "developers" / "UI_STYLE_GUIDE.md"
    ).read_text(encoding="utf-8")


def test_obsolete_repository_agent_state_and_activation_records_are_removed() -> None:
    assert not (ROOT / "AGENT_STATUS.md").exists()
    assert not (ROOT / "TOOL_STATE.md").exists()
    assert not (ROOT / ".rebase-branch-marker").exists()
    assert not (ROOT / ".agent" / "activations").exists()
    patch = ROOT / ".agent" / "rebase-patches" / "PR-2842-f62b45-sewing-network-gui.patch"
    assert patch.is_file()


def test_dead_screenshot_runner_and_stack_inspection_are_removed() -> None:
    pattern_commands = (ROOT / "freecad_cloth" / "pattern" / "PatternCommands.py").read_text(
        encoding="utf-8"
    )
    sitecustomize = (ROOT / "sitecustomize.py").read_text(encoding="utf-8")
    assert not (ROOT / "tests" / "freecad_screenshot.py").exists()
    assert "inspect.stack" not in pattern_commands
    assert "freecad_screenshot.py" not in pattern_commands
    assert "inspect.stack" not in sitecustomize
    assert "freecad_screenshot.py" not in sitecustomize


def test_research_keeps_distinct_seam_and_anthropometric_findings() -> None:
    research = (ROOT / "docs" / "developers" / "RESEARCH.md").read_text(encoding="utf-8")
    assert "non-persistent Coin3D subtree" in research
    assert "M:N/free relationships still require explicit Preview" in research
    assert "geometry-only: it accepts imported geometry as a surface" in research
    assert "does not import a source rig, skin weights, or animation" in research
    assert "stomach_cm" in research
    assert "Avatar Pose Mode UI research" not in research
    assert "Viewport gizmo visual system audit (2026-10-10)" not in research
    assert "HM08 base OBJ exposes its visible body vertices at indices `0..13379`" in research
    assert "drops faces that reference helper vertices" in research
    assert "height-normalized only" in research
    assert not (ROOT / "docs" / "developers" / "avatar_geometry.md").exists()


def test_package_map_and_dependency_direction_have_one_canonical_source() -> None:
    architecture = (ROOT / "docs" / "developers" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    project = (ROOT / "docs" / "developers" / "PROJECT_STRUCTURE.md").read_text(encoding="utf-8")
    data_model = (ROOT / "docs" / "developers" / "DATA_MODEL.md").read_text(encoding="utf-8")
    assert "## Package boundaries" in architecture
    assert "## Dependency direction" in architecture
    assert "freecad_cloth/" in architecture
    assert "[Architecture](ARCHITECTURE.md)" in project
    assert "## Canonical implementation modules" in project
    assert "## Loader layouts" in project
    assert "| Area | Main code |" not in data_model
    assert "## Package map" not in data_model
    assert "[Architecture](ARCHITECTURE.md)" in data_model


def test_library_evaluation_delegates_numeric_contracts_to_math_validation() -> None:
    library = (ROOT / "docs" / "developers" / "LIBRARY_EVALUATION.md").read_text(encoding="utf-8")
    math_validation = (ROOT / "docs" / "developers" / "MATH_VALIDATION.md").read_text(
        encoding="utf-8"
    )
    assert "[Math validation](MATH_VALIDATION.md)" in library
    assert "Numerical validation and complexity audit" not in library
    assert "Implemented geometry-library accelerations" not in library
    assert "tools/ci/check_pydantic_models.py" in math_validation
    assert "FREECAD_SERIALIZATION_EXCEPTIONS" in math_validation
    assert "do not introduce ordinary stdlib dataclasses" in math_validation
    assert "scipy.spatial.cKDTree" in math_validation
    assert "CrossHair" in math_validation


def test_validation_uses_the_canonical_release_gate_checklist() -> None:
    validation = (ROOT / "docs" / "developers" / "VALIDATION.md").read_text(encoding="utf-8")
    release_gates = (ROOT / "docs" / "developers" / "RELEASE_GATES.md").read_text(encoding="utf-8")
    assert "[Release gates](RELEASE_GATES.md)" in validation
    assert "A release should be considered visually auditable when:" not in validation
    assert "## Required gates" in release_gates
    assert "## Visual evidence rule" in release_gates
    assert "[Simulation review](SIMULATION_REVIEW.md)" in validation


def test_dependency_policy_has_one_version_source_per_tool_class() -> None:
    policy = (ROOT / "docs" / "developers" / "DEPENDENCY_MANAGEMENT.md").read_text(encoding="utf-8")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "Do not maintain a second version matrix here." in policy
    assert "`pyproject.toml`" in policy
    assert "`.pre-commit-config.yaml`" in policy
    assert "`.github/workflows/`" in policy
    assert "Current maintained toolchain pins" not in policy
    assert "0.0.112" not in policy and "0.0.91" not in policy
    assert "ruff==0.17.6" in pyproject
    assert "crosshair-tool==0.0.114" in pyproject
    assert "ty==0.0.109" in pyproject
