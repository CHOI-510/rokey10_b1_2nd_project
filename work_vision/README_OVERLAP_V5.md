# V6.0 experimental area-only normalization

- Keep capture height, calibrated areas, fixed PCA grasp point and robot/control APIs unchanged.
- Group two same-class deficit fragments only with a deficient pixel union and one common plausible touching upper. Disjoint fragments require a visible blocker between their centroids. Grouped masks are area/obstacle evidence only, never pick targets. Unverified duplicates still fail closed.
- Infer a unique touching blocker without treating non-contacting neighbors as competing blockers. For ranked TIDY, a separated invalid neighbor does not veto an otherwise normal mask; all masks remain in the clearance check. Invalid touching neighbors, multiple touching blockers and excessive overlap remain conservative.
- Separate area eligibility from precise checks and skip PCA for ineligible masks. Preserve ranked TIDY fallback and strict class-filtered policy. Cache pair incidences and mask pixel coordinates. No alternate grasp point or motion change.
- Validate with actual images and depth before robot use. A missing depth sample or clearance failure still rejects the fixed grasp point.

# V5.5 ranked TIDY fallback (experimental)

- State order remains CLEAR > UPPER > UNKNOWN; BLOCKED never returned.
- Pre-PCA UNKNOWN order uses calibrated absolute area error and confidence.
  Final order still uses measured grasp validity and clearance, so all candidates
  in the current frame are refined before returning the ordered valid list.
- Unfiltered wrist requests may return a normal-area ambiguous UNKNOWN, or a
  plausible enlarged upper UNKNOWN beside a touching DEFICIT, within the V5.4
  area cap. Excessive shared pixels, invalid nearby masks, known lower tools,
  deficits, isolated oversized masks and missing references remain excluded.
- Existing PCA, heading, local Depth, finite pose and SEG margin checks apply.
- Class-filtered requests retain V5.4 rules (including FETCH). Ranked TIDY
  queues one STOW with a marker; that STOW remeasures the whole current frame,
  validates only its queued class, and never uses a stale grasp. If no longer
  eligible, the pending TIDY rescan can choose another candidate. No robot fault
  recovery or interface changes. No global order across multiple camera views.
- V5.4 calibration and all physical robot settings are unchanged. This is a
  diagnostic/bench test policy, not collision certification or a guarantee that
  an ambiguous tool is uppermost. Validate gripper swept volume and stacking
  before real motion; review with the control team before merging.

# V5.4 experimental update (supersedes V5.3 interference policy)

Apply incremental patch to V5.3. Keep V5.3 measured references and cleaning.
Use area_reference_v54.yaml table_overlap block. Only a unique touching blocker
of a DEFICIT may use median * 1.20 as upper bound; isolated oversized masks
remain UNKNOWN. Other ambiguity and duplicate checks remain. Actual visible
cleaned mask distance replaces box distance (20 px). Legacy bbox_* fields are
compatibility aliases; viewer additionally records mask_* fields. This is a
2D point screen, not a finger footprint, hidden-object or trajectory check.
Diagnostic testing only until physical clearance is validated.

# V5.3 experimental noise update (supersedes V5.2 thresholds below)

Apply this incremental patch only to the V5.2 fixed-return branch (1825e19).
Use the separately supplied area_reference_v53.yaml table_overlap block in
cameras.yaml. Do not reuse the unprocessed V5.2 area reference with V5.3.

- Remove small disconnected components before area analysis, PCA and Depth.
  Cumulative removal budget: min(600 px, 4% of the largest component). This
  reference-independent scale is deliberately more conservative than a raw
  normal-area threshold and avoids circular calibration. Preserve components
  within near_px (4px) of any other raw mask, image-border components, and large
  components. If the cumulative eligible area exceeds budget, keep all.
- Raw detection masks remain unchanged and are stored in NPZ; JSON includes
  raw_area_px and noise_removed_px for each processed candidate.
- min_loss_fraction = 0.07, still requires area below normal_low_px. Keep
  existing class-conflict checks, grasp checks, return policy and priority.
- Offline calibration uses the same cleaning and excludes isolated calibration
  samples with >=50 px residual outside the largest component. Reprocessing
  82 supplied samples retained 77: hammer 21, wrench 18, screwdriver 18,
  cutter 20. Wrench and screwdriver below 20 are provisional. Collect more
  manually verified isolated samples before final baseline approval.
