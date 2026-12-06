# 작업 결과·이벤트 저장

기존 `db_node`가 `/work/task_result`, `/work/event_log`를 ROS에서 직접 구독합니다.
관제·rosbridge 허용 목록 변경 없이 채팅과 같은 MongoDB에 `task_results`, `event_logs`를 저장합니다.
채팅 컬렉션은 수정하지 않습니다. FastAPI가 꺼져 있어도 `db_node`가 실행 중이면 수집합니다.

## 실행 준비

ROS 노드를 실행하는 Python에 의존성을 설치하고 패키지를 다시 빌드합니다.

```bash
sudo apt install python3-pymongo python3-dotenv python3-dnspython
colcon build --symlink-install --packages-select work_database
source install/setup.bash
```

MongoDB 설정은 환경변수 `MONGODB_URI`, `MONGODB_DB_NAME`을 우선합니다.
URI의 이전 이름인 `MONGO_URI`도 지원합니다. 지정하지 않은 값은 소스 경로 기준
`work_ui/my-next-app/.env.local`에서 보충하므로 기존 채팅 DB 설정을 재사용합니다.
소스 파일을 찾을 수 없는 배포 설치에서는 두 환경변수를 직접 설정합니다. 접속 정보는 커밋하지 않습니다.

기존 시스템 실행 명령에서 `db:=true`로 실행합니다. 기본값도 true입니다.
로그에 `MongoDB 저장 활성`이 나오는지 확인합니다. `db:=false`이면 이 수집기는 실행되지 않습니다.
한 ROS 도메인에 `db_node`는 하나만 실행합니다.

## 저장 필드

| 컬렉션 | 필드 |
|---|---|
| `task_results` | `_id`, `t`, `stamp`, `received_at`, `job_id`, `kind`, `item_id`, `item`(기존 호환), `source`, `outcome`, `reason`, `duration_s` |
| `event_logs` | `_id`, `t`, `stamp`, `received_at`, `node`, `job_id`, `level`, `stage`, `msg` |

작업 결과는 성공·실패·보류를 모두 저장합니다. `PREFLIGHT`도 저장하므로 작업 통계에서는 필요에 따라 제외합니다.
이벤트는 **한글·영문·숫자·빈 본문을 포함해 수신한 모든 로그**를 MongoDB에 저장합니다. 언어·등급 필터는 없습니다.
모든 수신 기록은 `data_dir`(기본 `~/work_data`)의 JSONL 백업에도 남습니다.

시간 역순 조회용 `t` 인덱스와 작업 상세 조회용 `(job_id, t)` 인덱스를 생성합니다.
이벤트 ID는 원본 시각·노드·작업·등급·단계·본문으로 결정합니다. FastAPI 수집기도 같은 ID로 upsert하므로
두 수집기가 같은 이벤트를 받아도 새 MongoDB 문서는 중복 생성하지 않습니다. 기존 UUID 기록은 자동 정리하지 않습니다.

## 장애·보관 범위

콜백에서는 먼저 JSONL을 기록하고, MongoDB 쓰기는 별도 작업에서 처리합니다.
DB 장애 시 2초 간격으로 같은 ID를 재시도합니다. 메모리 대기열은 최대 10,000건이며 초과 시 오류를 남깁니다.
설정·의존성이 없거나 잘못됐으면 경고와 함께 JSONL만 유지합니다.
종료 시 최대 5초간 대기열을 비운 후 저장 작업을 종료합니다.
강제 종료·장기 장애 중 미저장 기록은 JSONL 백업으로 확인할 수 있지만 자동 재전송 기능은 포함하지 않습니다.
실행 전 과거 로그나 기존 JSONL 파일을 MongoDB로 소급 이관하지 않습니다.

## 모의 검증

ROS 노드 저장과 FastAPI 이벤트 수집은 각각 켤 수 있습니다. 테스트는 실제 DB나 실제 환경 파일을 읽지 않습니다. 저장소와 FastAPI 수집기가 같은 ID를 만드는지도 확인합니다.

```bash
PYTHONPATH=work_database work_ui/fast_api/.venv/bin/python -m unittest discover -s work_database/test -p test_mongo_storage.py
cd work_ui/fast_api
.venv/bin/python -m unittest discover -s tests -p test_event_logs.py
```
