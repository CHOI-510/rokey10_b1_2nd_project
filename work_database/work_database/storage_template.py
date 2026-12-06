"""로컬 JSONL 백업을 유지하며 설정이 있으면 MongoDB에도 비동기로 저장한다."""
import json
import logging
import os


class Storage:
    def __init__(self, data_dir):
        self.dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self.mongo = None
        try:
            from .mongo_storage import MongoStorage, mongo_settings
            uri, name = mongo_settings()
            if uri and name:
                self.mongo = MongoStorage(uri, name)
            else:
                logging.getLogger(__name__).warning('MongoDB 설정 없음: 결과·로그는 JSONL에만 저장합니다.')
        except Exception as exc:
            logging.getLogger(__name__).error('MongoDB 저장 비활성(%s): 설정·의존성을 확인하세요. JSONL은 유지합니다.', type(exc).__name__)

    def save(self, table, row):
        """table: task_results / event_logs, row: dict. 실패하면 예외를 낸다 (db_node 가 기록)."""
        with open(os.path.join(self.dir, f'{table}.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
        if self.mongo is not None:
            self.mongo.save(table, row)

    def close(self):
        if self.mongo is not None:
            self.mongo.close()
