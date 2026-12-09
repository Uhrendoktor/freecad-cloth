# Copyright (C) 2026 FreeCAD Cloth contributors
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from freecad_cloth.pattern import PatternCommands as _PatMod
from freecad_cloth.pattern.PatternGeometry import (
    LineSegment,
    ParametricPattern,
    QuadraticBezier,
    rectangle,
)
from freecad_cloth.pattern.PatternModel import PatternPiece, Seam
from freecad_cloth.sewing import SewingCommands as _SewMod
from freecad_cloth.simulation import SimulationCommands as _SimMod


def test_pattern_piece_validation():
    piece = PatternPiece("front", [(0, 0), (10, 0), (10, 10)], 5, id="front")
    piece.validate()


def test_invalid_piece():
    try:
        PatternPiece("", [(0, 0), (1, 0), (0, 1)], id="x").validate()
    except ValueError:
        return
    msg = "empty name should fail"
    raise AssertionError(msg)


def test_seam_validation():
    Seam("front", 0, "back", 2, id="shoulder").validate()


def test_rectangle_is_closed_and_stable():
    first, second = rectangle(100, 60), rectangle(100, 60)
    assert [s.id for s in first.segments] == ["bottom", "right", "top", "left"]
    assert first.sampled_outline() == second.sampled_outline()
    assert first.lengths() == second.lengths()


def test_parametric_dimensions_change_geometry_not_topology():
    small, large = rectangle(100, 60), rectangle(120, 80)
    assert [s.id for s in small.segments] == [s.id for s in large.segments]
    assert large.lengths()["bottom"] == 120
    assert large.lengths()["right"] == 80


def test_quadratic_bezier_is_sampleable():
    curve = QuadraticBezier("armhole", (0, 0), (5, 10), (10, 0))
    assert curve.point(0) == (0, 0)
    assert curve.point(1) == (10, 0)
    assert len(curve.polyline(5)) == 5


def test_custom_closed_curve_pattern():
    pattern = ParametricPattern(
        [
            LineSegment("bottom", (0, 0), (10, 0)),
            LineSegment("right", (10, 0), (10, 5)),
            QuadraticBezier("top", (10, 5), (5, 9), (0, 5)),
            LineSegment("left", (0, 5), (0, 0)),
        ]
    )
    assert set(pattern.by_id()) == {"bottom", "right", "top", "left"}
    assert pattern.lengths()["top"] > 10


def test_invalid_geometry_is_rejected():
    try:
        ParametricPattern(
            [
                LineSegment("a", (0, 0), (1, 0)),
                LineSegment("b", (2, 0), (2, 1)),
                LineSegment("c", (2, 1), (0, 0)),
            ]
        )
    except ValueError:
        return
    msg = "open boundary should fail"
    raise AssertionError(msg)


def test_workbench_command_scopes():
    assert {
        "ClothPattern_CreatePiece",
        "ClothPattern_CreateCustomPiece",
        "ClothPattern_CreateMesh",
        "ClothPattern_AddSeam",
        "ClothPattern_CreatePieceTask",
        "ClothPattern_EditPiece",
        "ClothPattern_Show2D",
    }.issubset(set(_PatMod.COMMANDS))
    assert {
        "ClothSewing_CreateSeam",
        "ClothSewing_CreateMNSewing",
        "ClothSewing_CreateOperation",
        "ClothSewing_Validate",
    }.issubset(set(_SewMod.COMMANDS))
    assert {
        "ClothSimulation_Create",
        "ClothSimulation_CreateDrape",
        "ClothSimulation_Step",
        "ClothSimulation_Edit",
    }.issubset(set(_SimMod.COMMANDS))
    assert not set(_PatMod.COMMANDS) & set(_SewMod.COMMANDS)
    assert not set(_SewMod.COMMANDS) & set(_SimMod.COMMANDS)


def run():
    for name, fn in globals().copy().items():
        if name.startswith("test_"):
            fn()
    print("core tests passed")


if __name__ == "__main__":
    run()



