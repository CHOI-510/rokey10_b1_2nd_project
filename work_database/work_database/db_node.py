# STATUS: DONE | 관제 | 통신 (교체하지 않음). 저장은 storage_template.py
"""결과·로그 저장. 관제는 DB 를 기다리지 않는다 (구독만). 이력 조회가 필요하면 관제를 거친다."""
import os

from work_common import names
from work_common.config import load_env
from work_common.node_base import WorkNode, run_node
from work_common.qos import EVENT_QOS
from work_interfaces.msg import LogEvent, TaskResult

from .storage_template import Storage        # <- 팀원 코드로 교체할 곳


def _t(stamp):
    return stamp.sec + stamp.nanosec * 1e-9


class DbNode(WorkNode):
    def __init__(self):
        super().__init__('work_database')
        load_env(self.cfg.dir)
        data_dir = os.path.expanduser(self.declare_parameter('data_dir', '~/work_data').value)
        self.storage = Storage(data_dir)
        self.create_subscription(TaskResult, names.TASK_RESULT, self.on_result, EVENT_QOS)
        self.create_subscription(LogEvent, names.EVENT_LOG, self.on_event, EVENT_QOS)
        self.get_logger().info(f'saving to {data_dir}')
        self.get_logger().info('MongoDB 저장 활성' if self.storage.mongo is not None else 'MongoDB 저장 비활성: JSONL만 저장')

    def on_shutdown(self):
        self.storage.close()

    def _save(self, table, row):
        try:
            self.storage.save(table, row)
        except Exception as e:                # 저장에 실패해도 노드는 계속 돈다
            self.get_logger().error(f'{table} 저장 실패: {e!r}')

    def on_result(self, m):
        self._save('task_results', dict(t=_t(m.stamp), stamp=dict(sec=m.stamp.sec, nanosec=m.stamp.nanosec),
                                        job_id=m.job_id, kind=m.kind, item=m.item_id, item_id=m.item_id,
                                        source=m.source, outcome=m.outcome, reason=m.reason,
                                        duration_s=round(m.duration_s, 2)))

    def on_event(self, m):
        self._save('event_logs', dict(t=_t(m.stamp), stamp=dict(sec=m.stamp.sec, nanosec=m.stamp.nanosec),
                                      node=m.node, job_id=m.job_id, level=m.level,
                                      stage=m.stage, msg=m.msg))


def main():
    run_node(DbNode)
