# CAD scene-reasoning benchmark v1 (seed dataset)

This is an offline, artifact-only benchmark seed. It compares three evidence conditions on the exact same frozen scene and fixed prompt/schema:

1. `images_only`: six orthographic images from one GitHub Actions artifact.
2. `scene_map_only`: the CAD-derived `layered-outfit-manifest.json` from that artifact.
3. `combined`: the exact same six images plus the exact same manifest.

The dataset currently contains **two matched triplets**: (1) a metric-pass / visual-quality-reject layered outfit, and (2) a technically passing two-panel tunic whose fit heuristic returns `review_required`. The tunic is an uncertain fit-review case, not a confirmed positive garment-fit result. Together these provide useful diagnostic coverage but do not complete the six required case families: five remain `not_seeded`, and the valid-drape/topology/seam/fit-measurement family is only `partial`; see `dataset.json`. The separate shoulder-seam divergence example remains supplementary because its final manifest and FCStd are missing. The benchmark status remains `seeded_partial_not_accepted`.

## Provenance

Matched case `layered-outfit-metric-pass-visual-reject` uses:

- Source commit: `529e3eb0390f0bafbad100d6e2dba61565488cd0`.
- GitHub Actions run: [#47140833728](https://github.com/Uhrendoktor/freecad-cloth/actions/runs/47140833728), attempt 1.
- Artifact ID: `15744298234`, name `layered-outfit-acceptance`.
- Artifact ZIP SHA-256: `28c28b7e841b3c7d712b09eac6158339234a22ff2d702c01ac1c8509427aa6b1`.
- Pinned FreeCAD/PBD container: `ghcr.io/uhrendoktor/freecad-cloth/pbd-validation:e80b50e5511e1afce9ea9ef1a58682e3`.

The scene map reports ten pattern pieces, sixteen semantic seams, two garment groups, millimetre coordinates and six orthographic camera definitions. At step 60, the maximum semantic seam gap is about 2.936 mm against a 12 mm limit, residual requested inter-cloth clearance deficit is zero against an 8 mm requested clearance, no body-inside particles are reported, and minimum body clearance is about 6 mm. Save/reload is recorded. The six-view result is nevertheless adjudicated as an oversimplified sleeveless, box-like feasibility shell and is **not** accepted as a production-fit garment. `first_failed_stage` is `none`: the technical pipeline completed; visual garment-quality acceptance is a separate `reject` label.

Supplementary case `layered-outfit-shoulder-seam-divergence` uses run #46917880782, artifact #15626856486, source `9ccafb9380878b3e598380a8fbac58d157397ded`, and ZIP SHA-256 `4c447d9a5b41eeef02870a7a26d580f0fd14d198acf0bf3e0be4c590b42929fc`. At step 60, shirt left/right shoulder seam gaps are 45.268 mm / 31.024 mm against a 12 mm limit. It is not a matched case because no final CAD manifest or FCStd exists; the dataset refuses to pretend otherwise.


Matched case `two-panel-tunic-technical-pass-fit-review-required` uses the same source commit and run, but a separate GUI acceptance artifact:

- Source commit: `529e3eb0390f0bafbad100d6e2dba61565488cd0`.
- GitHub Actions run: [#47140833728](https://github.com/Uhrendoktor/freecad-cloth/actions/runs/47140833728), attempt 1.
- Artifact ID: `15746165441`, name `tunic-visual-audit`.
- Artifact ZIP SHA-256: `547bd7dbb0b374746d0fa577bba0cebbee0e1eb277d35180dc3feee7213eeb64`.
- Scene report: `docs/images/generated/scene-understanding.json`, SHA-256 `551ddf90c918dd6b3297499ac59e6f02dce803afdeeac2aeb09ef5e0898345f2`.

This structured CAD-derived report includes two valid 318-point PatternIR/draft boundaries, sixteen edge IDs, four named semantic seams, six orthographic draped images, panel world-space bounds, seam correspondence gaps and the fit-review measurements. The paired production profile completed 90/90 scene steps and 360/360 backend steps; all seven production gates passed. Maximum seam correspondence gap is 0.000129 mm and both panel meshes are finite, connected and have zero reported penetrating vertices.

The fit-review heuristic nevertheless reports a 120.101 mm cloth-top overrun above a bounding-box-derived shoulder reference, greater than its 88.306 mm review threshold. The producer marks the case `review_required`; the report says the shoulder reference is not an anatomical landmark, no independent visual-fit adjudication was performed, and save/reload was not observed. It is therefore labelled technical pass / visual fit not assessed / verdict uncertain—not a positive fit claim.

Download artifact `tunic-visual-audit` from run #47140833728 and verify it independently:

```bash
sha256sum tunic-visual-audit.zip
unzip tunic-visual-audit.zip -d /tmp/tunic-case
python tools/ci/scene_reasoning_benchmark.py verify-assets \
  --case-id two-panel-tunic-technical-pass-fit-review-required \
  --artifact-root /tmp/tunic-case
```

## Download and verify the layered-outfit artifact

Download artifact `layered-outfit-acceptance` from run #47140833728, then:

```bash
sha256sum layered-outfit-acceptance.zip
unzip layered-outfit-acceptance.zip -d /tmp/scene-case-a
python tools/ci/scene_reasoning_benchmark.py validate
python tools/ci/scene_reasoning_benchmark.py verify-assets \
  --case-id layered-outfit-metric-pass-visual-reject \
  --artifact-root /tmp/scene-case-a
```

The first command must print the digest above. The asset verifier independently checks the exact manifest/image files referenced in `dataset.json`.

## Prepare matched condition payloads

```bash
python tools/ci/scene_reasoning_benchmark.py prepare \
  --case-id layered-outfit-metric-pass-visual-reject \
  --condition images_only --output /tmp/images-only.json
python tools/ci/scene_reasoning_benchmark.py prepare \
  --case-id layered-outfit-metric-pass-visual-reject \
  --condition scene_map_only --output /tmp/scene-map-only.json
python tools/ci/scene_reasoning_benchmark.py prepare \
  --case-id layered-outfit-metric-pass-visual-reject \
  --condition combined --output /tmp/combined.json
```

Each payload carries the same prompt bytes/hash, case/scene ID and answer-schema ID. The benchmark does not call any model. Record the evaluated model/version, exact response, condition, operator and human adjudication in a separate run record before drawing comparisons. Do not compare responses from different prompt/model/schema versions.

## Score a saved response

Save one response in the exact schema declared in `dataset.json`, then:

```bash
python tools/ci/scene_reasoning_benchmark.py score \
  --case-id layered-outfit-metric-pass-visual-reject \
  --response /tmp/response.json --output /tmp/score.json
```

Scoring reports stage/status/verdict accuracy, piece/edge/landmark localization precision/recall/F1, group-relation accuracy and key coverage, coordinate/metric key coverage (including missing and unexpected keys), complete-map coordinate RMSE in mm and metric RMSE, matched-key diagnostic RMSE for incomplete maps, cross-view consistency, unsupported-claim rate, and false-pass/false-fail flags. Incomplete coordinate or metric maps do not receive a complete-map RMSE. It is deterministic and offline.

## Current limitations

- Two matched triplets are a seed, not a comparative evaluation sample. No model response has been run; model version is `not_run`.
- Five required case families are not seeded: valid/invalid Sketcher pairs, wrong/reversed edge counterfactuals, transform/front-back counterfactuals, garment-group contact-vs-clearance pairs, and body-vs-inter-cloth failure pairs. The sixth family is partial: the tunic case has valid topology/seams and a quantified fit-review warning, but not confirmed fit acceptance.
- Image reordering, unfamiliar viewpoints and changed-world-relation counterfactuals are not yet seeded.
- The supplementary shoulder-seam failure has images/logs but no complete CAD map; it is excluded from matched condition scoring.
- No model capability claim or aggregate benchmark result is supported by this seed.
