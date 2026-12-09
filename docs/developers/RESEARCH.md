# CLO-style research and feature model

This document is a durable design-research summary, not a current implementation or release-status record. Verify implementation claims against the current branch, the relevant GitHub issue or pull request, and exact-head checks.

## Product boundary

The target is a FreeCAD-native garment workflow with CLO-like interactions, not a clone of proprietary internals.

`Pattern → Sewing → Arrange/Fit → Simulate → Diagnose → Output`

FreeCAD owns editable geometry and document persistence. Cloth owns garment semantics. The solver owns physics. Derived mesh, collision and numerical state are rebuildable.

## Common sewing workflow

Commercial garment tools treat sewing as an explicit, transactional operation rather than an incidental geometry constraint. The useful baseline is:

- Segment Sewing and Free Sewing;
- 1:N, M:1 and M:N relationships;
- selectable ranges on edges/curves;
- explicit orientation/reversal;
- length-aware correspondence diagnostics;
- staged selection with commit/cancel and recovery;
- notches/direction indicators that communicate correspondence;
- persistent seam objects independent of generated mesh topology.

For FreeCAD, these belong in Cloth Sewing. Sketcher constraints remain geometric constraints, not physical seams.

## Pattern-production workflow

A practical garment pattern workflow also needs, in increasing maturity:

- seam allowance with persistent parameters and validation;
- notches and grainlines;
- internal marks, darts, folds and construction annotations;
- measurement-driven dimensions and expressions;
- grading and multi-size review;
- deterministic DXF/SVG/TechDraw output;
- plotting/print layout;
- later nesting and manufacturing validation.

These should be semantic Pattern data and adapters around native FreeCAD geometry, not a second drafting kernel.

### Printable sewing-pattern output: research and proposal

This section extends the production-pattern workflow above. It distinguishes vector interchange from a deliverable that a home sewer can print at **100% / 1:1**, assemble, and cut fabric from.

#### Current Cloth implementation (verified on main at `e7e6dc3bc7c6695f5c821f108ee4495df6b33816`)

- `freecad_cloth/pattern/PatternExport.py` derives exports from the authoritative `PatternPiece` / Sketcher source, emits SVG or DXF, includes stable piece/edge/seam identities and construction-mark metadata, derives a nominal cut boundary from seam allowance, and blocks export when a referenced semantic seam is not valid. Export is designed to be deterministic and read-only.
- `freecad_cloth/pattern/PatternExportGui.py` exposes a single-piece task panel with SVG/DXF selection, a free-text unit field (default `mm`), curve-sample count, and output path. `ClothPattern_Export` is a public workbench command.
- `tests/test_pattern_export_semantics.py` and the FreeCAD export smoke / garment end-to-end fixtures cover repeatability, persistent mark identity, metadata, invalid-seam blocking, and save/reload. These are valuable semantic checks, but they do not currently prove that a standards-compliant renderer visibly draws the SVG paths or that the printed dimensions measure correctly.
- The current export is not yet a paper-print workflow: there is no PDF export, page-size/margin model, tiled home-printer output, registration/overlap marks, calibration square, or multi-piece page composition. Grading, marker nesting, and manufacturing validation remain separate roadmap work.

#### Production risks found in the exporter

