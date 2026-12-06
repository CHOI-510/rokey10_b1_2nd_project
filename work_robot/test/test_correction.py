import math

from work_robot.correction import ZCorrection


def test_none_does_nothing():
    c = ZCorrection('none')
    assert c.offset(40.) == 0.
    assert c.point([1, 2, 50.], [4, 5, 90.]) == [4., 5., 90.]


def test_direct_clips_to_limit():
    c = ZCorrection('direct', limit_mm=15.)
    assert c.offset(6.) == 6. and c.offset(-6.) == -6.
    assert c.offset(40.) == 15. and c.offset(-40.) == -15.
    assert c.offset(math.nan) == 0.


def test_point_uses_plan_z_plus_clipped_offset_and_latest_xy():
    c = ZCorrection('direct', limit_mm=15.)
    assert c.point([400, -100, 50.], [410, -90, 58.]) == [410., -90., 58.]      # 한계 안 -> 잰 값 그대로
    assert c.point([400, -100, 50.], [410, -90, 90.]) == [410., -90., 65.]      # 40 mm 튐 -> plan + 15
    assert c.point([], [410, -90, 90.]) == [410., -90., 90.]                    # plan 없음 -> 보정 안 함


def test_ppo_without_model_falls_back_to_direct():
    c = ZCorrection('ppo', model_path='/nonexistent/ppo.zip')
    assert c.mode == 'direct' and c.note
    assert c.offset(40.) == 15.
