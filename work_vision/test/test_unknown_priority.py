import unittest
from types import SimpleNamespace as NS
import numpy as np
from work_vision.pick_priority import rank_area_candidates, guard_area_candidates
from work_vision.area_overlap import grasp_bbox_clearance

class PriorityTests(unittest.TestCase):
    def c(self, name, loss=.02, distance=30, valid=True, bbox=True, state='UNKNOWN', conf=.9):
        return NS(instance_id=name, detection=NS(class_id=name,confidence=conf),state=state,rank=0,
                  area_stats={'loss_fraction':loss,'area_state':'NORMAL'}, bbox_clearance_px=distance, grasp_valid=valid,
                  heading_known=True,bbox_clear=bbox,blocked_by=[],reason='',surface_xyz_mm=[1.,2.,3.],yaw_deg=0.)
    def names(self,*cs):
        return [c.instance_id for c in rank_area_candidates(cs)]
    def test_quality_first(self):
        self.assertEqual(self.names(self.c('bad',0,valid=False),self.c('near',0,bbox=False),self.c('ok',.2)),['ok','bad','near'])
    def test_absolute_deviation(self):
        self.assertEqual(self.names(self.c('large',-.2),self.c('small',.03)),['small','large'])
    def test_distance_then_confidence(self):
        self.assertEqual(self.names(self.c('near',distance=20),self.c('low',distance=40,conf=.7),self.c('high',distance=40)),['high','low','near'])
    def test_missing_reference(self):
        self.assertEqual(self.names(self.c('missing',None),self.c('known',.2,valid=False)),['known','missing'])
    def test_state_and_rank(self):
        cs=rank_area_candidates([self.c('blocked',state='BLOCKED'),self.c('unknown'),self.c('clear',state='CLEAR'),self.c('upper',state='UPPER')])
        self.assertEqual([c.instance_id for c in cs],['clear','upper','unknown','blocked'])
        self.assertEqual([c.rank for c in cs],[1,2,3,4])
        self.assertEqual([c.instance_id for c in guard_area_candidates(cs)[0]],['clear','upper'])
    def test_distance(self):
        a=NS(mask=np.ones((100,100),bool)); b=NS(mask=np.zeros((100,100),bool)); b.mask[20:31,20:31]=True
        self.assertEqual(grasp_bbox_clearance(a,[10,20],[a,b]),10.)
        self.assertEqual(grasp_bbox_clearance(a,[25,25],[a,b]),0.)
        self.assertIsNone(grasp_bbox_clearance(a,[10,20],[a]))
    def test_no_other_box(self):
        self.assertEqual(self.names(self.c('near',distance=40),self.c('alone',distance=None)),['alone','near'])
