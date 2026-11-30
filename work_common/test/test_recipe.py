import pytest
from work_common.config import Config
from work_common.recipe import step_ids


def test_step_ids():
    ids = step_ids(Config().recipe)
    assert len(ids) >= 2 and len(set(ids)) == len(ids)


@pytest.mark.parametrize('steps', [[], [{'id': 'start'}], [{'id': 'a'}, {'id': 'a'}], [{'id': 1}], [{'id': ''}]])
def test_bad_ids(steps):
    with pytest.raises(ValueError):
        step_ids({'start': {'id': 'start'}, 'steps': steps})
