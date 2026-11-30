import os

from work_common.config import load_env


def test_env_is_found_through_symlink_install(tmp_path, monkeypatch):
    """colcon --symlink-install: install/.../config/llm.yaml -> src/.../config/llm.yaml"""
    src = tmp_path / 'src' / 'work_project'
    (src / 'work_bringup' / 'config').mkdir(parents=True)
    (src / 'work_bringup' / 'config' / 'llm.yaml').write_text('model: x\n')
    (src / '.env').write_text('export WORK_TEST_KEY="abc"\r\n# 주석\n')
    share = tmp_path / 'install' / 'work_bringup' / 'share' / 'work_bringup' / 'config'
    share.mkdir(parents=True)
    os.symlink(src / 'work_bringup' / 'config' / 'llm.yaml', share / 'llm.yaml')
    monkeypatch.delenv('WORK_ENV_FILE', raising=False)
    monkeypatch.delenv('WORK_TEST_KEY', raising=False)
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    assert load_env(str(share)) == os.path.normpath(src / '.env') and os.environ['WORK_TEST_KEY'] == 'abc'


def test_missing_env_is_empty(tmp_path, monkeypatch):
    monkeypatch.delenv('WORK_ENV_FILE', raising=False)
    monkeypatch.setenv('HOME', str(tmp_path))
    (tmp_path / 'a' / 'b').mkdir(parents=True)
    assert load_env(str(tmp_path / 'a' / 'b')) == ''

