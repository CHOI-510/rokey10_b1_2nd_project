from types import SimpleNamespace
import numpy as np
import pytest
from work_vision.hand_surface import validate_surface, exclude_tool_masks


def fixture():
    frame = SimpleNamespace(depth=np.full((100,100), 320, dtype=np.uint16),
                            depth_scale_m=.001, K=[400.,0.,50.,0.,400.,50.,0.,0.,1.])
    mask = np.zeros((100,100), dtype=bool)
    mask[20:80,20:80] = True
    transform = np.diag([1.,-1.,-1.,1.]); transform[2,3] = 500.
    return frame, mask, transform


def test_supported_center():
    f,m,t = fixture()
    assert validate_surface(f,m,[50,50],t,100,230) is m


def test_missing_center():
    f,m,t = fixture(); f.depth[38:63,38:63] = 0
    with pytest.raises(ValueError, match='INSUFFICIENT_DEPTH'):
        validate_surface(f,m,[50,50],t,100,230)


def test_nearer_center():
    f,m,t = fixture(); f.depth[46:55,46:55] = 260
    with pytest.raises(ValueError, match='PALM_OCCLUDED'):
        validate_surface(f,m,[50,50],t,100,230)


def test_two_inband_surfaces():
    f,m,t = fixture(); f.depth[38:63,38:50] = 290
    with pytest.raises(ValueError, match='PALM_OCCLUDED'):
        validate_surface(f,m,[50,50],t,100,230)


def test_tool_pixels_excluded_outside_center():
    f,m,t = fixture(); tool = np.zeros_like(m); tool[25:30,25:30] = True
    safe = exclude_tool_masks(m,[50,50],[tool])
    assert not safe[27,27] and safe[50,50]


def test_tool_over_center_rejected():
    f,m,t = fixture(); tool = np.zeros_like(m); tool[48:52,48:52] = True
    with pytest.raises(ValueError, match='PALM_OCCLUDED'):
        exclude_tool_masks(m,[50,50],[tool])


def test_mask_and_depth_support_use_original_disk():
    f,m,t = fixture()
    # 75% mask coverage, 75% of that mask has depth: not 65% of whole disk.
    yy, xx = np.ogrid[:100, :100]
    disk = (xx-50)**2 + (yy-50)**2 <= 12**2
    m[disk & (xx < 46)] = False
    f.depth[disk & (xx > 54)] = 0
    with pytest.raises(ValueError, match='INSUFFICIENT_DEPTH'):
        validate_surface(f,m,[50,50],t,100,230)


def test_near_foreground_below_depth_cutoff_is_occlusion():
    f,m,t = fixture(); f.depth[46:55,46:55] = 225
    with pytest.raises(ValueError, match='PALM_OCCLUDED'):
        validate_surface(f,m,[50,50],t,100,230)
