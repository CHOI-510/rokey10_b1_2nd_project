from types import SimpleNamespace
import numpy as np
import pytest
from work_vision.board import deduplicate, temporal_state, hook_state, board_options, validate_rois

def det(name,score,x):
    mask=np.zeros((100,100),bool); mask[10:50,x:x+20]=True
    return SimpleNamespace(class_id=name,confidence=score,mask=mask)

def test_duplicate():
    a,b=det('cutter',.9,10),det('wrench',.6,11)
    assert deduplicate([b,a]) == [a]

def test_distinct():
    assert len(deduplicate([det('cutter',.9,10),det('wrench',.6,60)]))==2

@pytest.mark.parametrize('history,expected',[
    ([(False,'',0)]*3,(False,'',0)),
    ([(False,'',0)]*2,(True,'',0)),
    ([(True,'cutter',.9),(False,'',0),(False,'',0)],(True,'cutter',.9)),
    ([(True,'cutter',.9),(True,'wrench',.8),(False,'',0)],(True,'',0)),
    ([(True,'cutter',.9),(True,'',0),(False,'',0)],(True,'',0)),
])
def test_temporal(history,expected): assert temporal_state(history)==expected

def test_original():
    a=det('cutter',.9,10)
    assert hook_state([0,0,50,100],[a],'loop')==(True,'cutter',.9)
    assert hook_state([50,0,100,100],[a],'loop')==(False,'',0)

def test_options():
    assert board_options({},.5)==(3,.7,.3,.1,.5)
    with pytest.raises(ValueError): board_options({'min_confidence':.4},.5)

def test_roi():
    validate_rois({'H01':[0,0,100,100]},(100,100,3))
    with pytest.raises(ValueError): validate_rois({'H01':[0,0,101,100]},(100,100,3))
