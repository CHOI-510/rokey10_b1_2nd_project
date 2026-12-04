"""V5.5 ordered UNKNOWN fallback; synthetic masks, no robot motion."""
import unittest
from types import SimpleNamespace as NS
import numpy as np
from work_vision.area_overlap import AreaSettings, analyze_area
from work_vision.overlap_analysis import State
from work_vision.pick_priority import (area_return_reason, guard_area_candidates,
                                       rank_area_candidates, sort_area_priority)


class V55Tests(unittest.TestCase):
    def setUp(self):
        self.cfg = AreaSettings(image_size_wh=(200, 160), reference_areas={
            k: dict(median_px=1000, low_px=950, high_px=1050) for k in 'abcd'})

    def det(self, cls, x, y, w=50, h=20, confidence=.9):
        m = np.zeros((160, 200), bool)
        m[y:y+h, x:x+w] = True
        return NS(class_id=cls, mask=m, confidence=confidence)

    def candidate(self, d, r, **kw):
        c = NS(instance_id=d.class_id, detection=d, state=r.states[id(d)].value,
               rank=0, area_stats=r.area_stats[id(d)], grasp_valid=True,
               heading_known=True, bbox_clear=True, bbox_reason='',
               bbox_clearance_px=30., surface_xyz_mm=[400., 0., 40.],
               yaw_deg=0., reason='', blocked_by=[])
        vars(c).update(kw)
        return c

    def test_minor_shared_unknown_is_ranked_fallback_only(self):
        a, b = self.det('a', 20, 30), self.det('b', 69, 30)
        r = analyze_area([a,b], self.cfg)
        c = self.candidate(a, r)
        self.assertEqual(c.state, 'UNKNOWN')
        self.assertFalse(c.area_stats['contact_only_unknown'])
        self.assertTrue(c.area_stats['unknown_fallback_eligible'])
        self.assertEqual(guard_area_candidates([c])[0], [c])
        self.assertEqual(guard_area_candidates([c], ['a'])[0], [])

    def test_ambiguous_multiple_blockers_not_deficit(self):
        a, b, c = self.det('a', 70, 30, 40), self.det('b', 20, 30), self.det('c', 110, 30)
        r = analyze_area([a,b,c], self.cfg)
        self.assertTrue(all(r.states[id(d)] == State.UNKNOWN for d in (a,b,c)))
        self.assertFalse(r.area_stats[id(a)]['unknown_fallback_eligible'])
        self.assertTrue(r.area_stats[id(b)]['unknown_fallback_eligible'])
        self.assertTrue(r.area_stats[id(c)]['unknown_fallback_eligible'])

    def test_relaxed_oversize_only_beside_touching_deficit(self):
        a, b, c = self.det('a', 75, 30, 40), self.det('b', 20, 30, 55), self.det('c', 115, 30)
        r = analyze_area([a,b,c], self.cfg)
        candidate = self.candidate(b, r)
        self.assertEqual(candidate.state, 'UNKNOWN')
        self.assertEqual(area_return_reason(candidate), '')
        self.assertNotEqual(area_return_reason(candidate, allow_unknown_fallback=False), '')
        isolated = analyze_area([b], self.cfg)
        self.assertFalse(isolated.area_stats[id(b)]['unknown_fallback_eligible'])
        self.assertNotEqual(area_return_reason(self.candidate(b, isolated)), '')

    def test_excessive_shared_pixels_still_rejected(self):
        a, b = self.det('a', 20, 30), self.det('b', 60, 30)
        r = analyze_area([a,b], self.cfg)
        self.assertTrue(all(r.states[id(d)]==State.UNKNOWN for d in (a,b)))
        self.assertFalse(any(r.area_stats[id(d)]['unknown_fallback_eligible'] for d in (a,b)))

    def test_duplicate_or_invalid_neighbor_still_rejected(self):
        a, b, c = self.det('a', 20, 30), self.det('b', 70, 30), self.det('b', 125, 70)
        r = analyze_area([a,b,c], self.cfg)
        self.assertFalse(any(r.area_stats[id(d)]['unknown_fallback_eligible'] for d in (a,b,c)))
        a, b = self.det('a', 20, 30), self.det('b', 70, 30, confidence=.1)
        r = analyze_area([a,b], self.cfg)
        self.assertFalse(r.area_stats[id(a)]['unknown_fallback_eligible'])

    def test_blocked_never_eligible(self):
        a, b = self.det('a', 20, 30, 40), self.det('b', 60, 30)
        r = analyze_area([a,b], self.cfg)
        self.assertEqual(r.states[id(a)], State.BLOCKED)
        self.assertNotEqual(area_return_reason(self.candidate(a,r)), '')

    def test_every_precise_check_still_required(self):
        a, b = self.det('a', 20, 30), self.det('b', 69, 30)
        r = analyze_area([a,b], self.cfg)
        for overrides in ({'grasp_valid':False}, {'heading_known':False}, {'bbox_clear':False},
                          {'surface_xyz_mm':[400.,0.,float('nan')]}, {'yaw_deg':360.}):
            with self.subTest(overrides=overrides):
                self.assertNotEqual(area_return_reason(self.candidate(a,r,**overrides)), '')

    def test_pre_pca_unknown_order_uses_area(self):
        a, b = self.det('a',20,30,51), self.det('b',70,30)
        r = analyze_area([a,b],self.cfg)
        self.assertEqual([d.class_id for d in sort_area_priority([a,b],r)], ['b','a'])

    def test_failed_high_priority_candidate_skipped(self):
        a, b, c = self.det('a',20,30), self.det('b',69,30), self.det('c',130,90)
        r = analyze_area([a,b,c],self.cfg)
        cs = rank_area_candidates([self.candidate(b,r,bbox_clearance_px=30),
                                    self.candidate(a,r,bbox_clearance_px=45),
                                    self.candidate(c,r,grasp_valid=False)])
        accepted, failed = guard_area_candidates(cs)
        self.assertEqual([c.instance_id for c in accepted], ['a','b'])
        self.assertEqual(len(failed), 1)


if __name__ == '__main__': unittest.main()
