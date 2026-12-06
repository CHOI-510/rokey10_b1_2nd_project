from copy import deepcopy
from types import SimpleNamespace
import numpy as np
import pytest
from work_vision.hang_analyzer import analyze_hang
from work_vision.hang_settings import CONFIG
from work_vision.hang_geometry import HangCalibrationError, HangMeasurementError
from work_vision.hang_board_depth import BoardDepthError
from work_vision.hang_masks import ring_center, pin_tip


def fixture():
    shape=(100,120); y,x=np.indices(shape)
    ring=(x-30)**2+(y-40)**2<=12**2
    pin=((x>=79)&(x<=85)&(y>=20)&(y<=45))|((x>=79)&(x<=98)&(y>=39)&(y<=45))
    ds=[SimpleNamespace(class_id=c,mask=m,confidence=.9) for c,m in [('ring',ring),('pin',pin)]]
    c=deepcopy(CONFIG); c.update(validated=True,rectified_rgb=True,image_size_wh=[120,100],ring_plane_tcp=dict(point_mm=[0,0,100],normal=[0,0,1]))
    c['ring'].update(edge_margin_px=0)
    c['pin'].update(row_support_fraction=.2)
    c['board'].update(normal_base=[0,0,1])
    K=np.array([[100,0,60],[0,100,50],[0,0,1]],float)
    return [ds,shape,K,np.eye(4),np.eye(4),'H01',c], np.full(shape,400,dtype=np.uint16)

def run(args,d): return analyze_hang(*args,depth=d,depth_scale_m=.001)

def test_coordinates():
    a,d=fixture(); r=run(a,d)
    np.testing.assert_allclose(r.ring_mm,[-30,-10,100]); np.testing.assert_allclose(r.pin_mm,[66,-90,300])
    assert r.ring_uv==(30,40) and r.pin_uv==(82,20)

def test_board_distance_changes():
    a,d=fixture(); d[:]=500; r=run(a,d)
    np.testing.assert_allclose(r.pin_mm,[88,-120,400])

def test_camera_tilt():
    a,d=fixture(); t=np.deg2rad(20); R=np.array([[np.cos(t),0,np.sin(t)],[0,1,0],[-np.sin(t),0,np.cos(t)]])
    a[3][:3,:3]=R; y,x=np.indices(d.shape); rays=np.stack([(x-60)/100,(y-50)/100,np.ones_like(x)],axis=0)
    d=np.rint(400/(R[2]@rays.reshape(3,-1))).reshape(d.shape).astype(np.uint16)
    r=run(a,d); assert abs(r.pin_mm[2]-300)<.5

def test_hook_independent():
    a,d=fixture(); a[5]='H04'; assert run(a,d).pin_mm==run(fixture()[0],d).pin_mm

@pytest.mark.parametrize('kind',['zero','mixed','sparse'])
def test_invalid_depth(kind):
    a,d=fixture()
    if kind=='zero': d[:]=0
    elif kind=='mixed':
        a[-1]['board']['min_plane_ratio']=.9; d[:,60:]=600
    else: d[:]=0; d[60:64,::4]=400
    with pytest.raises(BoardDepthError): run(a,d)

def test_mask_exclusion():
    a,d=fixture()
    for det in a[0]: d[det.mask]=900
    assert abs(run(a,d).pin_mm[2]-300)<1e-6

@pytest.mark.parametrize('cls',['pin','ring'])
def test_missing(cls):
    a,d=fixture(); a[0]=[o for o in a[0] if o.class_id!=cls]
    with pytest.raises(HangMeasurementError): run(a,d)

@pytest.mark.parametrize('index',[0,1])
def test_ambiguous(index):
    a,d=fixture(); a[0].append(a[0][index])
    with pytest.raises(HangMeasurementError): run(a,d)

def test_unvalidated():
    a,d=fixture(); a[-1]['validated']=False
    with pytest.raises(HangCalibrationError): run(a,d)

def test_missing_ring_plane():
    a,d=fixture(); a[-1]['ring_plane_tcp']['point_mm']=None
    with pytest.raises(HangCalibrationError): run(a,d)

def test_ring_hole():
    y,x=np.indices((50,50)); r=(x-25)**2+(y-25)**2
    with pytest.raises(HangMeasurementError): ring_center((r<=100)&(r>=25),2,3)

def test_pin_spike():
    m=np.zeros((50,50),bool); m[10:40,15:25]=True; m[4:10,19]=True
    u,v=pin_tip(m,.1,.3,3); assert v==10 and m[int(v),int(u)]

def test_wrong_normal():
    a,d=fixture(); a[-1]['board']['normal_base']=[0,0,-1]
    with pytest.raises(HangCalibrationError): run(a,d)

