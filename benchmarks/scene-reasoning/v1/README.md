# CAD scene-reasoning benchmark v1 (seed dataset)

This is an offline, artifact-only benchmark seed. It compares three evidence conditions on the exact same frozen scene and fixed prompt/schema:

1. `images_only`: the case-specific frozen image set from a GitHub Actions artifact (orthographic, and where retained, oblique or group-isolated views).
2. `scene_map_only`: the CAD-derived `layered-outfit-manifest.json` from that artifact.
3. `combined`: the exact same six images plus the exact same manifest.

The dataset currently contains **three matched triplets**: (1) a metric-pass / visual-quality-reject layered outfit, (2) a technically passing two-panel tunic whose fit heuristic returns `review_required`, and (3) a pin-free two-group contact-correction time series. The tunic remains an uncertain fit-review case, not a confirmed positive garment-fit result. The third case records eight independent-group contact pairs and five corrected particles at step 5, followed by the requested 8 mm hem clearance and zero residual contacts at steps 15/60; its visual fit is not independently adjudicated. Together these cases provide partial diagnostic coverage but do not complete the six required case families: four remain `not_seeded`, while garment-group contact-vs-clearance and valid-drape/topology/seam/fit-measurement remain `partial`; see `dataset.json`. The separate shoulder-seam divergence example remains supplementary because its final manifest and FCStd are missing. The benchmark status remains `seeded_partial_not_accepted`.

The offline `score` command also emits `causal_order_consistent`. A technical failure at pattern construction, topology, sewing preview, initial placement or drape must not be reported alongside completed visual acceptance/rejection; visual fit review follows a passing technical pipeline. `first_failed_stage=none` remains valid for a technical pass with a separate visual rejection, as demonstrated by the first matched case. An `unknown` stage requires downstream visual review to remain unassessed; a confirmed technical failure must reject, while an uncertain technical result remains uncertain.


## Provenance retention

The repository-wide completed-run cap preserves every workflow run referenced by
`matched_cases` and `supplementary_cases` in this versioned dataset. The
maintenance cleanup reads all nested `workflow_run_id` values before selecting
deletions; those runs are retained in addition to the ordinary ten-run history
cap. Package cleanup protects the exact immutable PBD image tags found in
`container_image` fields separately from Git commit SHAs. The canonical workflow
derives these tags as the first 32 hexadecimal characters of a SHA-256 digest
over the FreeCAD CI Dockerfile and its pinned pyPBD patch. Workflow-head commits
are resolved through the Dockerfile tag resolver; benchmark image tags are added
directly to the package-version protected-tag set and are never misrouted as
commit SHAs. If a pinned run is absent from the completed-run inventory, a
digest tag is malformed, or the dataset cannot be read, cleanup fails closed
before deletion. This keeps frozen artifact archives and their execution image
available as unrelated history is pruned.

The retention contract is covered by deterministic tests in
`tests/test_ci_configuration.py`.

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

### Viewpoint robustness payloads

The third matched case also declares the frozen `step15_oblique_group_views` variant. It selects seven images captured at the same simulation checkpoint: one axonometric view plus front/rear/right shirt-only and skirt-only views. The image paths and SHA-256 digests are reused from the original artifact; no new or synthetic renders are introduced. For this variant, `images_only` and `combined` receive the selected images, while `scene_map_only` keeps the exact same scene-map asset. Prompt bytes, prompt hash, answer schema, scene identity and ground truth remain unchanged.

```bash
python tools/ci/scene_reasoning_benchmark.py prepare \
  --case-id layered-outfit-contact-corrected-subclearance \
  --condition images_only --viewpoint-variant step15_oblique_group_views \
  --output /tmp/step15-views-images-only.json
python tools/ci/scene_reasoning_benchmark.py prepare \
  --case-id layered-outfit-contact-corrected-subclearance \
  --condition combined --viewpoint-variant step15_oblique_group_views \
  --output /tmp/step15-views-combined.json
python tools/ci/scene_reasoning_benchmark.py prepare \
  --case-id layered-outfit-contact-corrected-subclearance \
  --condition scene_map_only --viewpoint-variant step15_oblique_group_views \
  --output /tmp/step15-views-scene-map-only.json
```

This seeds a reproducible less-familiar viewpoint payload, but **no model has been evaluated on it**. It does not seed a changed-world-relation counterfactual: the underlying geometry and expected answers are unchanged.

### Image-order robustness payloads

The same immutable image records can be prepared in canonical and reversed order. Only image entries are reordered; their paths, SHA-256 digests, scene identity, fixed prompt, answer schema and any non-image evidence positions remain unchanged. The scene-map-only condition is prepared once because it contains no image list.

