"""Shared RGB-D worktable diagnostic pipeline using existing work_vision APIs. Never issues motion."""
from dataclasses import dataclass, field
from types import SimpleNamespace
import numpy as np
from work_common import geometry as g
from .rgbd_overlap import base_height_map  # shared projection only; V3 bridge not called
from .area_overlap import (AreaSettings, analyze_area, validate_capture,
                           exclusive_inner_masks, grasp_mask_screen, clean_area_masks,
                           group_occluded_fragments)
from .overlap_analysis import State
from .pick_priority import sort_area_priority, rank_area_candidates, area_return_reason, area_gate_reason
from .pca_grasp import analyze
from .area_overlap import suppress_near_identical_masks
from .overlap_diagnostics import edge_evidence, diagnostic_directory
from .detection_refinement import refine
from .depth_quality import grasp_projector
from .geometry_local import to_target

ALTERNATE_GRASP_RADIUS_PX = 15.0
ALTERNATE_GRASP_SHIFTS = (-2, 2, -5, 5, -10, 10)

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
    area_stats: dict = field(default_factory=dict)
    nearby_tools: list = field(default_factory=list)
    # Legacy field names retained for existing guard/log consumers; V5.4 uses SEG distance.
    bbox_clear: bool = False
    bbox_blockers: list = field(default_factory=list)
    bbox_reason: str = 'not_checked'
    bbox_clearance_px: float | None = None
    return_allowed: bool = False
    return_reason: str = "not_checked"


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
    down = -float(capture_transform(frame, geo)[2,2])
    if abs(down) <= .25:  # current board pose: horizontal optical axis
        return False
    if down < .85:
        raise ValueError('ambiguous wrist capture orientation; refusing legacy fallback')
    return True