def test_temporary_full_tree_object_annotation_inventory_report() -> None:
    """Emit the frozen-main AST inventory without changing product source files."""
    import ast
    import json
    import re
    import subprocess

    from tools.check_documentation_contract import object_annotation_violations

    root = Path(__file__).resolve().parents[1]
    source_sha = "6927205dd1119c6a80ee39227e9e439a7d83355a"
    tracked = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    ).stdout
    paths = sorted(
        value.decode("utf-8")
        for value in tracked.split(b"\0")
        if value.endswith((b".py", b".pyi"))
    )
    findings = []
    parse_errors = []
    runtime_examples = []
    for relative in paths:
        path = root / relative
        source = path.read_text(encoding="utf-8")
        lines = source.splitlines()
        try:
            tree = ast.parse(source, filename=relative, type_comments=True)
        except SyntaxError as exc:
            parse_errors.append(
                {"path": relative, "line": exc.lineno or 1, "message": str(exc)}
            )
            continue
        symbols = [
            node
            for node in ast.walk(tree)
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        for diagnostic in object_annotation_violations(source, relative):
            match = re.match(
                r"^(.+?):(\d+): (.+?): generic object type annotations are prohibited;",
                diagnostic,
            )
            if match is None:
                findings.append(
                    {"path": relative, "line": None, "subject": None, "diagnostic": diagnostic}
                )
                continue
            line_number = int(match.group(2))
            subject = match.group(3)
            owners = [
                node
                for node in symbols
                if node.lineno <= line_number <= getattr(node, "end_lineno", node.lineno)
            ]
            owner = min(
                owners,
                key=lambda node: getattr(node, "end_lineno", node.lineno) - node.lineno,
                default=None,
            )
            if owner is None:
                owner_name = "<module>"
            else:
                owner_name = f"{type(owner).__name__} {owner.name}"
            syntax_contexts = []
            for candidate in ast.walk(tree):
                if isinstance(candidate, ast.arg) and candidate.annotation is not None:
                    if candidate.annotation.lineno == line_number and candidate.arg == subject:
                        syntax_contexts.append("parameter annotation")
                elif isinstance(candidate, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if (
                        candidate.returns is not None
                        and candidate.returns.lineno == line_number
                        and subject == f"{candidate.name} return value"
                    ):
                        syntax_contexts.append("function return annotation")
                elif isinstance(candidate, ast.AnnAssign):
                    target = ast.unparse(candidate.target)
                    if candidate.annotation.lineno == line_number and target == subject:
                        syntax_contexts.append("annotated assignment or field")
                    elif (
                        candidate.value is not None
                        and candidate.value.lineno == line_number
                        and subject == f"{target} type alias"
                    ):
                        syntax_contexts.append("type alias value")
                elif isinstance(candidate, ast.TypeAlias):
                    if (
                        candidate.value.lineno == line_number
                        and ast.unparse(candidate.name) == subject
                    ):
                        syntax_contexts.append("PEP 695 type alias value")
            if not syntax_contexts:
                syntax_contexts.append("typing constructor or type-comment annotation")
            context = [
                {"line": index + 1, "text": lines[index]}
                for index in range(max(0, line_number - 3), min(len(lines), line_number + 2))
            ]
            findings.append(
                {
                    "path": relative,
                    "line": line_number,
                    "syntactic_subject": subject,
                    "syntactic_context": sorted(set(syntax_contexts)),
                    "owning_symbol": owner_name,
                    "source_context": context,
                    "diagnostic": diagnostic,
                }
            )
        for node in ast.walk(tree):
            kind = None
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "object"
            ):
                kind = "runtime object() constructor"
            elif (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "object"
                and node.attr == "__setattr__"
            ):
                kind = "runtime object.__setattr__ call/reference"
            elif isinstance(node, ast.ClassDef) and any(
                isinstance(base_node, ast.Name) and base_node.id == "object"
                for base_node in node.bases
            ):
                kind = "runtime fallback base class"
            if kind is not None:
                line_number = node.lineno
                owners = [
                    symbol
                    for symbol in symbols
                    if symbol.lineno <= line_number <= getattr(symbol, "end_lineno", symbol.lineno)
                ]
                owner = min(
                    owners,
                    key=lambda symbol: getattr(symbol, "end_lineno", symbol.lineno) - symbol.lineno,
                    default=None,
                )
                runtime_examples.append(
                    {
                        "path": relative,
                        "line": line_number,
                        "kind": kind,
                        "owning_symbol": (
                            (
                                f"{type(owner).__name__} {owner.name}"
                                if owner is not None
                                else "<module>"
                            )
                        ),
                        "source_line": lines[line_number - 1],
                    }
                )
    report = {
        "schema": "freecad-cloth.object-annotation-inventory",
        "schema_version": 1,
        "target_source_sha": source_sha,
        "reporting_head_sha": subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
        ).stdout.strip(),
        "tracked_python_source_and_stub_file_count": len(paths),
        "annotation_finding_count": len(findings),
        "parse_error_count": len(parse_errors),
        "findings": findings,
        "parse_errors": parse_errors,
        "runtime_object_examples_excluded_from_annotation_findings": runtime_examples,
    }
    output = root / "artifacts" / "object-annotation-inventory.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("FULL_TREE_OBJECT_ANNOTATION_INVENTORY_BEGIN")
    print(json.dumps(report, indent=2, sort_keys=True))
    print("FULL_TREE_OBJECT_ANNOTATION_INVENTORY_END")
    assert len(paths) == 348, f"expected frozen inventory of 348 files, found {len(paths)}"
    assert not parse_errors, f"AST parse errors: {parse_errors!r}"
