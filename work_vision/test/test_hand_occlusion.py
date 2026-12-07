"""Regression tests on aligned synthetic RGB-D; no ROS or hardware required."""
from types import SimpleNamespace as NS

import numpy as np
import pytest

from work_vision.hand_depth import palm_xyz
from work_vision.hand_occlusion import detect_occluders, visible_palm_xyz, ModelUnavailable, ModelInferenceError
from work_vision.hand_debug import depth_diagnostics, FailureCapture, overlay_diagnostics


def fixture():
    palm = np.zeros((200, 200), bool)
    palm[40:160,40:160] = True
    depth = np.full(palm.shape, 473, np.uint16)
    depth[palm] = 320
    frame = NS(color=np.zeros((*palm.shape, 3), np.uint8), depth=depth, depth_scale_m=.001,
               K=[400.,0.,100.,0.,400.,100.,0.,0.,1.])
    transform = np.diag([1.,-1.,-1.,1.]); transform[2,3] = 500.
    return frame, palm, transform


def region(palm, ys, xs):
    mask = np.zeros_like(palm); mask[ys, xs] = True
    return mask


def detect(frame, tool=(), ring=()):
    seen = []
    def model(dets):
        return NS(ready=True, run=lambda image: seen.append(image) or dets)
    node = NS(tool_det=model(tool), hang_det=model(ring))
    debug = {}
    blocked = detect_occluders(node, frame, debug)
    assert len(seen) == 2 and all(image is frame.color for image in seen)
    return blocked, debug


LANDMARKS = [[100.,144.], [56.,100.], [75.,60.], [125.,60.], [144.,136.]]


def measure(f, p, t, blocked, debug, allow_alternate=False, landmarks=LANDMARKS):
    return visible_palm_xyz(f,p,[100.,100.],[0.,0.],t,100.,230.,blocked,debug,
                            landmarks=landmarks, allow_alternate=allow_alternate)


def test_clear_palm():
    f,p,t = fixture(); blocked,d = detect(f)
    np.testing.assert_allclose(measure(f,p,t,blocked,d), [0.,0.,180.])


@pytest.mark.parametrize('kind', ['tool','ring'])
def test_known_peripheral_occluder_excluded_before_old_foreground_guard(kind):
    f,p,t = fixture(); obstacle = region(p,slice(92,107),slice(115,128))
    f.depth[obstacle] = 225
    with pytest.raises(ValueError, match='obscured'):
        palm_xyz(f,[0.,0.],t,100.,230.,palm_masks=[p])
    det = NS(mask=obstacle,class_id='ring' if kind=='ring' else 'hammer')
    blocked,d = detect(f, [det] if kind=='tool' else [], [det] if kind=='ring' else [])
    point = measure(f,p,t,blocked,d)
    assert point[2] == pytest.approx(180.)
    assert not np.any(d['clean'] & blocked)


@pytest.mark.parametrize('kind', ['tool','ring'])
def test_known_central_occlusion_not_allowed(kind):
    f,p,t = fixture(); obstacle = region(p,slice(96,105),slice(96,105)); f.depth[obstacle] = 225
    det = NS(mask=obstacle,class_id='ring' if kind=='ring' else 'hammer')
    blocked,d = detect(f,[det] if kind=='tool' else [],[det] if kind=='ring' else [])
    with pytest.raises(ValueError, match='PALM_OCCLUDED'):
        measure(f,p,t,blocked,d)


def test_ring_hole_preserved_and_pin_not_excluded():
    f,p,t = fixture(); yy,xx = np.ogrid[:200,:200]
    rim = ((xx-100)**2+(yy-100)**2 >= 22**2) & ((xx-100)**2+(yy-100)**2 <= 25**2)
    pin = region(p,slice(95,105),slice(95,105))
    blocked,d = detect(f,ring=[NS(mask=rim,class_id='ring'), NS(mask=pin,class_id='pin')])
    assert not blocked[100,100] and blocked[100,124]
    assert not d['ring'][100,100]


def test_missed_ring_keeps_unknown_foreground_guard():
    f,p,t = fixture(); f.depth[92:107,115:128] = 225
    blocked,d = detect(f)
    with pytest.raises(ValueError, match='obscured'):
        measure(f,p,t,blocked,d)


def test_missed_central_ring_keeps_central_foreground_guard():
    f,p,t = fixture(); f.depth[96:105,96:105] = 225
    blocked,d = detect(f)
    with pytest.raises(ValueError, match='nearer surface'):
        measure(f,p,t,blocked,d)


def test_missing_depth_never_invented():
    f,p,t = fixture(); f.depth[p] = 0; blocked,d = detect(f)
    with pytest.raises(ValueError, match='INSUFFICIENT_DEPTH'):
        measure(f,p,t,blocked,d)


def test_no_supported_palm_when_only_tool_depth_remains():
    f,p,t = fixture(); f.depth[p] = 225; blocked,d = detect(f)
    with pytest.raises(ValueError, match='PALM_OCCLUDED'):
        measure(f,p,t,blocked,d)


def test_model_unavailable_fails_closed():
    f,p,t = fixture(); node = NS(tool_det=NS(ready=True,run=lambda _:[]),hang_det=NS(ready=False))
    with pytest.raises(ModelUnavailable,match='hang_det'):
        detect_occluders(node,f,{})


def test_inference_error_fails_closed():
    f,p,t = fixture()
    def fail(_):
        raise RuntimeError('model failure')
    node = NS(tool_det=NS(ready=True,run=lambda _:[]),hang_det=NS(ready=True,run=fail))
    with pytest.raises(ModelInferenceError,match='hang_det'):
        detect_occluders(node,f,{})


