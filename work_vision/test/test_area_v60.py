"""Synthetic regression for area-only fragment normalization (no robot)."""
import unittest
from types import SimpleNamespace as NS
import numpy as np
from work_vision.area_overlap import (AreaSettings, group_occluded_fragments,
    analyze_area, measure_area, grasp_mask_screen)
from work_vision.overlap_analysis import State
from work_vision.pick_priority import area_gate_reason, area_return_reason


class AreaV60Tests(unittest.TestCase):
    def setUp(self):
        self.cfg = AreaSettings(image_size_wh=(200, 160), reference_areas={
            c: dict(median_px=1000, low_px=950, high_px=1050) for c in ('hammer','wrench','cutter')})

    def det(self, cls, x, y, w, h, confidence=.9):
        m = np.zeros((160, 200), bool)
        m[y:y+h, x:x+w] = True
        return NS(class_id=cls, mask=m, confidence=confidence)

    def scene(self):
        # 400+400 visible hammer pixels separated by a 1000px upper wrench.
        return [self.det('hammer',20,60,20,20), self.det('wrench',40,45,20,50),
                self.det('hammer',60,60,20,20)]

    def test_disjoint_fragment_group_infers_upper_and_blocked(self):
        raw = self.scene(); original = [d.mask.copy() for d in raw]
        dets, groups = group_occluded_fragments(raw,self.cfg)
        self.assertEqual(len(dets),2)
        lower, upper = dets
        self.assertEqual(len(groups[id(lower)]),2)
        self.assertEqual(measure_area(lower,self.cfg)['area_px'],800)
        self.assertTrue(np.array_equal(lower.mask,raw[0].mask|raw[2].mask))
        self.assertTrue(all(np.array_equal(d.mask,m) for d,m in zip(raw,original)))
        rel=analyze_area(dets,self.cfg)
        self.assertEqual(rel.states[id(lower)],State.BLOCKED)
        self.assertEqual(rel.states[id(upper)],State.UPPER)

    def test_overlapping_fragment_union_not_sum(self):
        # Both parts touch the same upper; some pixels belong to both parts.
        a=self.det('hammer',20,60,25,20)
        b=self.det('hammer',35,60,25,20)
        u=self.det('wrench',20,40,50,20)
        dets, groups=group_occluded_fragments([a,b,u],self.cfg)
        self.assertEqual(len(groups),1)
        self.assertEqual(measure_area(dets[0],self.cfg)['area_px'],800)
        self.assertEqual(analyze_area(dets,self.cfg).states[id(u)],State.UPPER)

    def test_normal_union_not_merged(self):
        a=self.det('hammer',20,60,25,20)
        b=self.det('hammer',45,60,25,20)
        u=self.det('wrench',20,40,50,20)
        dets,groups=group_occluded_fragments([a,b,u],self.cfg)
        self.assertFalse(groups); self.assertEqual(len(dets),3)

    def test_no_common_upper_not_merged(self):
        raw=self.scene(); raw[2]=self.det('hammer',90,60,20,20)
        self.assertFalse(group_occluded_fragments(raw,self.cfg)[1])

    def test_disjoint_same_side_not_merged(self):
        a=self.det('hammer',20,60,20,20); b=self.det('hammer',50,60,20,20)
        u=self.det('wrench',20,40,50,20)
        self.assertFalse(group_occluded_fragments([a,b,u],self.cfg)[1])

    def test_excessive_shared_pixels_not_merged(self):
        raw=self.scene(); raw[1]=self.det('wrench',35,45,20,50)
        raw[2]=self.det('hammer',55,60,20,20)
        self.assertFalse(group_occluded_fragments(raw,self.cfg)[1])

    def test_three_fragments_not_merged(self):
        raw=self.scene()+[self.det('hammer',100,60,10,20)]
        self.assertFalse(group_occluded_fragments(raw,self.cfg)[1])

    def test_unreliable_fragment_not_merged(self):
        raw=self.scene(); raw[0].confidence=.1
        self.assertFalse(group_occluded_fragments(raw,self.cfg)[1])

    def test_noncontact_neighbor_not_competing_blocker(self):
        lower=self.det('hammer',50,60,35,20)
        upper=self.det('wrench',30,45,20,50)
        other=self.det('cutter',88,45,20,50)
        rel=analyze_area([lower,upper,other],self.cfg)
        self.assertEqual(rel.states[id(lower)],State.BLOCKED)
        self.assertEqual(rel.states[id(upper)],State.UPPER)
        self.assertEqual(rel.states[id(other)],State.CLEAR)

    def test_invalid_noncontact_neighbor_does_not_veto_ranked_normal(self):
        a=self.det('hammer',20,60,50,20)
        b=self.det('wrench',73,60,50,20,confidence=.1)
        rel=analyze_area([a,b],self.cfg)
        self.assertEqual(rel.states[id(a)],State.UNKNOWN)
        self.assertTrue(rel.area_stats[id(a)]['unknown_fallback_eligible'])
        c=NS(state='UNKNOWN',area_stats=rel.area_stats[id(a)])
        self.assertEqual(area_gate_reason(c,allow_unknown_fallback=True),'')
        self.assertNotEqual(area_gate_reason(c,allow_unknown_fallback=False),'')
        self.assertFalse(grasp_mask_screen(a,(69.,70.),[a,b],self.cfg)[0])

    def test_invalid_contacting_neighbor_still_vetoes(self):
        a=self.det('hammer',20,60,50,20)
        b=self.det('wrench',70,60,50,20,confidence=.1)
        rel=analyze_area([a,b],self.cfg)
        self.assertFalse(rel.area_stats[id(a)]['unknown_fallback_eligible'])

    def test_group_never_direct_grasp(self):
        c=NS(state='UNKNOWN',area_stats={'area_state':'NORMAL','loss_fraction':0.,
            'unknown_fallback_eligible':True,'grouped_fragment_count':2})
        self.assertEqual(area_gate_reason(c),'grouped occlusion evidence only')
        self.assertEqual(area_return_reason(c),'grouped occlusion evidence only')

    def test_mask_cache_exact_same_result(self):
        dets,_=group_occluded_fragments(self.scene(),self.cfg)
        cache={id(d):np.nonzero(d.mask) for d in dets}
        for uv in [(49.,48.),(49.,70.),(50.4,76.2)]:
            self.assertEqual(grasp_mask_screen(dets[1],uv,dets,self.cfg),
                             grasp_mask_screen(dets[1],uv,dets,self.cfg,pixel_cache=cache))

    def test_invalid_precise_grasp_still_rejected(self):
        c=NS(state='UPPER',area_stats={'area_state':'NORMAL','loss_fraction':0.},
             grasp_valid=False,reason='insufficient local depth samples')
        self.assertEqual(area_gate_reason(c),'')
        self.assertEqual(area_return_reason(c),'insufficient local depth samples')


if __name__=='__main__': unittest.main()
