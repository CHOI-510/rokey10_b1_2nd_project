import pytest

from work_hands.settings import load_settings


def test_default_three_fastapi_cameras():
    settings=load_settings([])
    assert settings.cameras=={'top_view':'TOP VIEW','side_view':'SIDE VIEW','robot_view':'ROBOT GRIPPER'}
    assert settings.fastapi_url=='http://127.0.0.1:8000'


def test_http_server_and_mirror_override():
    settings=load_settings(['--ros-args','-p','fastapi_url:=http://server:8000','-p','view_id:=robot_view',
                            '-p','mirrored_views:=[robot_view]'])
    assert settings.cameras=={'robot_view':'ROBOT GRIPPER'}
    assert settings.mirrored_views==('robot_view',)


@pytest.mark.parametrize('parameter',['rosbridge_url:=ws://localhost:9090','camera_mode:=topic','llm_enabled:=true',
                                      'max_fps:=0','fastapi_url:=ws://localhost','view_ids:=[wrong]'])
def test_bad_or_obsolete_parameters(parameter):
    with pytest.raises(SystemExit): load_settings(['-p',parameter])
