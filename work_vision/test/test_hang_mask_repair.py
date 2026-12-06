import numpy as np
import pytest
from work_vision.hang_mask_repair import repair_mask
from work_vision.hang_geometry import HangMeasurementError

PIN_ARGS=(.1,.3,3)
RING_ARGS=(0,5)

def pin():
    m=np.zeros((100,120),bool); m[10:85,50:61]=True; return m

def test_normal_pin():
    m=pin(); out,uv,mode=repair_mask(m,np.zeros_like(m),'pin',PIN_ARGS)
    assert mode=='NONE' and np.array_equal(out,m) and tuple(uv)==(55,10)

def test_noise():
    m=pin(); m[80,80]=True; old=m.copy()
    out,uv,mode=repair_mask(m,np.zeros_like(m),'pin',PIN_ARGS)
    assert mode=='A' and not out[80,80] and np.array_equal(m,old) and tuple(uv)==(55,10)

def test_noise_at_tip_rejected():
    m=pin(); m[7,55]=True
    with pytest.raises(HangMeasurementError,match='tip'): repair_mask(m,np.zeros_like(m),'pin',PIN_ARGS)

@pytest.mark.parametrize('overlap,expected',[(False,'B'),(True,'C')])
def test_small_internal_gap(overlap,expected):
    m=pin(); m[46,:]=False; other=np.zeros_like(m)
    if overlap: other[46,50:61]=True
    out,uv,mode=repair_mask(m,other,'pin',PIN_ARGS)
    assert mode==expected and tuple(uv)==(55,10) and m[10,55] and not m[46,55] and out[46,55]

def test_large_gap_rejected():
    m=pin(); m[40:48,:]=False
    with pytest.raises(HangMeasurementError): repair_mask(m,np.zeros_like(m),'pin',PIN_ARGS)

def test_covered_tip_rejected():
    m=pin(); other=np.zeros_like(m); other[9:13,53:58]=True
    with pytest.raises(HangMeasurementError,match='tip'): repair_mask(m,other,'pin',PIN_ARGS)

def test_ring_noise_and_hole():
    y,x=np.indices((100,120)); m=(x-40)**2+(y-40)**2<=15**2; m[75,80]=True
    out,uv,mode=repair_mask(m,np.zeros_like(m),'ring',RING_ARGS)
    assert mode=='A' and tuple(uv)==(40,40)
    m[75,80]=False; m[(x-40)**2+(y-40)**2<8**2]=False
    with pytest.raises(HangMeasurementError,match='hole'): repair_mask(m,np.zeros_like(m),'ring',RING_ARGS)

def test_ring_split_rejected():
    y,x=np.indices((100,120)); m=(x-40)**2+(y-40)**2<=15**2; m[:,39:42]=False
    with pytest.raises(HangMeasurementError): repair_mask(m,np.zeros_like(m),'ring',RING_ARGS)

def test_disabled_preserves_strict_geometry():
    m=pin(); m[80,80]=True
    with pytest.raises(HangMeasurementError,match='fragmented'): repair_mask(m,np.zeros_like(m),'pin',PIN_ARGS,enabled=False)


@pytest.mark.parametrize('noise_px', [6, 25])
def test_class_specific_noise_limits(noise_px):
    # Same small detached island: acceptable for large Ring, not Pin.
    # Rectangular synthetic masks, not recorded camera frames.
    ring = np.zeros((480, 640), bool)
    ring[100:260, 200:362] = True
    m = ring.copy(); m[350, 100:100+noise_px] = True
    original = m.copy()
    out, uv, mode = repair_mask(m, np.zeros_like(m), 'ring', RING_ARGS)
    assert mode == 'A' and np.array_equal(out, ring) and np.array_equal(m, original)
    p = np.zeros_like(m); p[20:420, 300:365] = True
    p[350, 100:100+noise_px] = True
    with pytest.raises(HangMeasurementError):
        repair_mask(p, np.zeros_like(p), 'pin', PIN_ARGS)


def test_ring_noise_inside_bbox_outside_opening():
    y, x = np.indices((480, 640))
    major = (x-320)**2 + (y-240)**2 <= 90**2
    m = major.copy()
    m[155, 235:238] = True  # 3 detached pixels inside bbox, outside opening
    original = m.copy()
    out, uv, mode = repair_mask(m, np.zeros_like(m), 'ring', RING_ARGS)
    assert mode == 'A' and tuple(uv) == (320, 240)
    assert np.array_equal(out, major) and np.array_equal(m, original)
    # A detached pixel within the existing 2px opening guard is still rejected.
    m = major.copy(); m[240, 412] = True
    with pytest.raises(HangMeasurementError, match='near estimated ring opening'):
        repair_mask(m, np.zeros_like(m), 'ring', RING_ARGS)


def test_pin_inside_filled_ring_interior():
    # Filled silhouette overlap alone is not proof of material occlusion.
    m = pin()
    other = np.zeros_like(m); other[1:45, 25:90] = True
    # Top corridor reaches y=2: move the Pin lower to keep it away from the rim.
    m = np.zeros_like(m); m[25:85, 50:61] = True
    out, uv, mode = repair_mask(m, other, 'pin', PIN_ARGS)
    assert mode == 'NONE' and tuple(uv) == (55, 25) and np.array_equal(out, m)


def test_pin_ignores_noise_above_tip_but_far_to_the_side():
    m = pin()
    m[5, 90] = True
    out, uv, mode = repair_mask(m, np.zeros_like(m), 'pin', PIN_ARGS)
    assert mode == 'A' and tuple(uv) == (55, 10)
    assert not out[5, 90]


def test_ring_rim_near_but_not_covering_pin_tip_is_accepted():
    m = pin()
    other = np.zeros_like(m)
    other[4:18, 56:76] = True
    out, uv, mode = repair_mask(m, other, 'pin', PIN_ARGS)
    assert mode == 'NONE' and tuple(uv) == (55, 10)
    assert np.array_equal(out, m)