def test_default_tcp_plane():
    a,d=fixture(); a[-1]['ring_plane_tcp']=deepcopy(CONFIG['ring_plane_tcp'])
    a[4][0,3]=30
    r=run(a,d)
    np.testing.assert_allclose(r.ring_mm,[0,-10,100])


def test_no_distance_limits():
    a,d=fixture(); d[:]=2000
    assert run(a,d).pin_mm[2]==1900


def test_dominant_plane_with_foreground():
    a,d=fixture(); d[10:30,30:60]=200
    assert run(a,d).pin_mm[2]==300


def test_nearest_pin():
    a,d=fixture(); m=np.zeros(d.shape,bool); m[20:40,5:10]=True
    a[0].append(SimpleNamespace(class_id='pin',mask=m,confidence=.99))
    assert run(a,d).pin_uv==(82,20)


def test_ring_intersection_behind_camera():
    a,d=fixture(); a[-1]['ring_plane_tcp']=deepcopy(CONFIG['ring_plane_tcp'])
    a[4][0,3]=-30
    with pytest.raises(HangMeasurementError): run(a,d)


def test_behind_camera():
    from work_vision.hang_geometry import project_plane
    with pytest.raises(HangMeasurementError):
        project_plane((60,50),fixture()[0][2],np.eye(4),np.array([0,0,-10]),np.array([0,0,1]),.1)


def test_parallel_ray():
    from work_vision.hang_geometry import project_plane
    with pytest.raises(HangMeasurementError, match='parallel'):
        project_plane((60,50),fixture()[0][2],np.eye(4),np.array([30,0,0]),np.array([1,0,0]),.1)


class _Cfg:
    def __init__(self, hang): self.hang = hang
    def load(self, name): return {'hang': self.hang} if name == 'cameras' else {}


def test_yaml_overrides_defaults_and_ready_flag():
    from work_vision.hang_settings import hang_config, hang_ready
    assert hang_config(None) == CONFIG and not hang_ready(None)
    c = hang_config(_Cfg({'pin': {'protrusion_mm': 80.0}, 'ring': None}))
    assert c['pin']['protrusion_mm'] == 80.0 and c['pin']['top_fraction'] == CONFIG['pin']['top_fraction']
    assert CONFIG['pin']['protrusion_mm'] == 100.0                      # 기본값은 바뀌지 않음
    assert not hang_ready(_Cfg({'validated': True}))
    assert hang_ready(_Cfg({'validated': True, 'rectified_rgb': True}))


def test_target_hook_wins_over_nearer_image_center():
    a, d = fixture()
    decoy = np.zeros_like(d, dtype=bool)
    decoy[42:62, 56:65] = True
    a[0].append(SimpleNamespace(class_id='pin', mask=decoy, confidence=.99))
    assert run(a, d).pin_uv == (60, 42)
    result = analyze_hang(*a, depth=d, depth_scale_m=.001,
                          hook_mm=[66, -90, 300], pin_match_mm=60)
    assert result.pin_uv == (82, 20)


def test_two_plausible_hook_candidates_are_rejected():
    a, d = fixture()
    a[0].append(a[0][1])
    with pytest.raises(HangMeasurementError, match='ambiguous requested hook'):
        analyze_hang(*a, depth=d, depth_scale_m=.001,
                     hook_mm=[66, -90, 300], pin_match_mm=60)


def test_invalid_competing_ring_does_not_block_valid_ring():
    a, d = fixture()
    y, x = np.indices(d.shape)
    r = (x - 65)**2 + (y - 62)**2
    invalid = (r <= 12**2) & (r >= 4**2)
    a[0].append(SimpleNamespace(class_id='ring', mask=invalid, confidence=.99))
    assert run(a, d).ring_uv == (30, 40)


def test_board_reference_enforces_calibrated_tolerance():
    a, d = fixture()
    a[-1]['board']['reference_tolerance_mm'] = 8
    with pytest.raises(BoardDepthError, match='outside calibrated reference'):
        analyze_hang(*a, depth=d, depth_scale_m=.001,
                     hook_mm=[66, -90, 325], pin_match_mm=60)


def test_pin_tip_survives_an_isolated_wide_row():
    mask = np.zeros((80, 100), dtype=bool)
    mask[8:55, 45:50] = True
    mask[50, 33:60] = True
    assert pin_tip(mask, .1, .3, 3)[1] == 8


def test_ring_plateau_uses_centered_peak():
    mask = np.zeros((90, 100), dtype=bool)
    mask[20:41, 24:65] = True
    assert tuple(ring_center(mask, 0, 5)) == (44, 30)