- Offline saved-mask replay improved inferred upper/lower pairs from 1/6 to
  3/6, but misses and excessive overlap remain. No live model, full ROS build,
  grasp accuracy or physical clearance has been verified. Do not deploy to
  actual robot motion based on these results alone.

## Previous V5.2 documentation (historical; use V5.3 settings above)

# V5.2: fixed-view area-first worktable vision (fixed return policy)

Base reviewed: `main` commit `15c8bcf08c87df59be4ad76759b2061bbabf35f8`.
This is the complete vision update from the V3-based main, including V5 and V5.1
changes. Do not stack it on top of previously applied V5/V5.1 patches. Only
work_vision and work_bringup/config/cameras.yaml change. The control review
patch is separate; no robot, scheduler, ROS interface, Top View, board or hang
algorithm is modified here.

## Algorithm

1. Top View returns coarse BASE XY for aiming (unchanged).
2. Downward wrist RGB-D capture must match 640x480, camera-to-table distance
   352 +/- 5 mm, downward angle within ~5 degrees and the calibrated color K
   within 1%. Horizontal board captures retain the legacy path; intermediate
   or upward orientations fail rather than bypass the area guard. A completely
   incorrect horizontal table pose cannot be distinguished from a board pose
   without a separate process field; retain the approved robot poses.
3. Count native SEG pixels with the same model and preprocessing. Compare to
   each class median and normal range. `loss = 1 - area_px / median_px`.
   NORMAL within bounds; DEFICIT below the low bound AND loss >= 10%;
   otherwise UNKNOWN. No raw area rescaling by depth, no bridge analysis.
4. Inspect nearby pairs (4 px). A DEFICIT with exactly one NORMAL neighbor
   touching within 1 px and shared fraction <=5% implies probable BLOCKED/UPPER.
   Multiple possible blockers, excess overlap, duplicate classes, clipped masks,
   missing references, or unresolved area/contact relationships stay UNKNOWN.
   Nearby but separate normal masks can be CLEAR. No ADJACENT output.
5. Run the existing grasp-only mask quality checks, PCA and Local Depth for
   CLEAR, UPPER, UNKNOWN. BLOCKED is deferred. Project finite XYZ and signed yaw
   into BASE, using exclusive inner masks (1 px erosion) for depth and existing
   8 mm local P90-P10 limit. Reject surfaces outside table -3 to +80 mm.
6. Check the PCA grasp point against other raw axis-aligned bounding boxes
   expanded by 20 pixels and the image boundary. Store nearest raw box distance.
   This is a conservative 2D screen, NOT a gripper/trajectory clearance proof.
7. Rank CLEAR > UPPER > UNKNOWN > BLOCKED. UNKNOWN stays one state: sort by
   calibrated valid PCA/depth/heading/bbox first, reference availability,
   absolute deviation from normal area (ascending), nearest other box distance
   (descending), YOLO confidence (descending). No arbitrary score or U1-U3.
8. Apply return policy AFTER full-scene analysis and ranking, then class_filter.
   GraspTarget[] is in vision order; confidence remains actual detector confidence.
   A successful unfiltered scan with no eligible candidate returns success with
   an empty list, allowing the proposed TIDY control flow to inspect another aim.
   Calibration/geometry/frame faults still fail; a requested rejected class
   still fails closed. No stale grasp pose is stored or returned.

## Return policy and team integration

`mode: guard` is the intended operating path. All configured tool reference
areas and reference_k must be populated before ROS worktable processing.
The fixed return policy has no per-state enable switches. NORMAL CLEAR and
inferred UPPER pass only with valid PCA/depth, heading, finite coordinates and
bbox checks. UNKNOWN passes only when it has NORMAL area and is caused solely
by contact between normal masks with no shared mask pixels. A deficit, oversize,
missing reference, possible lower tool, duplicate, ambiguous shared mask or
invalid grasp cannot pass. BLOCKED never passes.

