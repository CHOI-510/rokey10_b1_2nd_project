"""Shared RGB-D worktable diagnostic pipeline using existing work_vision APIs. Never issues motion."""
from dataclasses import dataclass, field
from types import SimpleNamespace
import numpy as np
from work_common import geometry as g
from .rgbd_overlap import base_height_map, analyze_rgbd, DepthSettings
from .overlap_analysis import State
from .pick_priority import sort_pick_priority
from .pca_grasp import analyze
from .detection_refinement import refine
from .depth_quality import grasp_projector
from .geometry_local import to_target

@dataclass
class Candidate:
    detection: object
    rank: int
    state: str
    blocked_by: list
    visible_z_mm: float | None
    grasp_pixel: list | None = None
    axis_pixel: list | None = None
    surface_xyz_mm: list | None = None
    yaw_deg: float | None = None
    reason: str = ''
    grasp_valid: bool = False
    heading_known: bool = False
    visible_depth_quality: dict = field(default_factory=dict)
    relation_reason: str = ''
    instance_id: str = ''


def capture_transform(frame, geo):
    """Existing project's TCP -> optical camera transform, millimetres."""
    try:
        pose = np.asarray(frame.capture_posx, dtype=float)
        if pose.shape != (6,) or not np.isfinite(pose).all():
            raise ValueError('invalid capture pose')
        T = g.posx_to_matrix(pose.tolist()) @ np.asarray(geo.T_tcp_cam, dtype=float)
    except (ValueError, TypeError, AttributeError) as e:
        raise ValueError('invalid capture geometry') from e
    if (T.shape != (4, 4) or not np.isfinite(T).all() or
            not np.allclose(T[3], [0, 0, 0, 1]) or
            not np.allclose(T[:3,:3].T @ T[:3,:3], np.eye(3), atol=1e-3) or
            not np.isclose(np.linalg.det(T[:3,:3]), 1., atol=1e-3)):
        raise ValueError('invalid rigid capture transform')
    return T


def is_table_capture(frame, geo):
    # Current control shares robot_view between table_refine and hook_refine.
    # Current table pose [0,180,90] faces down; board pose faces horizontally.
    return bool(capture_transform(frame, geo)[2,2] <= -.85)


def inspect_rgbd(detections, frame, geo, tool_configs, table_z_mm, cfg=DepthSettings(), log=lambda _:None):
    """Frame uses aligned rectified images and actual stationary capture_posx.
    Candidate coordinates are measured surfaces, NOT robot TCP targets.
    All detections must be passed before class filtering. No action/service calls.
    """
    dets=[d for d in detections if d.class_id in tool_configs]
    T=capture_transform(frame, geo)
    # Worktable view only: camera optical +Z should point approximately downward.
    if T[2,2]>-.85: raise ValueError('camera not facing table')
    if frame.depth is None or frame.color.shape[:2]!=np.asarray(frame.depth).shape:
        raise ValueError('missing or unaligned depth frame')
    z=base_height_map(frame.depth,frame.K,frame.depth_scale_m,T)
    relations,visible,inner=analyze_rgbd(dets,z,table_z_mm,cfg)
    rejected=refine(dets,frame.color.shape,'robot_view')
    names={id(d):f'{d.class_id}@{i+1}' for i,d in enumerate(dets)}
    results=[]
    clean_depth=np.asarray(frame.depth).copy()
    clean_depth[~np.isfinite(z)|(z<table_z_mm+cfg.min_height_mm)]=0
    frame_for_depth=SimpleNamespace(depth=clean_depth,K=frame.K,
                                    depth_scale_m=frame.depth_scale_m,
                                    capture_posx=frame.capture_posx)
    order={id(d):n for n,d in enumerate(dets)}
    for rank,d in enumerate(sort_pick_priority(dets,relations),1):
        i=id(d); state=relations.states[i]
        c=Candidate(d,rank,state.value,[names[j] for j in sorted(relations.blocked_by[i],key=order.get)],visible[i])
        c.instance_id=names[i]
        c.visible_depth_quality=relations.visible_depth_quality[i]
        c.relation_reason=('unresolved contact or mask' if state==State.UNKNOWN else state.value.lower())
        results.append(c)
        if state not in (State.CLEAR,State.UPPER): c.reason='not a grasp candidate'; continue
        if i in rejected: c.reason=rejected[i]; continue
        tool=tool_configs[d.class_id]
        try:
            ax=analyze(d.mask,tool.get('handle_end'),None,class_id=d.class_id,log=log)
            c.grasp_pixel=np.asarray(ax.grasp).tolist(); c.axis_pixel=np.asarray(ax.axis).tolist()
            # Exclude boundaries and ambiguous instance pixels from Depth only.
            # PCA stays on the original mask. The strict projection/yaw search
            # uses the exclusive inner mask and can choose a shorter valid axis span.
            clean=SimpleNamespace(mask=inner[i],class_id=d.class_id,confidence=d.confidence)
            project=grasp_projector(geo,clean,frame_for_depth,tool,log=log)
            def checked(uv):
                x,y=np.rint(uv).astype(int)
                if not (0<=y<inner[i].shape[0] and 0<=x<inner[i].shape[1] and inner[i][y,x]): raise ValueError('projection point near mask boundary')
                p=project(uv)
                if p[2]<table_z_mm+cfg.min_height_mm: raise ValueError('surface below table')
                return p
            target=to_target(clean,ax,checked,tool.get('grasp_offset_mm'))
            c.surface_xyz_mm=list(target.point_mm); c.yaw_deg=float(target.yaw_deg); c.heading_known=bool(target.heading_known); c.grasp_valid=True
        except ValueError as e: c.reason=str(e)
    return results,relations