1. **SVG boundary linework is not painted.** The SVG writer emits the sewing path and cut paths with `fill="none"` but does not assign `stroke` or a stylesheet; grainline/internal `<line>` elements likewise have no stroke. SVG's default `stroke` is `none`, so a conforming renderer has no outline to draw for those elements. Existing string/metadata assertions will not catch a visually blank boundary. This is a release-blocking defect for SVG-based printing. See [MDN: SVG `stroke`](https://developer.mozilla.org/en-US/docs/Web/SVG/Reference/Attribute/stroke).
2. **The unit field labels rather than converts.** Pattern coordinates are emitted unchanged, while the selected unit text is attached to the SVG's physical `width`/`height` and stored as metadata. DXF vertices are also unchanged; units are recorded in the JSON comment rather than the standard DXF `$INSUNITS` header variable. The default `mm` is consistent with the model, but changing the GUI field to `in` or `cm` can silently produce a physically wrong size instead of a converted export. Make millimetres the canonical internal/output geometry unit, or implement and test explicit conversion; do not offer a free-text unit label that changes physical size without conversion. See [Autodesk: DXF HEADER section variables](https://help.autodesk.com/cloudhelp/2024/ENU/AutoCAD-DXF/files/GUID-A85E8E67-27CD-4C59-BE61-4DC9FADBE74A.htm).
3. **The cut contour is emitted as independent open edge paths.** `derive_cut_boundary` offsets each segment separately; the exporters emit each offset edge as an open path/polyline. Adjacent offset endpoints are not joined at corners, so the cut outline may contain gaps or overlaps rather than one continuous closed perimeter. A rectangular piece with allowance is a simple regression fixture: the outer cut loop must be closed and corners must meet exactly.
4. **Notches are marks on the sewing line, not cut-edge notches.** SVG currently writes a filled circle at the sewing-boundary point. DXF writes a short segment from that point in fixed +Y direction. This does not produce a correctly oriented notch on the cutting boundary, and the DXF direction is wrong for many edge orientations. Use a semantic notch model that resolves the outward cut edge, local edge normal and inward depth, and export a recognizable single/double notch or drill mark.
5. **Annotation extents and geometry fidelity need stronger contracts.** SVG bounds are calculated from the sewing and cut-edge points, not from the extents of grainlines and text, so annotations can exceed the declared viewport. Curved Sketcher boundaries are sampled and written as straight polyline segments; a fixed sample count does not bound physical deviation for every curve. Use adaptive sampling with an explicit maximum deviation (or preserve exact curve primitives where the format supports them), and include all visible annotations in layout bounds.
6. **The document/UI model is single-piece.** The panel exports one piece per invocation and does not offer a print preview or page composition. This is suitable as an early interchange adapter, but requires manual handling for a multi-piece garment and offers no guarantee that a paper printer can reproduce the intended physical size.

#### Comparison with CLO and Blender-based workflows

