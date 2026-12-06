"""Central candidate ROI: never crop masks or narrow board-depth exclusion."""
from types import SimpleNamespace
import numpy as np
import pytest
from work_vision.hang_masks import select
from work_vision.hang_geometry import HangMeasurementError
from work_vision.hang_analyzer import analyze_hang
from test_hang_offset import fixture, run

SHAPE = (480, 640)
ROI = (160, 0, 480, 480)


def det(name, x0, y0, x1, y1, conf=.9):
    m = np.zeros(SHAPE, bool)
    m[y0:y1, x0:x1] = True
    return SimpleNamespace(class_id=name, mask=m, confidence=conf)


def test_ring_background_higher_confidence_excluded():
    held = det('ring', 240, 200, 400, 365, .973)
    background = det('ring', 20, 100, 120, 177, .976)
    ds = [background, held]
    assert select(ds, 'ring', SHAPE, 30, .5, 2.) is held
    assert select(ds, 'ring', SHAPE, 30, .5, 2., roi=ROI) is held
    # Once both pass the confidence floor, select the dominant area.
    held.confidence = .85
    assert select(ds, 'ring', SHAPE, 30, .5, 2.) is held
    assert select(ds, 'ring', SHAPE, 30, .5, 2., roi=ROI) is held
    # Similar-sized candidates still require rejection.
    similar = det('ring', 420, 200, 580, 350, .85)
    with pytest.raises(HangMeasurementError, match='ambiguous candidates'):
        select([held, similar], 'ring', SHAPE, 30, .5, 2.)
    held.confidence = .49
    assert select(ds, 'ring', SHAPE, 30, .5, 2.) is background


def test_pin_central_candidate():
    pins = [det('pin', x, 20, x+12, 90) for x in (90, 310, 530)]
    assert select(pins, 'pin', SHAPE, 20, .5, roi=ROI) is pins[1]


def test_mask_crosses_roi_without_crop():
    d = det('ring', 130, 200, 300, 350)
    before = d.mask.copy()
    assert select([d], 'ring', SHAPE, 30, .5, roi=ROI) is d
    np.testing.assert_array_equal(d.mask, before)


def test_no_candidate_never_falls_back():
    with pytest.raises(HangMeasurementError, match='no valid candidate'):
        select([det('pin', 30, 20, 50, 80)], 'pin', SHAPE, 20, .5, roi=ROI)


def test_analyzer_preserves_outside_masks_for_depth(monkeypatch):
    import work_vision.hang_board_depth as bd
    a, depth = fixture()
    a[-1]['selection_roi'] = [15, 0, 105, 100]
    baseline = run(a, depth)
    m = np.zeros(depth.shape, bool); m[20:55, 2:12] = True
    outside = SimpleNamespace(class_id='ring', mask=m, confidence=.99)
    a[0].append(outside)
    depth[m] = 900
    original = bd.measure_board
    seen = []
    def checked(*args, **kwargs):
        seen.extend(args[5])
        return original(*args, **kwargs)
    monkeypatch.setattr(bd, 'measure_board', checked)
    logs = []
    result = analyze_hang(*a, depth=depth, depth_scale_m=.001, log=logs.append)
    assert any(d is outside for d in seen)
    assert result.ring_uv == baseline.ring_uv and result.pin_uv == baseline.pin_uv
    np.testing.assert_allclose(result.pin_mm, baseline.pin_mm)
    assert any('제외' in s and 'ROI' in s for s in logs)


@pytest.mark.parametrize(('name', 'min_area'), [('ring', 30), ('pin', 20)])
def test_boundary_filter_ignores_tiny_detached_pixel(name, min_area):
    item = det(name, 250, 180, 280, 220)
    item.mask[30, 0] = True
    assert select([item], name, SHAPE, min_area, .5, roi=ROI) is item
    assert item.mask[30, 0]


@pytest.mark.parametrize(('name', 'min_area'), [('ring', 30), ('pin', 20)])
def test_boundary_filter_rejects_clipped_main_component(name, min_area):
    item = det(name, 250, 0, 280, 220)
    with pytest.raises(HangMeasurementError, match='no valid candidate'):
        select([item], name, SHAPE, min_area, .5, roi=ROI)
