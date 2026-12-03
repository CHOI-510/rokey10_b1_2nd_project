import unittest
from types import SimpleNamespace
import numpy as np
from work_vision.rgbd_overlap import analyze_rgbd,base_height_map,bridge_decision
from work_vision.overlap_analysis import State
from work_vision.pick_priority import guard_candidates, sort_pick_priority

class Tests(unittest.TestCase):
    def pair(self, gap=True, za=40.,zb=60.):
        a=np.zeros((160,160),bool); b=a.copy(); a[76:84,20:140]=True; b[20:140,70:90]=True
        if gap:a &= ~b
        z=np.full(a.shape,27.2); z[a]=za; z[b]=zb
        return SimpleNamespace(mask=a),SimpleNamespace(mask=b),z
    def test_stack(self):
        a,b,z=self.pair(); r,_,_=analyze_rgbd([a,b],z,27.2); self.assertEqual(r.states[id(a)],State.BLOCKED); self.assertEqual(r.states[id(b)],State.UPPER)
    def test_reverse_depth(self):
        a,b,z=self.pair(za=60,zb=40); r,_,_=analyze_rgbd([a,b],z,27.2); self.assertEqual(r.states[id(a)],State.UNKNOWN)
    def test_missing_depth(self):
        a,b,z=self.pair(); z[b.mask]=np.nan; r,_,_=analyze_rgbd([a,b],z,27.2); self.assertEqual(r.states[id(b)],State.UPPER); self.assertEqual(r.evidence[0]['overlap_source'],'mask_only')
    def test_disjoint(self):
        a,b,z=self.pair(); b.mask=np.roll(b.mask,65,axis=0); b.mask[:,:]=False; b.mask[5:15,5:60]=True; z[b.mask]=80; r,_,_=analyze_rgbd([b],z,27.2); self.assertEqual(r.states[id(b)],State.CLEAR)
    def test_adjacent_height_not_order(self):
        a,b,z=self.pair(); a.mask[:]=False; a.mask[20:140,60:69]=True; z[a.mask]=40; r,_,_=analyze_rgbd([a,b],z,27.2); self.assertEqual(r.states[id(b)],State.ADJACENT)
    def test_transform(self):
        T=np.diag([1,-1,-1,1.]); T[2,3]=400; z=base_height_map(np.array([[350,0]]),np.eye(3),.001,T); self.assertAlmostEqual(z[0,0],50); self.assertTrue(np.isnan(z[0,1]))
    def test_empty(self):
        r,_,_=analyze_rgbd([],np.zeros((10,10)),0); self.assertEqual(r.states,{})
    def test_wide_upper_depth(self):
        a,b,z=self.pair(); yy,xx=np.indices(z.shape); z[b.mask]=60+22*(yy[b.mask]%2)
        r,_,_=analyze_rgbd([a,b],z,27.2); self.assertEqual(r.states[id(b)],State.UPPER)
        self.assertEqual(r.evidence[0]['depth_evidence'],'SUPPORT')
    def test_strong_bridge_inconclusive(self):
        a,b,z=self.pair(za=40,zb=42); r,_,_=analyze_rgbd([a,b],z,27.2)
        self.assertEqual(r.states[id(b)],State.UPPER); self.assertEqual(r.evidence[0]['depth_evidence'],'INCONCLUSIVE')
    def test_independent_missing_depth(self):
        a,b,z=self.pair(); z[b.mask]=np.nan; r,_,_=analyze_rgbd([b],z,27.2)
        self.assertEqual(r.states[id(b)],State.CLEAR)
    def test_recorded_mask_first_evidence(self):
        # Three V2 failures: old upper median was not saved. Replay only
        # the actual saved bridge evidence with Depth unavailable, not pixels.
        for cover in (.9512195121951219, 1., 1.):
            self.assertEqual(bridge_decision(cover,None),(True,'UNAVAILABLE','mask_only'))
        self.assertEqual(bridge_decision(1.,12.105625507793604),(True,'SUPPORT','mask_depth'))
        self.assertEqual(bridge_decision(.975,11.981911182873148),(True,'SUPPORT','mask_depth'))
        self.assertFalse(bridge_decision(None,14.947127359396632)[0])
    def test_medium_bridge_requires_support(self):
        self.assertFalse(bridge_decision(.75,None)[0])
        self.assertFalse(bridge_decision(.75,2.)[0])
        self.assertTrue(bridge_decision(.75,5.)[0])
        self.assertFalse(bridge_decision(.95,-5.)[0])
    def test_guard_never_returns_upper_or_invalid(self):
        def c(cls,state,valid=True):
            return SimpleNamespace(detection=SimpleNamespace(class_id=cls),state=state,
                grasp_valid=valid,instance_id=cls,blocked_by=['hammer'] if state=='BLOCKED' else [],
                reason='invalid depth' if not valid else '',surface_xyz_mm=[1.,2.,3.],yaw_deg=90.)
        cases=[c('cutter','CLEAR'),c('hammer','UPPER'),c('wrench','BLOCKED'),
               c('screwdriver','CLEAR',False),c('other','ADJACENT'),c('unknown','UNKNOWN')]
        got,fail=guard_candidates(cases)
        self.assertEqual([x.detection.class_id for x in got],['cutter']); self.assertEqual(len(fail),5)
        got,fail=guard_candidates(cases,['wrench']); self.assertFalse(got); self.assertIn('BLOCKED',fail[0])
    def test_priority_is_stable(self):
        a,b,z=self.pair(); r,_,_=analyze_rgbd([a,b],z,27.2)
        self.assertEqual([id(x) for x in sort_pick_priority([a,b],r)],[id(b),id(a)])
    def test_disjoint_pair(self):
        a=np.zeros((100,100),bool); b=a.copy(); a[10:20,5:40]=True; b[70:80,5:40]=True
        a,b=SimpleNamespace(mask=a),SimpleNamespace(mask=b)
        r,_,_=analyze_rgbd([a,b],np.full((100,100),20.),0.)
        self.assertEqual(r.states,{id(a):State.CLEAR,id(b):State.CLEAR})
if __name__=='__main__': unittest.main()
