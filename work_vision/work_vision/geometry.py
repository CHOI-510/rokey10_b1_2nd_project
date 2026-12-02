# STATUS: DONE | 비전 | 캘리브레이션 파일 필요
"""카메라별 좌표 계산. 카메라마다 픽셀 -> base 좌표(project)만 다르다.
- 고정 카메라: 호모그래피 (픽셀 -> 작업대 XY mm), z = 작업대 높이 + 공구 두께
- 손목 카메라: 정렬된 depth + CameraInfo + (촬영 자세 @ 핸드아이). 촬영 자세와 핸드아이는 같은 TCP 기준
point_mm 의 z 는 모든 카메라에서 공구 윗면이다. 좌표를 믿을 수 없으면 ValueError (NaN 을 내보내지 않는다).
설정값이 없어서 못 구하면 MissingCalibration (ValueError 의 한 종류) -> 비전은 NO_CALIBRATION 으로 답한다."""
import numpy as np
from work_common import geometry as g
from work_interfaces.msg import GraspTarget


class MissingCalibration(ValueError):
    """보정값·공구 치수가 없어서 좌표를 구할 수 없음 (계산 실패가 아니라 설정 문제)."""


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


def areas_at(point, areas):
    """base XY 가 들어 있는 구역들의 id. areas = [{id, x: [lo, hi], y: [lo, hi]}] (트레이 칸)."""
    return [a.get('id', '') for a in areas
            if a['x'][0] <= point[0] <= a['x'][1] and a['y'][0] <= point[1] <= a['y'][1]]


def in_areas(point, areas):
    """base XY 가 구역 중 하나에 있는지 (트레이 제외용)."""
    return bool(areas_at(point, areas))


class HomographyGeometry:
    needs_depth = False

    def __init__(self, H, table_z_mm):
        self.H, self.z = np.asarray(H, dtype=float), float(table_z_mm)

    def projector(self, det, frame, tool):
        if not tool.get('thickness_mm'):
            raise MissingCalibration(f'tools.yaml {det.class_id}.thickness_mm 없음 (z 를 알 수 없음)')
        z = self.z + tool['thickness_mm']
        return lambda uv: np.array([*g.homography_apply(self.H, *uv), z])

    def plane_projector(self, det, frame):
        """작업대 평면 위치만 (트레이 칸 확인용, 공구 두께가 없어도 된다)."""
        return lambda uv: np.array([*g.homography_apply(self.H, *uv), self.z])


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

    def plane_projector(self, det, frame):
        return self.projector(det, frame, {})


class BoardGeometry:
    """side_view: 픽셀 -> 타공판 앞면 위의 점 (base). 호모그래피가 (y, z) mm 를 주고 x 는 판 앞면으로 고정.
    공구 두께는 반영하지 않는다 (로봇이 tools.yaml thickness_mm 로 잡는 깊이를 정한다)."""

    def __init__(self, H, board_x_mm):
        self.H, self.x = np.asarray(H, dtype=float), float(board_x_mm)

    def point(self, uv):
        y, z = g.homography_apply(self.H, *uv)
        p = np.array([self.x, y, z], dtype=float)
        if not np.all(np.isfinite(p)):
            raise ValueError('타공판 좌표가 유효하지 않음')
        return p