def test_bad_ring_mask_fails_closed():
    f,p,t = fixture()
    with pytest.raises(ValueError,match='invalid tool/ring'):
        detect(f,ring=[NS(mask=np.zeros((3,3),bool),class_id='ring')])


def test_diagnostics_and_bounded_raw_capture(tmp_path, monkeypatch):
    f,p,t = fixture(); f.depth[96:105,96:105] = 0; blocked,d = detect(f)
    summary = depth_diagnostics(f,p,[100.,100.],t,100.,230.,d)
    assert 'missing=81' in summary and 'ring=0.0%' in summary
    overlay = overlay_diagnostics(f.color,d)
    assert overlay.shape == f.color.shape and overlay.any() and not f.color.any()
    monkeypatch.setenv('WORK_HAND_DEBUG_DIR',str(tmp_path))
    capture = FailureCapture()
    args = (f,p,[100.,100.],[0.]*6,[0.]*2,t,[100.,230.],'test failure',d)
    capture.save(*args); capture.save(*args)
    files = list(tmp_path.rglob('*.npz'))
    assert len(files)==1
    with np.load(files[0],allow_pickle=False) as data:
        np.testing.assert_array_equal(data['depth'],f.depth)
        assert str(data['reason'])=='test failure'


def filled_ring(p, radius=35, thickness=5):
    yy, xx = np.ogrid[:p.shape[0], :p.shape[1]]
    rr = (xx-100)**2+(yy-100)**2
    return rr <= radius**2, (rr <= radius**2) & (rr >= (radius-thickness)**2)


def test_filled_ring_recovers_real_hole_only():
    f,p,t=fixture(); roi,rim=filled_ring(p); f.depth[rim]=225
    blocked,d=detect(f,ring=[NS(mask=roi,class_id='ring')])
    assert blocked[100,100]  # original YOLO is filled
    np.testing.assert_allclose(measure(f,p,t,blocked,d),[0.,0.,180.])
    assert d['ring_recovered'][100,100] and not d['clean'][100,134]
    assert d['candidate_id']==0


def test_filled_ring_does_not_recover_without_distinct_foreground():
    f,p,t=fixture(); roi,_=filled_ring(p)
    blocked,d=detect(f,ring=[NS(mask=roi,class_id='ring')])
    with pytest.raises(ValueError,match='PALM_OCCLUDED'):
        measure(f,p,t,blocked,d,True)
    assert not d['ring_recovered'].any()


def test_filled_ring_missing_hole_depth_is_not_recovered():
    f,p,t=fixture(); roi,rim=filled_ring(p); f.depth[rim]=225; f.depth[roi & ~rim]=0
    blocked,d=detect(f,ring=[NS(mask=roi,class_id='ring')])
    with pytest.raises(ValueError):
        measure(f,p,t,blocked,d,True)
    assert not d['ring_recovered'].any()


def test_tool_mask_wins_over_ring_hole():
    f,p,t=fixture(); roi,rim=filled_ring(p); f.depth[rim]=225
    tool=region(p,slice(90,111),slice(90,111))
    blocked,d=detect(f,[NS(mask=tool,class_id='hammer')],[NS(mask=roi,class_id='ring')])
    with pytest.raises(ValueError):
        measure(f,p,t,blocked,d,True)
    assert not d['ring_recovered'][100,100] and not d['clean'][100,100]


def test_alternate_observed_but_diagnostic_default():
    f,p,t=fixture(); f.depth[100,100]=0
    blocked,d=detect(f)
    with pytest.raises(ValueError,match='diagnostic only'):
        measure(f,p,t,blocked,d)
    assert d['candidate_id']>0 and len(d['alternate_xyz'])==3
    assert np.count_nonzero(d['candidate_valid'])>=2


def test_alternate_opt_in_uses_real_nearby_point():
    f,p,t=fixture(); f.depth[100,100]=0
    blocked,d=detect(f)
    point=measure(f,p,t,blocked,d,True)
    assert point[2]==pytest.approx(180.) and d['candidate_id']>0
    assert np.linalg.norm(d['selected_uv']-[100,100])<=25.
    u,v=np.rint(d['selected_uv']).astype(int)
    assert f.depth[v,u]==320


def test_unknown_central_foreground_cannot_be_bypassed():
    f,p,t=fixture(); f.depth[96:105,96:105]=225
    blocked,d=detect(f)
    with pytest.raises(ValueError,match='unknown nearer surface'):
        measure(f,p,t,blocked,d,True)


def test_invalid_landmarks_rejected():
    f,p,t=fixture(); blocked,d=detect(f)
    with pytest.raises(ValueError,match='landmark center mismatch'):
        measure(f,p,t,blocked,d,True,[[90,90]]*5)


def test_one_alternate_is_not_enough(monkeypatch):
    from work_vision import hand_occlusion as occlusion
    f,p,t=fixture(); f.depth[100,100]=0
    original=occlusion.validate_surface
    def only_one(frame, mask, center, *args):
        if not np.allclose(center,[100.,122.]):
            raise ValueError('test blocked candidate')
        return original(frame,mask,center,*args)
    monkeypatch.setattr(occlusion,'validate_surface',only_one)
    blocked,d=detect(f)
    with pytest.raises(ValueError,match='no two consistent'):
        measure(f,p,t,blocked,d,True)
    assert np.count_nonzero(d['candidate_valid'])==1
