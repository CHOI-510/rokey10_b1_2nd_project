"""Hang v4: common TCP ring plane; dynamic board depth, no manual ROIs."""
CONFIG = dict(
    validated=False, rectified_rgb=False, image_size_wh=[640,480],
    min_confidence=.5, min_ray_plane_cos=.1,
    ring_plane_tcp=dict(point_mm=[0.,0.,0.], normal=[1.,0.,0.]),
    ring=dict(min_area_px=30, area_dominance_ratio=2.,
              edge_margin_px=0, min_opening_radius_px=5),
    pin=dict(min_area_px=20, top_fraction=.1,
             row_support_fraction=.3, min_consecutive_rows=3, protrusion_mm=100.),
    board=dict(normal_base=[1.,0.,0.], bbox_margin_px=60, stride_px=4,
               mask_margin_px=5, histogram_bin_mm=5., min_samples=30,
               min_valid_ratio=.30, max_spread_mm=8., min_span_px=20,
               min_plane_ratio=.50),
)
