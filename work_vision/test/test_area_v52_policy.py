"""Pure unit tests for V5.2 return policy and conservative area inference."""
import unittest
from types import SimpleNamespace as NS
import numpy as np
from work_vision.area_overlap import AreaSettings, analyze_area, require_references, validate_capture
from work_vision.overlap_analysis import State
from work_vision.pick_priority import guard_area_candidates, rank_area_candidates


class V52Tests(unittest.TestCase):
    def setUp(self):
        self.refs = {k: dict(median_px=1000, low_px=950, high_px=1050)
                     for k in ('hammer','wrench','cutter')}
        self.cfg = AreaSettings(image_size_wh=(160,160), reference_areas=self.refs,
                                reference_k=[600,600,80,80])

    def det(self, cls, x0, y0, x1, y1):
        mask = np.zeros((160,160), bool)
        mask[y0:y1,x0:x1] = True
        return NS(class_id=cls, mask=mask, confidence=.9)

    def candidate(self, cls, state, *, normal=True, contact=False, loss=.01,
                  clearance=45, grasp=True, bbox=True, heading=True, confidence=.9):
        return NS(instance_id=cls, detection=NS(class_id=cls, confidence=confidence),
                  state=state, rank=0, area_stats=dict(area_state='NORMAL' if normal else 'DEFICIT',
                  loss_fraction=loss, contact_only_unknown=contact), grasp_valid=grasp,
                  heading_known=heading, bbox_clear=bbox, bbox_clearance_px=clearance,
                  bbox_reason='bbox blocked', bbox_blockers=[], blocked_by=[], reason='',
                  surface_xyz_mm=[400.,10.,45.], yaw_deg=20.)

    def test_fixed_policy_returns_clear_upper_contact_unknown(self):
        c=[self.candidate('clear','CLEAR'),self.candidate('upper','UPPER'),
           self.candidate('unknown','UNKNOWN',contact=True)]
        self.assertEqual([x.state for x in guard_area_candidates(c)[0]],['CLEAR','UPPER','UNKNOWN'])

    def test_fixed_policy_preserves_order(self):
        c=[self.candidate('blocked','BLOCKED'),self.candidate('u_far','UNKNOWN',contact=True,clearance=60),
           self.candidate('upper','UPPER',confidence=.55),self.candidate('clear','CLEAR'),
           self.candidate('u_near','UNKNOWN',contact=True,clearance=30,confidence=.99)]
        accepted,_=guard_area_candidates(rank_area_candidates(c))
        self.assertEqual([x.instance_id for x in accepted],['clear','upper','u_far','u_near'])
        self.assertEqual(accepted[1].detection.confidence,.55)
        self.assertEqual([x.instance_id for x in guard_area_candidates(accepted,['u_near'])[0]],['u_near'])

    def test_unknown_not_eligible_if_deficit_or_uncertain(self):
        cs=[self.candidate('deficit','UNKNOWN',normal=False,contact=True),
            self.candidate('uncertain','UNKNOWN'),self.candidate('missing','UNKNOWN',contact=True,loss=None)]
        self.assertEqual(guard_area_candidates(cs)[0],[])

    def test_upper_needs_grasp_bbox_heading(self):
        cs=[self.candidate('invalid','UPPER',grasp=False),self.candidate('bbox','UPPER',bbox=False),
            self.candidate('heading','UPPER',heading=False)]
        self.assertEqual(guard_area_candidates(cs)[0],[])

    def test_invalid_projected_values_rejected(self):
        a=self.candidate('clear','CLEAR'); a.surface_xyz_mm[2]=float('nan')
        b=self.candidate('other','CLEAR'); b.yaw_deg=360.
        self.assertEqual(guard_area_candidates([a,b])[0],[])

    def test_normal_contact_only(self):
        a=self.det('hammer',10,20,60,40); b=self.det('wrench',60,20,110,40)
        r=analyze_area([a,b],self.cfg)
        self.assertTrue(all(r.states[id(d)]==State.UNKNOWN and r.area_stats[id(d)]['contact_only_unknown'] for d in (a,b)))

    def test_shared_masks_not_contact_only(self):
        a=self.det('hammer',10,20,60,40); b=self.det('wrench',59,20,109,40)
        r=analyze_area([a,b],self.cfg)
        self.assertFalse(any(r.area_stats[id(d)]['contact_only_unknown'] for d in (a,b)))

    def test_near_without_contact_not_upper_inference(self):
        a=self.det('hammer',10,20,45,40); b=self.det('wrench',47,20,97,40)
        r=analyze_area([a,b],self.cfg)
        self.assertTrue(all(r.states[id(d)]==State.UNKNOWN for d in (a,b)))

    def test_duplicate_tool_class_not_eligible(self):
        a=self.det('hammer',10,20,60,40); b=self.det('hammer',70,20,120,40)
        r=analyze_area([a,b],self.cfg)
        self.assertTrue(all(r.states[id(d)]==State.UNKNOWN and r.area_stats[id(d)]['reason']=='duplicate_tool_class' for d in (a,b)))

    def test_require_reference_complete(self):
        require_references(self.cfg,self.refs)
        with self.assertRaises(ValueError): require_references(self.cfg,['hammer','other'])
        with self.assertRaises(ValueError): require_references(AreaSettings(reference_areas=self.refs),self.refs)

    def test_recommended_capture_angle(self):
        K=np.array([[600.,0,80],[0,600.,80],[0,0,1.]])
        a=np.deg2rad(7); T=np.eye(4); T[:3,:3]=np.array([[1,0,0],[0,np.cos(a),-np.sin(a)],[0,np.sin(a),np.cos(a)]])@np.diag([1.,-1.,-1.]); T[2,3]=352.
        with self.assertRaises(ValueError): validate_capture(T,K,0.,(160,160,3),self.cfg)

    def test_return_flags_removed(self):
        self.assertNotIn('allow_upper', vars(AreaSettings()))
        self.assertNotIn('allow_unknown', vars(AreaSettings()))
        with self.assertRaises(TypeError): AreaSettings(allow_unknown=False)


if __name__=='__main__': unittest.main()
