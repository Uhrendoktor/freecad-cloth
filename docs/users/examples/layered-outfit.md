# Layered multi-garment contact test

> **Pin-free native revalidation pending.** The previous fixture used many fixed cloth particles to hold the shirt torso, shoulders, hem and waistband. That produced an artificially stiff, box-like silhouette and is rejected. The replacement fixture must use zero fixed particles across every garment panel. Do not treat the old screenshots below as evidence for the replacement.

This experimental acceptance exercises two independent garment groups on one mannequin: a shaped shirt and an A-line skirt with a separate waistband. The groups share one simulation scene and exchange cloth-to-cloth contact. The garments are assembled only with authored semantic sewing relationships and are allowed to move freely under gravity and collision.

## Absolute construction rule

**No pins are permitted anywhere in a garment example.** The native simulation scene must have `PinMode="None"`, an empty `PinSelection`, and an empty native backend pin inventory. The acceptance checks these conditions at solver construction, every saved checkpoint and after FCStd save/reload. A run with even one fixed cloth particle is a failed example.

The mannequin is a collision target, not a support fixture. The shirt, skirt and waistband must hold together through their authored seams, physically plausible pattern geometry, gravity and contact. Do not replace pins with hard-coded anchors, scripted particle resets, hidden kinematic supports or position corrections that keep selected cloth vertices fixed.

## Fixture structure

The intended native document contains ten Sketcher-backed PatternPieces and sixteen semantic seam relationships across two independent garment groups:

- **Shirt:** shaped front and back panels with a neckline, open curved armholes, side ease and four authored front/back seams. Both panels remain entirely free.
- **Skirt:** four flared panels joined with four semantic side seams. The skirt must hang from its sewn waistband rather than from fixed upper-rim particles.
- **Waistband:** four panels joined to each other and sewn to the skirt at the waist. It remains free like every other cloth panel.
- **Groups:** shirt and skirt remain independent garment groups, with an 8 mm requested inter-garment clearance. No seam is authored between the two independent garments.

The mannequin dimensions, shirt depth, skirt flare and initial layer spacing are geometry/placement inputs only. They are not particle anchors. The body and cloth-to-cloth projectors must resolve contact without adding fixed points.

## Acceptance requirements

The native fixture is not accepted unless all of the following hold:

- Ten source PatternPieces retain their Sketcher links, semantic boundaries and solver-panel mappings.
- All sixteen sewing relationships produce native stitch provenance after build and save/reload.
- The shirt is shaped by its authored panels and seams, not held in a torso tube by fixed centerline, shoulder or hem particles.
- The waistband and skirt stay connected through their authored seams while remaining unpinned.
- The native solver reports zero pins in `PinMode`, the GUI selection and its backend inventory at construction, checkpoints and after reload.
- The two garment groups remain independent; contact projection leaves no residual inter-garment pairs below the requested clearance.
- Semantic seams remain within their measured gap limits; no cloth particles penetrate the mannequin; the solver state remains finite.
- All ten panels show meaningful motion under gravity. A stationary panel, rigid box-like shell, or nearly unchanged cloth silhouette is a rejection even if contact metrics pass.
- The saved FCStd reopens, rebuilds its native solver with zero pins and advances one post-restore step.
- Nine viewport captures are produced: the initial scene, two intermediate axonometric checkpoints and six final orthographic views.

Numeric collision and seam checks are necessary but not sufficient. The final front/rear/left/right/top/bottom views must show a recognizable body-following shirt, natural folds, a plausible skirt hang and a visible waist transition. If the silhouette is box-like, suspended, stiff or materially unchanged by gravity, the example fails. Do not loosen geometry, motion, seam or clearance gates to make a poor drape pass.

## Historical rejected captures

The images below document the old pin-supported implementation only. They are retained for regression comparison and are **not** captures of the replacement pin-free fixture.

### Historical initial arrangement

![Historical pin-supported box-like outfit at step 0](images/layered-outfit/arranged-step-000.png)

### Historical step-60 orthographic views

<table>
  <tr>
    <td><img src="images/layered-outfit/final-front.png" alt="Historical rejected pin-supported outfit, front view" width="480"></td>
    <td><img src="images/layered-outfit/final-rear.png" alt="Historical rejected pin-supported outfit, rear view" width="480"></td>
  </tr>
  <tr>
    <td><img src="images/layered-outfit/final-left.png" alt="Historical rejected pin-supported outfit, left view" width="480"></td>
    <td><img src="images/layered-outfit/final-right.png" alt="Historical rejected pin-supported outfit, right view" width="480"></td>
  </tr>
  <tr>
    <td><img src="images/layered-outfit/final-top.png" alt="Historical rejected pin-supported outfit, top view" width="480"></td>
    <td><img src="images/layered-outfit/final-bottom.png" alt="Historical rejected pin-supported outfit, bottom view" width="480"></td>
  </tr>
</table>

## Open a validated native artifact

A new `layered-outfit-acceptance` artifact will be treated as valid only after the pin-free native acceptance, evidence validator and independent six-view review all pass. Open its `layered-outfit/layered-outfit.FCStd` in FreeCAD and verify the persisted ten-piece/two-group map, sixteen seams, contact settings and empty pin configuration after reload.

For the free-drape single-garment reference, see the [Tunic example](../EXAMPLES.md#2-tunic) and the [user guide](../USER_GUIDE.md). For implementation and review history, see [PR #2847](https://github.com/Uhrendoktor/freecad-cloth/pull/2847).
