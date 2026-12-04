import pytest

pytest.importorskip('rclpy')
from types import SimpleNamespace as NS  # noqa: E402

from work_database.db_node import DbNode, Storage  # noqa: E402


def test_connected_storage_follows_contract(tmp_path, monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, 'work_database.mongo_storage', NS(mongo_settings=lambda: ('', '')))
    storage = Storage(str(tmp_path))
    storage.save('task_results', {'job_id': 'J1', 'reason': '한글'})
    storage.close()


def test_storage_error_does_not_stop_node():
    def save(table, row):
        raise OSError('disk full')
    errors = []
    DbNode._save(NS(storage=NS(save=save), get_logger=lambda: NS(error=errors.append)), 'event_logs', {})
    assert len(errors) == 1
