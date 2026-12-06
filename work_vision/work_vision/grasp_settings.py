"""Vision-only tuning; no ROS parameters or shared config changes.
All pixel thresholds refer to the input image (normally 640x480).
"""
from dataclasses import dataclass
from types import MappingProxyType

@dataclass(frozen=True)
class ToolRule:
    width_fraction: float
    grasp_fraction: float
    end_ratio: float = 1.25

RULES = MappingProxyType({
    'Hammer': ToolRule(.55, .65),
    'Wrench': ToolRule(.70, .50, end_ratio=1.20),  # trial: distinguish wide handle from head
    'Screwdriver': ToolRule(.72, .50),
    'Cutter': ToolRule(.72, .65),
})
BINS = 100
MIN_AREA = 50
GLOBAL_MIN_RATIO = 2.0
END_BINS = 35
END_PERCENTILE = 85
PEAK_PERCENTILE = 98
MIN_HANDLE_BINS = 15
MAX_HEAD_END = 70
FIT_HALF_BINS = 10
FIT_MARGIN_BINS = 3
LOCAL_MIN_SUPPORT = 5
LOCAL_MIN_SPAN_PX = 5.0
LOCAL_MIN_RATIO = 4.0
LOCAL_MAX_RMS_PX = 2.0
MIN_COMPONENT_FRACTION = .88
DUPLICATE_IOU = .65
# Optional per-camera grasp ROI in native image pixels, x1/y1 exclusive.
# Keep disabled until actual camera geometry is measured; no inference crop.
GRASP_ROIS = MappingProxyType({})
# Optional Cutter shape rejection; reuses existing profile, no extra PCA.
# Disabled until validated: a broad handle is expected for Cutter.
CUTTER_SHAPE_CHECK = False
CUTTER_MAX_END_MIDDLE_RATIO = 1.7
DEPTH_RADII_PX = (3, 5)
DEPTH_MIN_SAMPLES = 5
DEPTH_MAX_P90_P10_MM = 9.0
YAW_STEPS_PX = (10., 5., 3., 2.)

