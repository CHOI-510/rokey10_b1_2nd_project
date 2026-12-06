# SEG-only table_scan + wrist RGB-D V3

> 이전 V3 개발 기록입니다. 현재 운영 설정과 실행 방법은 [비전 README](README.md)와 [V5.3 문서](README_OVERLAP_V5.md)를 참고합니다.

Reviewed main 82e5471e0a88b68cd903605cd3676492c879995d. The upstream vision_node.py and cameras.yaml blobs match the previous V3 patch basis.

- top_view LocateTools: YOLO mask bounding-box center -> existing Homography plane projector. No grasp-only refine, PCA or direction selection; fragmented masks are kept. Small/clipped/invalid masks are rejected. No new model or ROS interface.
- GraspTarget remains wire-compatible: point_mm=[BASE X, BASE Y, configured table Z], yaw_deg=0 placeholder, heading_known=false. This response is strictly a camera aiming point, NEVER a pick target. Other clients calling top_view must honor this contract.
- FETCH/STOW use the existing refine_on_table. It requires robot_view/table pose, requests wrist results and refuses unknown heading. No fallback to coarse yaw. Existing MoveTo(table) uses coarse XYZ to calculate shooting pose.
- Wrist V3 examines all detected classes before class_filter. CLEAR -> UPPER -> ADJACENT -> UNKNOWN -> BLOCKED is local diagnostic priority. Guard only returns CLEAR and valid grasp points because current robot uses fixed Z. No automatic blocker removal, global TIDY ordering or stacked-tool motion. Controller still orders initial tasks by confidence; a separate control/robot change is required for full scenario. Completely hidden or clipped tools and limited camera FOV remain limitations.
- Hook refine, hang, existing ROS message/service definitions and robot motion stay unchanged. V3 routes wrist table view by capture orientation, as in prior patch.
- Use guard, never observe/off with real motion. Verify calibration, FOV and actual robot integration before motion. This patch does not certify collision safety.

From repository root, sourced Jazzy workspace:
```
export PYTHONPATH="$PWD/work_vision:$PWD/work_common:$PYTHONPATH"
python3 -m unittest discover -s work_vision/test -p test_coarse_detection.py -v
python3 -m unittest discover -s work_vision/test -p test_rgbd_overlap_v3.py -v
```
For full ROS service/control regression, use colcon test on work_vision and work_control after build. Existing test fixtures may need the V3 guard calibration setup for synthetic wrist frames; no ROS runtime/hardware was available here.
