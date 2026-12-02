import numpy as np
import pytest
from types import SimpleNamespace as NS
from work_vision.detection_refinement import refine
from work_vision.pca_grasp import analyze
from work_vision.data import Detection, AxisResult


def det(cls='Hammer', confidence=.9):
    m=np.zeros((100,240),bool)
    m[45:55,20:220]=True
    m[30:70,180:220]=True
    return Detection(cls,confidence,m)


def test_refine_does_not_mutate_and_deduplicates():
    a,b=det(),det(confidence=.6)
    old=a.mask.copy()
    assert refine([a,b],a.mask.shape)=={id(b):'same-class overlapping mask'}
    np.testing.assert_equal(a.mask,old)
    c=det('Wrench')
    assert len(refine([a,b,c],a.mask.shape))==3


def test_model_and_project_labels_equivalent():
    d=det()
    a=analyze(d.mask,handle_end='narrow',class_id='Hammer')
    b=analyze(d.mask,handle_end='narrow',class_id='hammer')
    np.testing.assert_allclose(a.grasp,b.grasp)
    np.testing.assert_allclose(a.axis,b.axis)


def test_strict_depth_and_local_yaw():
    pytest.importorskip('rclpy')
    from work_vision.geometry import DepthGeometry, HomographyGeometry
    from work_vision.depth_quality import grasp_projector
    from work_vision.geometry_local import to_target
    d=det('hammer')
    ax=analyze(d.mask,handle_end='narrow',class_id=d.class_id)
    # Deliberately different head point: final yaw follows local axis, not head.
    ax=AxisResult(axis=ax.axis,grasp=ax.grasp,handle_end=ax.handle_end,
                  head_point=ax.grasp+np.array([0.,30.]),heading_known=True)
    h=HomographyGeometry(np.eye(3),10.)
    t=to_target(d,ax,grasp_projector(h,d,None,{}))
    np.testing.assert_allclose(t.point_mm[:2],ax.grasp)
    assert t.point_mm[2]==10 and (t.yaw_deg<1 or t.yaw_deg>359)
    with pytest.raises(ValueError,match='grasp_offset_mm'):
        to_target(d,ax,grasp_projector(h,d,None,{}),30)
    frame=NS(capture_posx=[0.]*6,depth=np.full(d.mask.shape,500,np.uint16),
             K=[100.,0,120.,0,100.,50.,0,0,1.],depth_scale_m=.001)
    geo=DepthGeometry(np.eye(4))
    assert grasp_projector(geo,d,frame,{})(ax.grasp)[2]==500
    x,y=np.rint(ax.grasp).astype(int)
    frame.depth[y-5:y+6,x-5:x+6]=0
    with pytest.raises(ValueError,match='insufficient local depth'):
        grasp_projector(geo,d,frame,{})(ax.grasp)
