"""PCA-only target conversion. Integrate with geometry.py after team approval."""
import numpy as np
from work_common import geometry as g
from work_interfaces.msg import GraspTarget
from . import grasp_settings as S


def to_target(det, ax, project, offset_mm=None):
    # The fixed-offset contract must not silently override the PCA result.
    if offset_mm is not None:
        raise ValueError('PCA mode requires grasp_offset_mm: null; agree on hanging strategy first')
    uv = np.asarray(ax.grasp, dtype=float)
    axis = np.array(ax.axis, dtype=float, copy=True)
    if uv.shape != (2,) or axis.shape != (2,) or not np.all(np.isfinite([*uv, *axis])):
        raise ValueError('invalid PCA result')
    norm = np.linalg.norm(axis)
    if norm <= 1e-9:
        raise ValueError('invalid PCA axis')
    axis /= norm
    # Symmetric samples on the actual tool mask; avoid extrapolating outside it.
    mask = np.asarray(det.mask, dtype=bool)
    def inside(p):
        x, y = np.rint(p).astype(int)
        return 0 <= y < mask.shape[0] and 0 <= x < mask.shape[1] and mask[y, x]
    if not inside(uv):
        raise ValueError('grasp outside mask')
    for step in S.YAW_STEPS_PX:
        left, right = uv - step * axis, uv + step * axis
        if all(inside(uv + t * axis) for t in np.linspace(-step, step, int(2*step)+1)):
            break
    else:
        raise ValueError('insufficient mask support for local yaw')
    def project_sample(label, point):
        try:
            return np.asarray(project(point), dtype=float)
        except ValueError as error:
            # Preserve exception subclasses used by service error mapping.
            error.args = (f'{label}: {error}',)
            raise

    grasp = project_sample('grasp center projection', uv)
    p0 = project_sample('yaw negative endpoint projection', left)
    p1 = project_sample('yaw positive endpoint projection', right)
    if any(p.shape != (3,) for p in (grasp, p0, p1)) or not np.all(np.isfinite([*grasp, *p0, *p1])):
        raise ValueError('invalid projected coordinates')
    if np.linalg.norm((p1-p0)[:2]) <= 1e-6:
        raise ValueError('degenerate projected yaw')
    yaw = g.yaw_deg(p0, p1)
    conf = float(det.confidence)
    if not np.isfinite(conf) or not 0 <= conf <= 1:
        raise ValueError('invalid confidence')
    return GraspTarget(class_id=det.class_id, point_mm=grasp.tolist(), yaw_deg=float(yaw),
                       heading_known=bool(ax.heading_known), confidence=conf)