This change makes eligible UPPER and contact-only UNKNOWN immediately visible
to control in guard mode. Do not deploy for actual robot motion until team
approval and controlled physical tests of finger opening, support/lift
clearance, measured Z accuracy and motion safety. A 20px bbox margin does not
account for actual finger span, object support, unknown objects or the full
swept volume. The current robot uses measured surface Z (table floor + fixed
offset vs surface-based depth), but that is not proof of stack-safe motion.
See robot.yaml table.grip_depth_mm.
`observe`/`off` retain the legacy path and must not be used as an operating
substitute for the guard. The viewer does not issue robot commands.

Assumed separate control change: TIDY queries all visible tools at a wrist aim
with class_filter=[], preserves response order, schedules one existing STOW,
then rescans. Set `control.yaml` tidy.vision_order only after that patch has
been reviewed/tested. STOW/FETCH remeasure requested class; FETCH semantics
unchanged. Priority is local to each wrist view, not a global table order.

## Recommended initial settings

640x480, 15 FPS in standalone viewer (matches current team camera config),
352 mm distance, +/-5 mm, min_down_cos=0.9962, K tolerance 1%, confidence .5,
min_mask_px 50, min_loss_fraction .10, near_px 4, contact_px 1,
max_shared_fraction .05, bbox_margin_px 20, erode_px 1, min_height_mm -3,
max_surface_height_mm 80. Existing grasp-only settings (PCA, Depth) unchanged.
These are engineering starting values, NOT measured optimal thresholds. Fixed
camera-to-table height does not eliminate tool elevation, tilt or pixel-area
changes; 10% can miss small occlusions. An enlarged upper mask remains UNKNOWN.

## Collect actual normal areas (stationary robot, standalone RealSense)

Source ROS/installed workspace and set PYTHONPATH to the work_vision and
work_common source package directories. Use the same model as the team.

```bash
export PYTHONPATH="$PWD/work_vision:$PWD/work_common:$PYTHONPATH"
python3 work_vision/scripts/realsense_live_v5.py \
  --model models/tool_best.pt --config work_bringup/config/cameras.yaml \
  --serial 147122075430 --device 0 --fps 15 \
  --out ~/realsense_grasp_test/results/area_reference_v52
```

Press R, choose an empty table ROI, then Enter. Keep camera fixed. Alternatively
pass the actual stationary capture TCP pose via --posx (BASE diagnostic mode).
Collect 20 manually verified unoccluded single-tool captures per class; vary
orientation and in-frame positions. Press S to save JPG/JSON/NPZ; Q quits.
Before references exist, UNKNOWN is expected. Remove wrong/clipped captures.
The viewer rectifies if necessary; verify that its preprocessing and CameraInfo
match the actual ROS color stream before using the baseline in the real system.
Never use TABLE LOCAL coordinates for robot motion. If the team uses a different
camera, model, preprocessing, capture distance or resolution, recollect.

```bash
python3 work_vision/scripts/calibrate_area_reference.py \
  --input ~/realsense_grasp_test/results/area_reference_v52 \
  --config work_bringup/config/cameras.yaml \
  --output ~/realsense_grasp_test/area_reference_v52.yaml \
  --min-samples 20 --padding 0.05
```

Replace only the existing `table_overlap` block in cameras.yaml with the generated
block after reviewing P50, P5*0.95 and P95*1.05. No real references are invented.
The generated YAML retains the input settings; do not overwrite other camera,
calibration or hang settings. Use a separate output folder for
clutter/stack tests. Recheck pose, mask area, state, rank, grasp_valid, bbox_clear,
bbox_clearance_px, return_allowed and return_reason. Return eligibility is
analysis output, not automatic motion. A fully hidden tool is not detectable.

## Tests and application

The overlap policy is included in the repository. Run these tests from the repository root.

```bash
export PYTHONPATH="$PWD/work_vision:$PWD/work_common:$PYTHONPATH"
python3 -m unittest discover -s work_vision/test -p 'test_area_overlap_v5.py' -v
python3 -m unittest discover -s work_vision/test -p 'test_unknown_priority.py' -v
python3 -m unittest discover -s work_vision/test -p 'test_area_v52_policy.py' -v
python3 -m unittest discover -s work_vision/test -p 'test_rgbd_overlap_v3.py' -v
```

Preparation environment: 55 synthetic/regression tests passed (21+7+12+15).
Full ROS workspace build/test, actual model, camera and robot are NOT tested here.
The policy preserves current GraspTarget/LocateTools messages and original confidence.
Do not merge into production until references, integration and physical tests pass.
