# Worktable RGB-D overlap V3 (mask-first)

> 이전 V3 개발 기록입니다. 현재 운영 설정과 실행 방법은 [비전 README](README.md)와 [V5.3 문서](README_OVERLAP_V5.md)를 참고합니다.

Reviewed against main `4164167e60fb88e607a74f89317a82064b59a118` (PR #52, table wrist refinement).

## Scope and current robot contract

- Reuse the existing YOLO detector, per-tool Global PCA / Width Profile / Local PCA,
  `grasp_projector`, `geometry_local.to_target`, and hand-eye calibration.
- The current `table_scan` (top_view) and `table_refine` (robot_view) sequence is unchanged.
  `LocateTools.srv`, `GraspTarget.msg`, control, fake, robot, and hang paths are unchanged.
- The same `robot_view` is shared by table and hook refinement, without a process field in
  `LocateTools`. The node applies the new pipeline only for `robot_view` with RGB-D and
  an actual capture transform whose optical +Z has BASE Z component <= -0.85.
  This matches the current table viewing pose. Horizontal hook views keep the old path.
  If camera mounting/view poses change, review this routing; a future explicit process
  discriminator would be stronger. Do not assume other viewpoints have overlap guarding.
- `table_overlap.mode: guard` (configured by the patch): only CLEAR candidates that pass
  existing PCA and strict local Depth projection are returned as existing GraspTarget messages.
  UPPER may have a valid diagnostic grasp point, but is not returned for motion.
  The latest robot `approach_table` uses the configured table plane + `grasp_dz_mm` (24 mm
  in robot.yaml), not the measured surface Z. Upper/adjacent/unknown/blocked candidates
  must not be picked automatically until height, finger sweep and collision handling are validated.
  CLEAR is an image-based estimate, not a physical collision certificate.
- `observe` logs V3 results but preserves the old output path; use only for diagnostics with
  robot motion disabled. `off` disables the feature (old behavior). Neither is an alternative
  to fixing height/clearance before attempting stacked-tool picks. Missing section defaults to off.
- A requested blocked candidate yields `success=False` with existing `ErrorCode.INTERNAL`
  and a `table_overlap_guard:` reason when no other valid requested target is returned.
  Current controller `_call` holds rather than using the stale coarse target.
- The controller still sorts returned targets by confidence and requests a single class for
  table_refine. The diagnostic ranking is NOT a global TIDY execution order. Automatically
  removing a blocker for FETCH/STOW requires a coordinated control/robot change. Do not
  overload `confidence`, `heading_known`, `point_mm[2]` or other existing fields with priority.

## V3 rules

1. Analyze all detected project tool classes before applying `class_filter` and before the
   existing grasp-only `refine` rejection. Use 4 px mask-near margin, significant connected
   components and a centroid-line bridge across the two fragments. Require both fragments
   near the same connected proposed upper object; do not require per-fragment PCA alignment.
2. The bridge score is the fraction of sampled gap centerline pixels covered by the other mask
   (not a full reconstructed footprint). Reject excessive overlapping mask ownership (>5%).
3. Strong bridge >= 0.85: accept mask order if Depth supports it or is unavailable/inconclusive.
   Medium bridge >= 0.65: require supporting Depth. Reliable contrary Depth rejects the order.
   No bridge: do not infer vertical order from height difference alone. Connected near masks
   with negligible overlap may be ADJACENT; uncertain shape/mask ownership yields UNKNOWN.
4. Auxiliary Depth: erode 1 px, exclude shared mask pixels, sample within 20 px of the other mask,
   min 10 finite samples / valid ratio 0.30, P90-P10 <= 25 mm, signed upper-minus-lower >= 5 mm
   supports; <= -5 mm conflicts. Whole-mask height is diagnostic only. The original local
   grasp Depth quality settings are unchanged (8 mm spread); no whole-mask fallback for grasp.
5. Rank CLEAR -> UPPER -> ADJACENT -> UNKNOWN -> BLOCKED; stable order within a rank.
   Grasp validity and overlap class are separate. Coordinates are visible surface XYZ, not TCP Z.

## Local verification (no motion)

From a sourced Jazzy workspace with project dependencies:

```bash
export PYTHONPATH="$PWD/work_vision:$PWD/work_common:$PYTHONPATH"
python3 -m unittest discover -s work_vision/test -p test_rgbd_overlap_v3.py -v
python3 work_vision/scripts/realsense_live_v3.py \
  --model models/tool_best.pt --config work_bringup/config/cameras.yaml \
  --device 0 --out results/live_v3
```

R: select an empty table ROI, S: save, Space: pause, Q: quit. Without `--posx` the frame is
TABLE LOCAL, never robot BASE. `--posx` requires actual stationary TCP pose and valid hand-eye.
Use a stopped robot; do not share the camera with a running driver. The viewer stores the masks
and model detections in NPZ along with RGB-D, transform and calibration; do not commit raw images,
models, or local results. `results/` should remain untracked. See `git status` before commit.

The 2026-12-03 V2 data had failed upper-tool depth spreads of 19.51, 21.05, 21.12 mm, with
bridge scores 0.951, 1.0, 1.0. Those motivate the trial thresholds. The saved V2 NPZ has no
segmentation masks and unavailable medians are absent from its JSON: the included regression
checks replay recorded bridge/available-height evidence only, not YOLO or RGB-D inference.
The tests use synthetic masks and recorded summary metrics; the entire ROS node, live GUI,
actual segmentation and robot behavior require local testing. Partial occlusion without a
fragment split, multiple layers, completely hidden tools, and poor FOV remain limitations.
