"""ROS/장비 없는 합성 데이터. 실제 오차 보증 아님."""
from types import SimpleNamespace
import numpy as np
import pytest
import cv2
from work_vision.hang_v5_analyzer import analyze_hang, stabilize, HangResult
from work_vision.hang_v5_geometry import HangCalibrationError, HangMeasurementError, optical_rays
from work_vision.hang_v5_ring_depth import RingDepthError
from work_vision.hang_v5_board_depth import BoardDepthError
from work_vision.hang_v5_masks import ring_center, pin_tip


def fixture():
    shape=(480,640); y,x=np.indices(shape)
    ring=(x-205)**2+(y-200)**2<=45**2
    pin=(x>=310)&(x<=329)&(y>=130)&(y<=180)
    tool=(x>=177)&(x<=233)&(y>=247)&(y<=400)
    det=lambda cls,m: SimpleNamespace(class_id=cls,mask=m,confidence=.9)
    z=np.full(shape,500.); z[tool]=260.; z[ring]=0; z[pin]=0
    return dict(detections=[det('ring',ring),det('pin',pin)],tool_detections=[det('hammer',tool)],image_shape=shape,
                K=[600,0,320,0,600,240,0,0,1],D=[],distortion_model='plumb_bob',T_base_tcp=np.eye(4),T_tcp_cam=np.eye(4),
                tools={'hammer':{'thickness_mm':20}},depth_mm=z,expected_tool='hammer')


def test_nominal():
    r=analyze_hang(**fixture())
    assert r.ring_uv==(205,200)
    np.testing.assert_allclose(r.ring_mm,[-115*270/600,-40*270/600,270],atol=1e-7)
    np.testing.assert_allclose(r.pin_mm,[-.5*400/600,-110*400/600,400],atol=1e-7)


def test_base_transform():
    a=fixture(); a['T_base_tcp'][:3,3]=[5,10,15]
    r=analyze_hang(**a); q=analyze_hang(**fixture())
    np.testing.assert_allclose(r.ring_mm,np.array(q.ring_mm)+[5,10,15]); np.testing.assert_allclose(r.pin_mm,np.array(q.pin_mm)+[5,10,15])


def test_thickness():
    a=fixture(); a['tools']['hammer']['thickness_mm']=40
    assert analyze_hang(**a).ring_mm[2]==pytest.approx(280)


@pytest.mark.parametrize('value',[None,0,-1,float('nan')])
def test_invalid_thickness(value):
    a=fixture(); a['tools']['hammer']['thickness_mm']=value
    with pytest.raises(HangCalibrationError): analyze_hang(**a)


def test_missing_depth():
    a=fixture(); a['depth_mm']=None
    with pytest.raises(RingDepthError): analyze_hang(**a)


def test_missing_board():
    a=fixture(); a['depth_mm'][a['depth_mm']==500]=0
    with pytest.raises(BoardDepthError): analyze_hang(**a)


def test_wrong_tool():
    a=fixture(); a['expected_tool']='wrench'
    with pytest.raises(HangMeasurementError,match='assigned'): analyze_hang(**a)


def test_missing_tool():
    a=fixture(); a['tool_detections']=[]
    with pytest.raises(HangMeasurementError,match='adjacent'): analyze_hang(**a)


def test_ambiguous_tool():
    a=fixture(); a['tool_detections']*=2
    with pytest.raises(HangMeasurementError,match='ambiguous'): analyze_hang(**a)


@pytest.mark.parametrize('cls',['ring','pin'])
def test_missing_hang(cls):
    a=fixture(); a['detections']=[d for d in a['detections'] if d.class_id!=cls]
    with pytest.raises(HangMeasurementError): analyze_hang(**a)


def test_ambiguous_pin():
    a=fixture(); a['detections'].append(a['detections'][1])
    with pytest.raises(HangMeasurementError,match='ambiguous'): analyze_hang(**a)


def test_missing_distortion():
    a=fixture(); a['D']=None
    with pytest.raises(HangCalibrationError,match='CameraInfo.D'): analyze_hang(**a)


def test_distorted_ray():
    K=np.array([[600.,0,320],[0,600,240],[0,0,1]])
    D=np.array([.12,-.05,.001,.002,0.])
    point=np.array([[.2,-.1,1.]])
    uv,_=cv2.projectPoints(point,np.zeros(3),np.zeros(3),K,D)
    np.testing.assert_allclose(optical_rays(uv,K,D,'plumb_bob'),point,atol=1e-6)


def test_tilted_board():
    a=fixture(); y,x=np.indices(a['image_shape']); n=np.array([.2,0,-np.sqrt(.96)])
    valid=a['depth_mm']==500
    z=(n@np.array([0,0,500]))/(n[0]*(x-320)/600+n[2]); a['depth_mm'][valid]=z[valid]
    r=analyze_hang(**a); ray=np.array([-.5/600,-110/600,1])
    np.testing.assert_allclose(r.pin_mm,ray*((n@np.array([0,0,500])+100)/(n@ray)),atol=.1)


def test_bad_tool_depth():
    a=fixture(); a['depth_mm'][a['tool_detections'][0].mask]=0
    with pytest.raises(RingDepthError): analyze_hang(**a)


def test_board_outliers():
    a=fixture(); a['depth_mm'][100:130,100:150]=700
    assert analyze_hang(**a).pin_mm[2]==pytest.approx(400,abs=.1)


def test_stability():
    r=analyze_hang(**fixture())
    assert stabilize([r,r,r],3,5).pin_mm==r.pin_mm
    with pytest.raises(HangMeasurementError): stabilize([r,r],3,5)
    q=HangResult(r.ring_mm,[*r.pin_mm[:2],450],r.confidence,r.ring_uv,r.pin_uv)
    with pytest.raises(HangMeasurementError): stabilize([r,r,q],3,5)


def test_ring_fragment():
    m=np.zeros((100,100),bool); m[5:20,5:20]=True; m[40:60,40:60]=True
    with pytest.raises(HangMeasurementError): ring_center(m,1,2)


def test_pin_spike():
    m=np.zeros((100,100),bool); m[20:50,20:40]=True; m[5:20,30]=True
    assert tuple(pin_tip(m,.1,.35,3))==(29.5,20.)


def test_unknown_distortion_model():
    with pytest.raises(HangCalibrationError): optical_rays([[0,0]],np.eye(3),[.1], 'unknown')


def test_ring_plane_tilt():
    a=fixture(); y,x=np.indices(a['image_shape']); n=np.array([.25,0,-np.sqrt(.9375)])
    m=a['tool_detections'][0].mask
    z=(n@np.array([0,0,260]))/(n[0]*(x-320)/600+n[2]); a['depth_mm'][m]=z[m]
    r=analyze_hang(**a); ray=np.array([-115/600,-40/600,1.])
    np.testing.assert_allclose(r.ring_mm,ray*((n@np.array([0,0,260])-10)/(n@ray)),atol=.1)