```bash
python tools/ci/scene_reasoning_benchmark.py prepare \
  --case-id layered-outfit-metric-pass-visual-reject \
  --condition images_only --image-order original --output /tmp/images-original.json
python tools/ci/scene_reasoning_benchmark.py prepare \
  --case-id layered-outfit-metric-pass-visual-reject \
  --condition images_only --image-order reversed --output /tmp/images-reversed.json
python tools/ci/scene_reasoning_benchmark.py prepare \
  --case-id layered-outfit-metric-pass-visual-reject \
  --condition combined --image-order reversed --output /tmp/combined-reversed.json
```

These payload permutations and deterministic tests are seeded, but **no model has been evaluated on them**. Record separate saved responses and the exact model/version before claiming image-order robustness.

## Score a saved response

Save one response in the exact schema declared in `dataset.json`, then:

```bash
python tools/ci/scene_reasoning_benchmark.py score \
  --case-id layered-outfit-metric-pass-visual-reject \
  --response /tmp/response.json --output /tmp/score.json
```

Scoring reports stage/status/verdict accuracy, piece/edge/landmark localization precision/recall/F1, group-relation accuracy and key coverage, coordinate/metric key coverage (including missing and unexpected keys), complete-map coordinate RMSE in mm and metric RMSE, matched-key diagnostic RMSE for incomplete maps, cross-view consistency, unsupported-claim rate, and false-pass/false-fail flags. Incomplete coordinate or metric maps do not receive a complete-map RMSE. It is deterministic and offline.

## Matched contact-correction case

Matched case `layered-outfit-contact-corrected-subclearance` uses the pin-free native artifact from exact source head `473634129b469916c93175c31ffee5929467a45f`:

