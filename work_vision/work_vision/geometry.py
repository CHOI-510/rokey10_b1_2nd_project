# STATUS: DONE | 비전 | 캘리브레이션 파일 필요
"""카메라별 좌표 계산. 카메라마다 픽셀 -> base 좌표(project)만 다르다.
- 고정 카메라: 호모그래피 (픽셀 -> 작업대 XY mm), z = 작업대 높이 + 공구 두께
- 손목 카메라: 정렬된 depth + CameraInfo + (촬영 자세 @ 핸드아이). 촬영 자세와 핸드아이는 같은 TCP 기준
point_mm 의 z 는 모든 카메라에서 공구 윗면이다. 좌표를 믿을 수 없으면 ValueError (NaN 을 내보내지 않는다)."""
import numpy as np
from work_common import geometry as g
from work_interfaces.msg import GraspTarget


def to_target(det, ax, project, offset_mm):
    """offset_mm: 손잡이 끝에서 잡을 점까지 (없으면 ax.grasp)."""
    head, grasp_px = project(ax.head_point), ax.grasp
    if offset_mm:
        ratio = offset_mm / max(float(np.linalg.norm(head - project(ax.handle_end))), 1e-6)
        if not 0.0 < ratio < 1.0:
            raise ValueError(f'grasp_offset_mm={offset_mm} 이 공구 길이를 벗어남')
        grasp_px = ax.handle_end + (ax.head_point - ax.handle_end) * ratio
    grasp = project(grasp_px)
    yaw = g.yaw_deg(grasp, head)              # 손잡이 -> 머리 방향 [0, 360)
    if not np.all(np.isfinite([*grasp, yaw])):
        raise ValueError('좌표가 유효하지 않음')
    return GraspTarget(class_id=det.class_id, point_mm=[float(x) for x in grasp], yaw_deg=float(yaw),
                       heading_known=bool(ax.heading_known), confidence=float(det.confidence))


def in_areas(point, areas):
    """base XY 가 구역 [{x: [lo, hi], y: [lo, hi]}] 중 하나에 있는지 (트레이 제외용)."""
    return any(a['x'][0] <= point[0] <= a['x'][1] and a['y'][0] <= point[1] <= a['y'][1] for a in areas)


class HomographyGeometry:
    needs_depth = False

    def __init__(self, H, table_z_mm):
        self.H, self.z = np.asarray(H, dtype=float), float(table_z_mm)

    def projector(self, det, frame, tool):
        if not tool.get('thickness_mm'):
            raise ValueError('tools.yaml thickness_mm 없음 (z 를 알 수 없음)')
        z = self.z + tool['thickness_mm']
        return lambda uv: np.array([*g.homography_apply(self.H, *uv), z])


class DepthGeometry:
    needs_depth = True             # depth 와 촬영 자세(capture_posx)가 필요

    def __init__(self, T_tcp_cam):
        self.T_tcp_cam = np.asarray(T_tcp_cam, dtype=float)

    def projector(self, det, frame, tool, r=3):
        T = g.posx_to_matrix(frame.capture_posx) @ self.T_tcp_cam
        valid = det.mask & (frame.depth > 0)
        if not valid.any():
            raise ValueError('공구 위에 유효한 depth 가 없음')

        def project(uv):
            u, v = int(round(uv[0])), int(round(uv[1]))
            win = (slice(max(v - r, 0), v + r + 1), slice(max(u - r, 0), u + r + 1))
            near = frame.depth[win][valid[win]]
            z = float(np.median(near if near.size else frame.depth[valid]))   # 주변에 없으면 공구 전체 중앙값
            return g.transform(T, g.deproject(uv[0], uv[1], z * frame.depth_scale_m * 1000.0, frame.K))
        return project
