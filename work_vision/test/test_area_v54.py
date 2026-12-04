import unittest
from types import SimpleNamespace as NS
import numpy as np
from work_vision.area_overlap import AreaSettings, analyze_area, grasp_mask_screen
from work_vision.overlap_analysis import State
from work_vision.pick_priority import area_return_reason

class V54Tests(unittest.TestCase):
    def setUp(self):
        self.cfg=AreaSettings(image_size_wh=(160,160),reference_areas={k:dict(median_px=1000,low_px=950,high_px=1050) for k in ('a','b','c')})
    def det(self,k,x,y,w,h):
        m=np.zeros((160,160),bool); m[y:y+h,x:x+w]=True
        return NS(class_id=k,mask=m,confidence=.9)
    def test_relaxed_upper(self):
        a=self.det('a',30,30,40,20); b=self.det('b',70,30,55,20)
        r=analyze_area([a,b],self.cfg)
        self.assertEqual(r.states[id(a)],State.BLOCKED); self.assertEqual(r.states[id(b)],State.UPPER)
        self.assertTrue(r.area_stats[id(b)]['upper_area_relaxed'])
        c=NS(state='UPPER',area_stats=r.area_stats[id(b)],grasp_valid=True,heading_known=True,bbox_clear=True,surface_xyz_mm=[1,2,3],yaw_deg=0,detection=b)
        self.assertEqual(area_return_reason(c),'')
    def test_isolated_oversize(self):
        b=self.det('b',70,30,55,20); self.assertEqual(analyze_area([b],self.cfg).states[id(b)],State.UNKNOWN)
    def test_above_limit(self):
        a=self.det('a',30,30,40,20); b=self.det('b',70,30,61,20)
        self.assertEqual(analyze_area([a,b],self.cfg).states[id(b)],State.UNKNOWN)
    def test_near_not_touch(self):
        a=self.det('a',30,30,40,20); b=self.det('b',72,30,55,20)
        self.assertEqual(analyze_area([a,b],self.cfg).states[id(b)],State.UNKNOWN)
    def test_mask_not_box(self):
        a=self.det('a',80,80,10,10); b=self.det('b',30,30,10,10); b.mask[110:120,110:120]=True
        ok,_,_,dist=grasp_mask_screen(a,[80,80],[a,b],self.cfg)
        self.assertTrue(ok); self.assertGreater(dist,20)
    def test_mask_margin(self):
        a=self.det('a',80,80,10,10); b=self.det('b',100,80,10,10)
        self.assertFalse(grasp_mask_screen(a,[80,80],[a,b],self.cfg)[0])
    def test_border(self):
        a=self.det('a',10,10,10,10); self.assertFalse(grasp_mask_screen(a,[10,10],[a],self.cfg)[0])
    def test_no_other(self):
        a=self.det('a',80,80,10,10); self.assertEqual(grasp_mask_screen(a,[80,80],[a],self.cfg),(True,[],'outside_other_mask_margin',None))
