# STATUS: TEMPLATE | DB | 팀원 코드로 교체할 파일
"""저장소. 지금은 JSONL. 교체할 때는 db_node.py 의 import 한 줄만 바꾼다."""
import json
import os


class Storage:
    def __init__(self, data_dir):
        self.dir = data_dir
        os.makedirs(data_dir, exist_ok=True)

    def save(self, table, row):
        """table: task_results / event_logs, row: dict. 실패하면 예외를 낸다 (db_node 가 기록)."""
        with open(os.path.join(self.dir, f'{table}.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
