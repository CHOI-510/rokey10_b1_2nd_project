"""Noise preprocessing regression tests (no camera, model or robot)."""
import unittest
from types import SimpleNamespace as NS
import numpy as np
from work_vision.area_overlap import AreaSettings, clean_area_masks, measure_area, residual_fragment_px

class NoiseTests(unittest.TestCase):
    def setUp(self):
        self.cfg=AreaSettings(image_size_wh=(160,160), reference_areas={'hammer':dict(median_px=1000,low_px=950,high_px=1050)})
    def det(self,cls='hammer'):
        m=np.zeros((160,160),bool); m[20:40,20:70]=True
        return NS(mask=m,class_id=cls,confidence=.95)
    def test_small_noise_removed_raw_unchanged(self):
        d=self.det(); d.mask[80:85,80:85]=True
        out,stats=clean_area_masks([d],self.cfg)
        self.assertEqual(stats[id(out[0])],dict(raw_area_px=1025,noise_removed_px=25))
        self.assertEqual(out[0].mask.sum(),1000); self.assertEqual(d.mask.sum(),1025)
        self.assertEqual(measure_area(out[0],self.cfg)['area_state'],'NORMAL')
    def test_large_fragment_kept(self):
        d=self.det(); d.mask[80:90,80:90]=True
        out,_=clean_area_masks([d],self.cfg); self.assertEqual(out[0].mask.sum(),1100)
    def test_near_other_raw_mask_kept(self):
        d=self.det(); d.mask[80:85,80:85]=True
        b=self.det('wrench'); b.mask[:]=False; b.mask[85:100,80:100]=True
        out,_=clean_area_masks([d,b],self.cfg); self.assertEqual(out[0].mask.sum(),1025)
    def test_border_fragment_kept(self):
        d=self.det(); d.mask[0:2,80:85]=True
        out,_=clean_area_masks([d],self.cfg); self.assertEqual(measure_area(out[0],self.cfg)['reason'],'clipped_mask')
    def test_total_budget(self):
        d=self.det(); d.mask[80:85,80:85]=True; d.mask[100:105,100:105]=True
        out,_=clean_area_masks([d],self.cfg); self.assertEqual(residual_fragment_px(out[0].mask),50)
    def test_threshold_seven_and_lower_bound(self):
        d=self.det(); d.mask[20:40,20:24]=False
        self.assertEqual(measure_area(d,self.cfg)['area_state'],'DEFICIT')
        d=self.det(); d.mask[20:40,20:23]=False
        self.assertEqual(measure_area(d,self.cfg)['area_state'],'UNKNOWN')
    def test_empty_and_bad_shape(self):
        d=self.det(); d.mask[:]=False
        out,_=clean_area_masks([d],self.cfg); self.assertEqual(out[0].mask.sum(),0)
        d.mask=np.zeros((2,2),bool)
        with self.assertRaises(ValueError): clean_area_masks([d],self.cfg)
    def test_no_reference_same_cleaning(self):
        d=self.det(); d.mask[80:85,80:85]=True
        a,_=clean_area_masks([d],self.cfg)
        b,_=clean_area_masks([d],AreaSettings(image_size_wh=(160,160)))
        np.testing.assert_array_equal(a[0].mask,b[0].mask)

if __name__=='__main__': unittest.main()