- Full validation run: [#49107434938](https://github.com/Uhrendoktor/freecad-cloth/actions/runs/49107434938), attempt 1.
- Artifact ID: `16673961768`, name `layered-outfit-acceptance`.
- Artifact ZIP SHA-256: `e4e086daaeda0c303032751b3f2c2b5618ea9491a13b47bf016b0e9fab334720`.
- Manifest: `layered-outfit/layered-outfit-manifest.json`, SHA-256 `3744f660ba1dd8ab8c48418006a6819f5c3d85acbabbb77b04eb548a60ceb8c6`.

The same immutable artifact supplies 15 images spanning initial/step-5/step-15 axonometric views, step-15 isolated group views and the final six orthographic step-60 views, plus the CAD-derived manifest. Its step-5 checkpoint has 8 inter-cloth contact pairs, 5 corrected particles, 2.483 mm maximum penetration before projection, zero residual penetration and zero remaining contacts. The initial front/back hem lateral offsets are 5 mm against an 8 mm requested clearance; by steps 15/60 the measured front/back hem gap is 8 mm and no residual group contacts remain. At step 60, maximum semantic seam gap is 1.334 mm, minimum body clearance is 11.831 mm, and shirt hem drift is 16.634 mm against the unchanged 25 mm gate. Pin mode is `None` with zero selected/native pins, and the saved FCStd preserves both garment groups.

This is a matched three-condition time-series case (images only / scene map only / combined), not a balanced counterfactual where a separate scene begins already at the requested clearance. Visual production fit is not independently adjudicated; ground truth labels the technical contact correction as pass, visual fit as not assessed, and overall verdict uncertain. Consequently, the garment-group family remains `partial`, not `seeded`.

Verify the archive after downloading it from run #49107434938:

```bash
sha256sum layered-outfit-acceptance.zip
unzip layered-outfit-acceptance.zip -d /tmp/layered-contact-case
python tools/ci/scene_reasoning_benchmark.py validate
python tools/ci/scene_reasoning_benchmark.py verify-assets \
  --case-id layered-outfit-contact-corrected-subclearance \
  --artifact-root /tmp/layered-contact-case
```

Expected archive digest: `e4e086daaeda0c303032751b3f2c2b5618ea9491a13b47bf016b0e9fab334720`.

## Supplementary collision-ladder observation

A second supplementary artifact is retained: avatar collision-ladder rung 10 from run #48622429824, artifact #16444436786, source commit `ec5497dfd4fd4cbea1f75adc6ced0ffbdd955e9b`. The two-piece case begins with six supplied seam particle pairs spanning 80 mm. On the fixed PBD run, those same correspondences converge to a maximum final gap of 0.024589 mm by step 90, while the result remains finite with zero reported target penetration. The artifact ZIP SHA-256 is `bf11cf4c51ee7d1ad2e68d2e7eb6e8e22ffae71ad0ce08a167314f04363b1c5d`.

This is useful supplementary evidence against treating every large **initial** seam gap as a wrong-edge failure. It is explicitly not a wrong/reversed semantic-edge case: the six supplied correspondences are valid and converge. The avatar ladder is not a fully mapped garment-fit scene; visual fit is not assessed and the verdict remains uncertain. It is therefore marked `matched_case=false` with `scene_map_status=partial`, and does not increase matched family coverage. The manifest, embedded artifact observation, run log and six rung images are hash-pinned in `dataset.json`.

Verify the archive and files after downloading the `simulation-collision-ladder` artifact from run #48622429824:

```bash
sha256sum simulation-collision-ladder.zip
unzip simulation-collision-ladder.zip -d /tmp/avatar-ladder
python tools/ci/scene_reasoning_benchmark.py validate
```

Expected archive digest: `bf11cf4c51ee7d1ad2e68d2e7eb6e8e22ffae71ad0ce08a167314f04363b1c5d`.

## Supplementary body-penetration observation

A layered-outfit run from source `4d74c2f6c22bcfece81febe825275f73f56986ab` (run #49386619984, artifact #16807187525) records a step-60 body-containment failure: three particles remain inside the mannequin, minimum unsigned clearance is 0.165067 mm, while the maximum semantic seam gap is 5.113888 mm against a 12 mm limit. The sampled inter-cloth projection counts are zero at steps 5, 15 and 60. The ZIP SHA-256 is `705943abb6f0f2eeb00e7751826ed94c8ad7c733cafe361f21f8a9008e077993`.

The artifact includes a step-60 body-penetration capture and a `body-exit-copy-trial.json` diagnostic. The candidate exits in that diagnostic were **not** applied to the production solve. The final layered-outfit manifest and saved FCStd are missing, so the case is marked `matched_case=false` and excluded from the three-condition comparison.

Verify its extracted files after downloading the `layered-outfit-acceptance` artifact from run #49386619984:

```bash
sha256sum layered-outfit-acceptance.zip
unzip layered-outfit-acceptance.zip -d /tmp/layered-penetration
python tools/ci/scene_reasoning_benchmark.py validate
python tools/ci/scene_reasoning_benchmark.py verify-assets \
  --case-id layered-outfit-step60-body-penetration-unmatched \
  --artifact-root /tmp/layered-penetration
```

## Supplementary per-piece retention observation

A later twelve-facet pin-free run on source `19ccb8286edb7e190135c155a283adff9a0b5144` (run #49585234602, artifact #16903390516) records per-PatternPiece mannequin-contact counts and impulses at steps 5, 15 and 60. The skirt/waistband initially appears fitted at step 15, but all 24 panels exceed the 200 mm step-60 retention limit (mean displacement range 523.795–719.174 mm). At step 60, 14/24 facets have sampled native body contacts and 10 have none; sampled skirt-assembly tangential speed averages 371.053 mm/s and peaks at 2,282.979 mm/s. The ZIP SHA-256 is `9febef8c31fbb0f37f244ecb3f61454805a7253668a9f84caa03efcdf0ae1f3a`.

This artifact has no final manifest, saved FCStd or final six-view set. The per-piece contact helper samples the latest collision pass at each checkpoint, not continuous contact over the interval. The case is supplementary only and does not establish a matched scene map or force-transfer mechanism.

Verify its extracted files after downloading the `layered-outfit-acceptance` artifact from run #49585234602:

```bash
sha256sum layered-outfit-acceptance.zip
unzip layered-outfit-acceptance.zip -d /tmp/layered-retention
python tools/ci/scene_reasoning_benchmark.py validate
python tools/ci/scene_reasoning_benchmark.py verify-assets \
  --case-id layered-outfit-step60-retention-failure-per-piece-contacts-unmatched \
  --artifact-root /tmp/layered-retention
```

## Current limitations

- Three matched triplets are a seed, not a comparative evaluation sample. No model response has been run; model version is `not_run`.
- Four required case families are not seeded: valid/invalid Sketcher pairs, wrong/reversed edge counterfactuals, transform/front-back counterfactuals, and body-vs-inter-cloth failure pairs. Two families are partial: the garment-group case captures within-scene contact correction but lacks a balanced start-separated counterfactual; the valid-drape case has valid topology/seams and a quantified fit-review warning but not confirmed fit acceptance.
- Deterministic canonical/reversed image-order payload variants are seeded and tested, but no model has been evaluated on them. Unfamiliar viewpoints and changed-world-relation counterfactuals are not yet seeded.
- Supplementary failure observations now include the shoulder-seam divergence, the body-penetration failure, and the per-piece skirt-retention failure. Each lacks the final CAD manifest/FCStd required for matched scene-map evidence and remains excluded from matched scoring. The avatar-ladder large-gap seam is also supplementary only: its provided particle correspondences converge, so it is not a wrong/reversed-edge case and it has no independent garment-fit adjudication.
- No model capability claim or aggregate benchmark result is supported by this seed.
