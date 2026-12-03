"""Synthetic tests; values are fixtures, NOT actual tool calibration."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
import numpy as np
from work_vision.area_overlap import (AreaSettings, analyze_area, measure_area,
    validate_capture, grasp_bbox_check, exclusive_inner_masks)
from work_vision.overlap_analysis import State
from work_vision.pick_priority import guard_area_candidates, sort_area_priority

# Import the offline calibration utility without requiring RealSense/ROS.
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from calibrate_area_reference import build_reference


class AreaTests(unittest.TestCase):
    def setUp(self):
        self.ref={k:{'median_px':1000,'low_px':950,'high_px':1050} for k in ('hammer','wrench','cutter')}
        self.cfg=AreaSettings(reference_areas=self.ref,image_size_wh=(160,160))

    def det(self,cls,x0,y0,x1,y1):
        m=np.zeros((160,160),bool); m[y0:y1,x0:x1]=True
        return NS(mask=m,class_id=cls,confidence=.95)

    def classify(self,*dets): return analyze_area(dets,self.cfg)

    def test_normal_isolated(self):
        a=self.det('hammer',10,10,60,30)
        self.assertEqual(self.classify(a).states[id(a)],State.CLEAR)
        self.assertEqual(measure_area(a,self.cfg)['loss_fraction'],0)

    def test_end_occlusion_without_split(self):
        a=self.det('wrench',10,40,45,60)  # 700px = 30% loss
        b=self.det('hammer',45,30,65,80)
        r=self.classify(a,b)
        self.assertEqual(r.states[id(a)],State.BLOCKED)
        self.assertEqual(r.states[id(b)],State.UPPER)
        self.assertEqual(r.blocked_by[id(a)],{id(b)})
        self.assertAlmostEqual(r.area_stats[id(a)]['loss_fraction'],.3)

    def test_side_occlusion_without_split(self):
        a=self.det('wrench',10,40,60,54)  # 700px
        b=self.det('hammer',10,54,60,74)
        r=self.classify(a,b)
        self.assertEqual(r.states[id(a)],State.BLOCKED)

    def test_fragmentation_not_required(self):
        a=self.det('wrench',10,40,60,60); a.mask[:,30:45]=False
        b=self.det('hammer',30,10,45,77); b.mask[76,44]=False  # exactly 1004px
        r=self.classify(a,b)
        self.assertEqual(r.states[id(a)],State.BLOCKED)
        self.assertEqual(r.states[id(b)],State.UPPER)

    def test_deficit_without_neighbor(self):
        a=self.det('wrench',10,40,45,60)
        self.assertEqual(self.classify(a).states[id(a)],State.UNKNOWN)

    def test_two_possible_blockers(self):
        a=self.det('wrench',50,50,85,70)
        b=self.det('hammer',30,30,50,80); c=self.det('cutter',85,30,105,80)
        r=self.classify(a,b,c)
        self.assertTrue(all(s==State.UNKNOWN for s in r.states.values()))
        self.assertFalse(r.blocked_by[id(a)])

    def test_two_deficits_unresolved(self):
        a=self.det('wrench',10,40,45,60); b=self.det('hammer',45,40,80,60)
        self.assertEqual(set(self.classify(a,b).states.values()),{State.UNKNOWN})

    def test_close_separated_not_adjacent_state(self):
        a=self.det('wrench',10,40,60,60); b=self.det('hammer',63,40,113,60)
        r=self.classify(a,b)
        self.assertEqual(r.nearby[id(a)],{id(b)})
        self.assertEqual(set(r.states.values()),{State.CLEAR})

    def test_normal_touching_unresolved(self):
        a=self.det('wrench',10,40,60,60); b=self.det('hammer',60,40,110,60)
        self.assertEqual(set(self.classify(a,b).states.values()),{State.UNKNOWN})

    def test_large_shared_pixels_unresolved(self):
        a=self.det('wrench',10,40,45,60); b=self.det('hammer',40,40,90,60)
        self.assertEqual(set(self.classify(a,b).states.values()),{State.UNKNOWN})

    def test_clipped_oversize_missing_reference(self):
        for d in (self.det('hammer',0,10,50,30),self.det('hammer',10,10,70,30),self.det('other',10,10,60,30)):
            self.assertEqual(self.classify(d).states[id(d)],State.UNKNOWN)

    def test_between_normal_and_loss_threshold(self):
        a=self.det('wrench',10,40,57,60)  # 940px, 6% loss
        self.assertEqual(measure_area(a,self.cfg)['area_state'],'UNKNOWN')

    def test_invalid_reference_rejected(self):
        with self.assertRaises(ValueError): AreaSettings(reference_areas={'hammer':{'median_px':0,'low_px':0,'high_px':0}})

    def test_bbox_independent_of_grasp_and_state(self):
        a=self.det('wrench',20,30,70,50); b=self.det('hammer',65,45,85,95)
        ok,blockers,_=grasp_bbox_check(a,[35,40],[a,b],self.cfg)
        self.assertTrue(ok); self.assertFalse(blockers)
        ok,blockers,_=grasp_bbox_check(a,[60,40],[a,b],self.cfg)
        self.assertFalse(ok); self.assertEqual(blockers,[id(b)])

    def test_bbox_near_image_border(self):
        a=self.det('wrench',5,30,55,50)
        self.assertFalse(grasp_bbox_check(a,[8,40],[a],self.cfg)[0])

    def test_exclusive_depth_mask(self):
        a=self.det('wrench',10,40,60,60); b=self.det('hammer',55,40,105,60)
        inner=exclusive_inner_masks([a,b],a.mask.shape,1)
        self.assertFalse(inner[id(a)][45,57]); self.assertTrue(inner[id(a)][45,20])

    def test_capture_geometry(self):
        T=np.diag([1.,-1.,-1.,1.]); T[2,3]=379.2
        K=np.array([[600.,0,80],[0,600.,80],[0,0,1]])
        self.assertAlmostEqual(validate_capture(T,K,27.2,(160,160,3),self.cfg),352.)
        T[2,3]+=10
        with self.assertRaises(ValueError): validate_capture(T,K,27.2,(160,160,3),self.cfg)

    def test_wrong_intrinsics(self):
        T=np.diag([1.,-1.,-1.,1.]); T[2,3]=352.
        cfg=AreaSettings(reference_k=[600,600,80,80],image_size_wh=(160,160))
        with self.assertRaises(ValueError): validate_capture(T,[[700,0,80],[0,600,80],[0,0,1]],0,(160,160),cfg)

    def test_guard_and_class_filter(self):
        def c(cls,state,bbox=True,valid=True,heading=True):
            return NS(detection=NS(class_id=cls,confidence=.9),state=state,grasp_valid=valid,
                      area_stats={'loss_fraction':0.,'area_state':'NORMAL'},
                      instance_id=cls,blocked_by=[],reason='',surface_xyz_mm=[1.,2.,3.],
                      yaw_deg=90.,heading_known=heading,bbox_clear=bbox,bbox_blockers=[],bbox_reason='bbox')
        dets=[c('clear','CLEAR'),c('upper','UPPER'),c('unknown','UNKNOWN'),c('blocked','BLOCKED'),
              c('bbox','CLEAR',False),c('depth','CLEAR',valid=False),c('heading','CLEAR',heading=False)]
        got,failed=guard_area_candidates(dets)
        self.assertEqual([d.instance_id for d in got],['clear','upper']); self.assertEqual(len(failed),5)
        self.assertEqual([d.instance_id for d in guard_area_candidates(dets,['upper'])[0]], ['upper'])

    def test_area_priority(self):
        a=self.det('wrench',10,40,45,60); b=self.det('hammer',45,30,65,80); c=self.det('cutter',100,30,120,80)
        r=self.classify(a,b,c)
        self.assertEqual([d.class_id for d in sort_area_priority([a,b,c],r)],['cutter','hammer','wrench'])

    def test_calibration_from_single_tool_npz(self):
        T=np.diag([1.,-1.,-1.,1.]); T[2,3]=352.
        K=np.array([[600.,0,80],[0,600.,80],[0,0,1]])
        a=self.det('hammer',10,40,60,60)
        with tempfile.TemporaryDirectory() as temp:
            paths=[]
            for i in range(3):
                p=Path(temp)/f'{i}.npz'; paths.append(p)
                np.savez_compressed(p,masks=np.array([a.mask]),class_ids=['hammer'],confidences=[.95],K=K,T_reference_cam=T)
                p.with_suffix('.json').write_text(json.dumps({'algorithm_version':'V5-area-first','table_z_mm':0}))
            refs,k=build_reference(paths,self.cfg,['hammer'],3)
            self.assertEqual(refs['hammer']['median_px'],1000); self.assertEqual(k,[600,600,80,80])
            with self.assertRaises(ValueError): build_reference(paths,self.cfg,['hammer','wrench'],3)
            np.savez_compressed(paths[0],masks=np.array([a.mask,a.mask]),class_ids=['hammer','hammer'],confidences=[.95,.95],K=K,T_reference_cam=T)
            with self.assertRaises(ValueError): build_reference(paths,self.cfg,['hammer'],3)

if __name__=='__main__': unittest.main()