def inspect_rgbd(detections, frame, geo, tool_configs, table_z_mm, cfg=AreaSettings(), log=lambda _:None,
                 *, allow_unknown_fallback=True):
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
    validate_capture(T,frame.K,table_z_mm,frame.color.shape,cfg)
    z=base_height_map(frame.depth,frame.K,frame.depth_scale_m,T)
    dets = suppress_near_identical_masks(dets)
    raw_dets = dets
    dets,noise_stats=clean_area_masks(dets,cfg)
    raw_by_clean_id = {id(clean): raw.mask for clean, raw in zip(dets, raw_dets)}
    dets, groups = group_occluded_fragments(dets, cfg)
    relations=analyze_area(dets,cfg)
    for i,rec in relations.area_stats.items():
        if i in groups:
            parts=groups[i]
            raw_area = int(np.count_nonzero(np.logical_or.reduce([raw_by_clean_id[id(d)] for d in parts])))
            rec.update(raw_area_px=raw_area,
                       noise_removed_px=raw_area-rec['area_px'],
                       grouped_fragment_count=len(parts),
                       fragment_areas_px=[int(np.count_nonzero(d.mask)) for d in parts])
        else:
            rec.update(noise_stats[i], grouped_fragment_count=1)
    if diagnostic_directory():
        masks = {id(d): d.mask for d in dets}
        for pair in relations.evidence:
            if not pair['touching']:
                a, b = masks[pair['i']], masks[pair['j']]
                pair['edge_evidence'] = (edge_evidence(a, b, z, cfg.near_px, table_z_mm, cfg),
                                         edge_evidence(b, a, z, cfg.near_px, table_z_mm, cfg))
    pixel_cache = {id(d): np.nonzero(d.mask) for d in dets}
    inner=exclusive_inner_masks(dets,z.shape,cfg.erode_px)
    # BASE surface median is diagnostic only, never used for overlap ordering.
    visible={}; quality={}
    for i,m in inner.items():
        values=z[m & np.isfinite(z) & (z>=table_z_mm+cfg.min_height_mm)]
        visible[i]=float(np.median(values)) if values.size else None
        quality[i]={'samples':int(values.size),'region_pixels':int(m.sum()),
                    'valid_ratio':float(values.size/max(1,int(m.sum())))}
    rejected=refine(dets,frame.color.shape,'robot_view')
    names={id(d):f'{d.class_id}@{i+1}' for i,d in enumerate(dets)}
    results=[]
    clean_depth=np.asarray(frame.depth).copy()
    clean_depth[~np.isfinite(z)|(z<table_z_mm+cfg.min_height_mm)]=0
    frame_for_depth=SimpleNamespace(depth=clean_depth,K=frame.K,
                                    depth_scale_m=frame.depth_scale_m,
                                    capture_posx=frame.capture_posx)
    order={id(d):n for n,d in enumerate(dets)}
    for rank,d in enumerate(sort_area_priority(dets,relations),1):
        i=id(d); state=relations.states[i]
        c=Candidate(d,rank,state.value,[names[j] for j in sorted(relations.blocked_by[i],key=order.get)],visible[i])
        c.instance_id=names[i]
        c.visible_depth_quality=quality[i]
        c.area_stats=relations.area_stats[i]
        c.nearby_tools=[names[j] for j in sorted(relations.nearby[i],key=order.get)]
        c.relation_reason=c.area_stats['reason'] if state==State.UNKNOWN else state.value.lower()
        results.append(c)
        gate = area_gate_reason(c, allow_unknown_fallback=allow_unknown_fallback)
        if gate:
            c.reason = gate
            continue
        if i in rejected: c.reason=rejected[i]; continue
        tool=tool_configs[d.class_id]
        try:
            ax=analyze(d.mask,tool.get('handle_end'),None,class_id=d.class_id,log=log)
            screen = grasp_mask_screen(d, ax.grasp, dets, cfg, pixel_cache=pixel_cache)
            c.grasp_pixel = np.asarray(ax.grasp).tolist()
            c.axis_pixel = np.asarray(ax.axis).tolist()
            c.bbox_clear, blockers, c.bbox_reason, c.bbox_clearance_px = screen
            c.bbox_blockers = [names[j] for j in blockers]
            # Exclude boundaries and ambiguous instance pixels from Depth only.
            # PCA uses the noise-filtered mask. The strict projection/yaw search
            # uses the exclusive inner mask and can choose a shorter valid axis span.
            clean=SimpleNamespace(mask=inner[i],class_id=d.class_id,confidence=d.confidence)
            project=grasp_projector(geo,clean,frame_for_depth,tool,log=log)
            def checked(uv):
                x,y=np.rint(uv).astype(int)
                if not (0<=y<inner[i].shape[0] and 0<=x<inner[i].shape[1] and inner[i][y,x]): raise ValueError('projection point near mask boundary')
                p=project(uv)
                if p[2]<table_z_mm+cfg.min_height_mm: raise ValueError('surface below table')
                if p[2]>table_z_mm+cfg.max_surface_height_mm: raise ValueError('surface above permitted table height')
                return p
            target = None
            if screen[1]:
                for shift in ALTERNATE_GRASP_SHIFTS:
                    try:
                        alternate = analyze(d.mask, tool.get('handle_end'), None,
                                            class_id=d.class_id, target_shift=shift)
                        distance = float(np.linalg.norm(alternate.grasp - ax.grasp))
                        if not 0 < distance <= ALTERNATE_GRASP_RADIUS_PX:
                            continue
                        alternate_screen = grasp_mask_screen(d, alternate.grasp, dets, cfg,
                                                             pixel_cache=pixel_cache)
                        if not alternate_screen[0]:
                            continue
                        target = to_target(clean, alternate, checked, tool.get('grasp_offset_mm'))
                    except ValueError:
                        continue
                    c.grasp_pixel = np.asarray(alternate.grasp).tolist()
                    c.axis_pixel = np.asarray(alternate.axis).tolist()
                    c.bbox_clear, _, c.bbox_reason, c.bbox_clearance_px = alternate_screen
                    c.bbox_blockers = []
                    log(f'  alternate grasp accepted: {shift:+d} handle bins, {distance:.1f}px from default')
                    break
            if target is None:
                target = to_target(clean, ax, checked, tool.get('grasp_offset_mm'))
            c.surface_xyz_mm=list(target.point_mm); c.yaw_deg=float(target.yaw_deg); c.heading_known=bool(target.heading_known); c.grasp_valid=True
        except ValueError as e: c.reason=str(e)
    ordered = rank_area_candidates(results)
    for c in ordered:
        c.return_reason = area_return_reason(c, allow_unknown_fallback=allow_unknown_fallback)
        c.return_allowed = not c.return_reason
    return ordered,relations