- **CLO separates interchange from printing.** Its [2D Pattern DXF import/export](https://support.clo3d.com/hc/en-us/articles/115000493067-2D-Pattern-DXF-Import-Export) supports Standard DXF and apparel-oriented DXF-AAMA/DXF-ASTM options. Its [2D Patterns (1:1) snapshot](https://support.clo3d.com/hc/en-us/articles/115000556948-2D-Snapshot-1-1) exports PDF and DXF variants with paper dimensions/orientation, units, scale/rotation, line options, and additional-information options. Its [Plot Patterns](https://support.clo3d.com/hc/en-us/articles/360001557927-Plot-Patterns) workflow has a print-layout mode, preview, outline/seam-allowance and notch options, and plotter output. The lesson for Cloth is that DXF/SVG exchange alone is not equivalent to printable output; page layout, line semantics, scale control and preview are part of the user-facing feature.
- **Blender's comparable sewing workflow is an add-on, not a native production pattern-printing pipeline.** [Seams to Sewing Pattern Remastered](https://github.com/Faceless-Ghost/blender-seams-to-sewing-pattern) converts a mesh using its UV layout and offers SVG export for real-world sewing. This is a useful, lightweight route from a 3D mesh to flat outlines, but depends on sound mesh/UV preparation and an explicit real-world scale convention; it should not be treated as equivalent to a Sketcher-authoritative garment pattern with semantic edge IDs and per-edge allowances. Cloth already has native 2D source geometry, so it should export that authoritative geometry rather than introduce a UV-unwrapping step.
- **Useful shared pattern:** preserve the editable garment model, derive print/interchange geometry from it, expose physical scale deliberately, and keep the print layout separate from the source piece. Cloth can reuse those principles without copying either application's implementation.

#### Recommended delivery phases

**P0 — make the current vector exports physically trustworthy**
1. Add explicit print-safe styles to SVG paths/marks (black, visible cut and sewing lines with distinct dash/weight styles; no dependency on external CSS).
2. Treat millimetres as the canonical geometry unit. Replace the free-text field with a clearly defined unit policy; add DXF `$INSUNITS` and validate import scale. If other output units are supported, convert every coordinate, allowance, notch depth, label, and annotation consistently.
3. Build the seam-allowance perimeter as connected geometry with correct corner joins and a closed cut contour. Validate self-intersections, degenerate edges, and allowances too large for local geometry; block with an actionable diagnostic rather than emitting ambiguous cut lines.
4. Export notches at the cut edge, oriented from local edge tangents/normals, with stable single/double-notch semantics. Ensure grainlines and internal marks are visible and included in the page bounds.
5. Add independent output checks: parse and render a representative SVG with a real renderer; inspect the rendered artifact; assert physical dimensions from the SVG root / DXF unit declaration; and add a curved-piece case with a documented geometric deviation limit. Keep current deterministic/read-only and stale-reference tests.

**P1 — deliver a first-class printable PDF**
- Add a **Print Pattern** action alongside interchange export. Start with scale fixed at 100% / 1:1; allow paper size (A4, A3, US Letter, custom), orientation and printer-safe margins.
- Lay a single piece across as many pages as necessary. Include configurable overlap, registration/alignment marks, page IDs/order, trim indicators, and a page overview. A 50 mm or 100 mm calibration square should be printed in the PDF; clearly warn users to disable “fit to page” / scaling in the PDF viewer and printer driver.
- Compose a whole selected set of pieces into one PDF; include piece name/ID and essential pattern information. Preserve vector paths rather than rasterizing the cutting outline. Exporting standalone SVG per piece and an optional combined SVG/ZIP can remain useful for Inkscape/Illustrator users.
- Use one shared print-layout model for PDF and SVG pages so geometry, scale, annotation placement and tile boundaries cannot drift between formats. TechDraw may be an integration option for page objects, but the garment-specific tiling/annotation model should remain owned by Cloth.

**P2 — garment production features**
- Introduce explicit semantic annotation fields for piece name, size, cut quantity, fabric/material, fold edge, dart/fold lines, internal construction, notches and match labels. Export styles should map consistently to SVG groups and DXF layers (for example `CUT`, `SEWING`, `GRAINLINE`, `NOTCH`, `INTERNAL`, `FOLD`, and `ANNOTATION`).
- Add multi-piece export and a paper-layout preview before attempting automatic fabric-marker nesting. Keep multi-size grading, nesting and manufacturing validation as later work; they should build on the validated cut/perimeter and annotation model rather than obscure export correctness.

#### Acceptance criteria for “printable”

A release should not call pattern export print-ready until all of the following pass:

- A 100 × 60 mm test piece with 5 mm all-around seam allowance yields a closed 110 × 70 mm cut perimeter, with the sewing line remaining 100 × 60 mm.
- A calibration square measures exactly 50 mm in the SVG/PDF's declared physical size and in a documented 100% print test; page fit/shrink is not applied silently.
- The SVG renders visible cut/sewing lines, grainline, notch and text without external stylesheets. No required geometry/mark is clipped by the viewport.
- Cut contour joins are continuous; notch geometry intersects the cut boundary and points in the correct local direction; curved edges stay within the stated tolerance.
- A tiled PDF has deterministic page order, visible overlap/registration guides, and matching scale on every tile. Users can reassemble it without guessing alignment.
- Re-export with unchanged model state is byte-deterministic and does not mutate the source document; invalid/stale geometry or semantic seam references block export with a clear reason.

The initial target should be **one reliable piece → one correct SVG/DXF → one correctly scaled tiled PDF**. Only then expand into full marker-making, grading and fabric nesting.

## Fitting and simulation workflow

Fitting is more than moving a mesh once. Useful persistent concepts are arrangement points/anchors, wrap direction, superimpose, reset, body measurements and a named collision target. Simulation then adds mesh quality, material parameters, pinning, solver controls and diagnostics.

Particle distance/resolution is a real quality/performance control. Material data should include density/thickness and stretch/shear/bending/friction where the reference solver can use them. Changing these inputs invalidates derived simulation state.

## Avatar strategy

Use one target-neutral interface:

```text
                 DrapeTarget
                /           \
      Human Mannequin     FreeCAD Geometry
      AvatarService        Shape/Body/Mesh
                \           /
                 CollisionSurface
                       |
                   Simulation
```

The deterministic native mannequin is the release baseline for the documented release slice. A higher-fidelity generated/imported human body is a later provider, not a prerequisite and not a new solver path. Current implementation status must be taken from the current repository, not this design summary.

## UI/UX model

Every task panel should answer, in order:

1. What am I editing and is it valid?
2. What is the next primary action?
3. What reversible/inspection actions are available?
4. Which persistent parameters can I change?
5. How do I recover from stale or invalid state?

Use Preview → Apply for multi-parameter fitting changes. Keep selection highlights, transient previews and task-panel state separate from persistent document authority.

## Release order

### Prototype
Prove the boundaries with a small multi-piece garment, transactional sewing, deterministic arrangement, one mannequin and one generic target, preview mesh, CPU reference drape, save/reload and invalidation.

### MVP
Harden semantic references/topology repair, curved correspondence, 1:N/M:N/free sewing, arrangement points, mannequin measurements/poses, generic targets, material/quality presets, pinning and production-oriented 2D output.

### Production
Add higher-fidelity avatar providers, richer collision targeting, fit/stress/strain/pressure maps, grading/nesting/manufacturing validation, advanced construction and optional solver benchmarks.

## FreeCAD mapping

| Need | Prefer native FreeCAD | Cloth layer |
|---|---|---|
| Pattern geometry | Sketcher + Part/OCCT | PatternPiece identity/semantics |
| Constraints | Sketcher constraints/Expressions | Measurement helpers |
| Persistence | DocumentObject, Links, Groups, Placement, recompute | Stable semantic references/invalidation |
| Mesh | Mesh/MeshPart | PatternIR/mesh adapter |
| Production pages | TechDraw/Draft | Garment layers/annotations/export orchestration |
| 3D target | Part/PartDesign/Mesh | DrapeTarget provider |
| Physics | deterministic CPU reference first | solver adapter + material/quality contract |

## Research references

Primary references used for workflow decisions:

- CLO Help Center: 3D Sewing, Segment Sewing, Free Sewing, M:N sewing, Particle Distance, Auto Sewing, Auto Fitting, Set Grading.
- FreeCAD documentation/source: Sketcher SketchObject, Sketcher constraints, TechDraw workbench/API.
- Style3D documentation/workflows: curved pattern authoring, sewing, simulation quality and DXF interchange.
- Seamly2D: measurement-driven drafting and size-parametric patterns.
- Optitex and comparable production tools: fit/tension analysis and manufacturing-oriented pattern workflows.

Specific URLs are intentionally kept here rather than repeated across multiple dated research notes. Verify current vendor documentation before treating a feature as a compatibility promise.


## UI/UX research consolidation

Window-specific competitor research, layout decisions, interaction requirements, and outstanding host-application checks are maintained in two canonical references:

- [UI style guide](UI_STYLE_GUIDE.md) defines shared panel hierarchy, responsive layout, progressive disclosure, reversible edits, accessibility, semantic viewport presentation, and common Qt implementation conventions.
- [UI/UX review](UI_UX_REVIEW.md) records the current competitor study and decisions for the 14 workbench windows, including implementation gaps and validation still required in real FreeCAD.

The following implementation findings remain part of the product research because they describe runtime/data boundaries rather than panel layout:

### Semantic seam overlay

The viewport overlay is a non-persistent Coin3D subtree derived from canonical seam records. It draws both sampled edge paths using deterministic SeamId colors, directional arrows/notches and paired A/B labels. It is torn down on workbench change; it does not create another seam identity or persisted visualization object. Picking feeds the existing staged Preview/Commit/Cancel transaction.

The current direct-pick shortcut is for 1:1 seams. M:N/free relationships still require explicit Preview. Arc-length correspondence snapping and selected-seam isolation remain follow-up work. Shared viewport presentation tokens live in `freecad_cloth/shared/viewport_gizmo_style.py`; they do not define document or solver state.

### Avatar onboarding and provider semantics

- The built-in MakeHuman provider supplies a posed, landmark-aware rigged target. The FreeCAD geometry provider accepts imported geometry as a surface; it does not import a source rig, skin weights, or animation. UI copy must not imply that arbitrary OBJ/FBX geometry becomes poseable.
- A T-pose is useful for shoulder-span and garment-placement inspection. Existing Standing, Sewing and Sitting presets remain supported.
- The tunic is the recommended human-scale learning journey; the blanket remains a deliberately simpler collision/pinning diagnostic.
- The task-specific sewing, pose, fitting and simulation clips are separate acceptance fixtures, not one continuous session in a single saved tunic document. Documentation must keep that limitation explicit until an integrated fixture verifies persistent document, PatternPiece and Seam identity across the stages.

The detailed UI rationale and dated competitor references were consolidated into the two canonical UI documents above. This file remains focused on product-level garment workflow research, geometry/solver boundaries and distinctive implementation findings.

## Parametric mannequin shape editor

CLO3D separates **Adjust Size** from **Adjust Shape**: garment-facing dimensions such as bust/chest, underbust, waist and hip coexist with shape controls such as breast height/spacing and other body adjustments. Its cup-size workflow derives the bust/underbust difference rather than treating cup size as an unrelated number. This suggests keeping true circumferences authoritative while exposing distinct shape controls in the same editor. Reference: [CLO3D — Adjust Avatar Size](https://support.clo3d.com/hc/en-us/articles/33854094900633-Adjust-Avatar-Size).

MakeHuman provides macro controls for gender, age, muscle, weight, height and proportions, backed by per-vertex target morphs. MPFB2 brings this workflow into Blender and exposes many such body targets and shape controls. Reference: [MakeHuman — Modeling the body](https://static.makehumancommunity.org/makehuman/docs/modeling_the_body.html) and [MPFB2 documentation](https://mpfb.readthedocs.io/).

FreeCAD Cloth keeps the same separation: the gender blend changes localized body proportions; breast fullness is an independent shape control; height, circumference and length values remain named millimetre measurements. The viewport handles are transient Coin overlay geometry and stage edits in the existing task panel; Apply & Rebuild remains the only commit boundary. They deliberately do not add document objects or reuse Surface Pen callbacks.

**Scope note:** the current integration uses a deterministic, localized procedural shape deformation on the pinned HM08 base mesh. It does not yet import MakeHuman's complete library of target-morph files, so breast and gender controls are useful parametric fitting controls rather than a claim of full CLO3D/MakeHuman morph fidelity. The saved parameter schema is migrated forward with neutral defaults for existing documents.

## Full mannequin parameter access (2026-10-15)

The Anny public API separates normalized phenotype inputs (0–1) from local shape changes (−1–1). Its body model exposes the authoritative `phenotype_labels` and `local_change_labels`; `clad-body` exposes a differentiable fitting surface for a subset of anthropometric measurements. The UI should query those labels from the installed libraries instead of hardcoding an incomplete parameter list.

Implementation decisions:

- Keep the common editor compact: named millimetre measurements, broad body-shape controls, and viewport handles stay immediately visible.
- Load the advanced parameter editor only when opened. Search covers original API labels, categories group related controls, and a single reset clears all advanced overrides.
- Persist only non-default phenotype/morph overrides. The existing gender-blend and breast-fullness sliders remain the primary controls for those two values, avoiding duplicate widgets.
- Apply advanced overrides after the differentiable measurement fit. This makes them genuine shape parameters, but means a manual phenotype/morph can deliberately take precedence over one or more requested measurements. The UI and documentation must explain this ordering.
- Expose all 25 entries in the clad-body registry according to their role: the editor stores the full set of usable garment lengths/circumferences, the fitting objective directly constrains its differentiable targets, body mass is an optional native-kg target, and volume/BMI/body-fat/belly-depth remain derived outputs rather than editable shape inputs.
- The current differentiable target list includes sleeve length in addition to the previous stable measurements and offers an optional mass target that tunes the global weight phenotype. Sleeve length must be evaluated in the local-morph stage, not the global phenotype stage, so it cannot trade away the height target. Although clad-body exposes a differentiable `stomach_cm` metric, its sign-only global gradient drove Anny's fitted vertices to NaN in the current optimizer, so stomach circumference remains editable and saved but is explicitly marked as a reference dimension until a stable fitting strategy is validated. Other stored garment measures are likewise marked as saved/reference dimensions rather than direct surface-fit constraints.
- Keep body morph parameters distinct from pose/joint rotations; the existing Pose Mode remains the authoritative editor for the skeleton. Keep the searchable advanced section lazy-loaded and use it to expose every phenotype plus all paired local morphs declared by the installed Anny assets.

References checked on 2026-10-15:

- Anny model API and normalized control ranges: https://github.com/naver/anny/blob/main/README.md
- clad-body measurement registry, differentiable measurement targets, and parameter-sensitivity guidance: https://github.com/datar-psa/clad-body
- User interaction and measurement-editor acceptance: `tests/freecad_avatar_shape_editor_acceptance.py`
- Runtime implementation: `freecad_cloth/avatar/AvatarGui.py`, `freecad_cloth/avatar/AvatarModel.py`, and `freecad_cloth/avatar/AnnyAvatarBackend.py`
