# COBOT 작업 대시보드

Next.js App Router, React, Tailwind CSS로 구현한 반응형 작업 화면입니다.

## 실행

공용 노트북에서는 `~/ws_work/src/work_project/work_ui/my-next-app`에서 `npm run dev`를 실행합니다. 같은 장비에서 [FastAPI](../fast_api/README.md#실행)와 [ROS 통합 launch](../../README.md#실행)도 시작합니다.

프로젝트 루트의 `.env.local`에 다음 값을 직접 설정합니다.

```dotenv
OPENAI_API_KEY=your_api_key_here
```

`NEXT_PUBLIC_` 접두사는 사용하지 않습니다. 키를 설정하거나 변경한 뒤 개발 서버를 재시작합니다.

```bash
npm run dev
```

대시보드(`/`)를 열면 자동으로 호출어 대기를 시작합니다. 최초 브라우저 마이크 권한을 허용해야 합니다. 브라우저가 자동 음성 연결을 제한하면 **마이크 연결**을 한 번 누릅니다. 마이크는 HTTPS 또는 localhost에서 사용하세요.

## 음성 동작

1. 버튼 없이 자동으로 호출어 대기 상태에 들어갑니다. 대기 상태에서 발화를 짧은 녹음 파일로 만들어 서버에 전송합니다.
2. 서버는 `whisper-1`로 텍스트를 변환합니다. “하이 로키”, “hi rokey”를 감지하면 “듣는 중”이 됩니다. 같은 발화의 호출어 뒤 명령도 유지합니다.
3. 이후 발화를 순서대로 누적합니다. 약 5초간 음성이 감지되지 않으면 마이크를 끄고 마지막 녹음의 변환을 기다립니다.
4. 종료된 대화를 브라우저 `localStorage`에 저장한 뒤 자동으로 호출어 대기를 다시 시작합니다. **대기 중지**를 누르면 자동 대기를 끕니다. 수동 중지와 페이지 이동도 진행 중인 대화를 마무리합니다. 저장/API 오류가 나면 자동 재시작하지 않습니다.

호출어 이전 텍스트는 기록하지 않지만, **호출어 감지를 위해 대기 중 발화도 OpenAI로 전송**합니다. API 사용 비용과 네트워크 지연이 발생할 수 있습니다. 녹음은 메모리에서 처리하며 이 앱은 음성 파일을 저장하지 않습니다. 호출어만 말한 경우에도 빈 대화 기록을 남깁니다. 네트워크 오류가 있으면 기록의 `reason`이 `error`이며 일부 내용이 누락될 수 있습니다.

음성 구간은 브라우저 음량(RMS) 기준으로 감지하며, 특정 화자나 로봇을 향한 발화인지 판별하지 않습니다. 작업장 소음에 따라 `whisper-session.ts`의 `rms > 0.02` 기준을 조정하세요. 300ms 무음 또는 발화 시작 기준 호출어 대기 중 1.2초·대화 중 2초마다 독립적으로 재생 가능한 녹음 파일을 만들어 순차 전송합니다. 호출어를 감지하면 즉시 상태를 전환하고 그동안 녹음된 후속 발화도 전송합니다. Whisper는 파일 변환 방식이므로 실시간 스트리밍 자막이 아닙니다.

## 관제 명령 채팅

하단의 **로키와 대화**에서 Enter/보내기를 누르면 `/api/chat`이 FastAPI를 통해 관제로 요청을 전달합니다.
명확한 공구 요청과 정리는 바로 변환하고, 다른 자연어는 `TEXT`로 보내 관제의 기존 키워드·LLM 해석기를 사용합니다.
관제의 `/work/text_result`가 `UNRECOGNIZED`를 반환한 경우에는 기존 GPT-4o가 일반 대화로 답합니다. 손 검출은 조회하지 않습니다. 일반 대화와 Whisper는 Next.js의 `OPENAI_API_KEY`를 사용하며, 관제 해석기의 LLM 설정은 별도입니다.

- `조립 시작해줘`, `다 했어`, `다음 안내`, `조립 그만할게`, `재개해줘`, `다시 점검해줘`, `다음 공구 줘` 등을 관제에서 해석합니다.
- 관제의 확인 질문은 대화 하단에 표시합니다. `네`/`아니요`를 입력하거나 표시된 응답 버튼을 누릅니다.
- 관제는 현재 조립 단계·필요 공구·정지 상태를 기준으로 판단합니다. UI의 참고 맥락으로 실행 조건을 덮어쓰지 않습니다.
- 한 메시지의 해석 결과는 기존 관제 계약대로 명령 하나입니다. 여러 공구·여러 명령을 한 번에 자동 분할 실행하지 않습니다.
- 메시지는 최대 4,000자이며 전송 기록은 최대 10개 문답과 새 메시지를 총 16,000자로 제한합니다.
- 화면의 **작업 완료**도 `DONE`을 요청하며, 조립 단계는 관제 상태를 표시합니다. 관리자 호출 버튼은 여전히 연결 전 예시입니다.

## 코드 구성

- `app/components/work-footer.tsx`: 하단 안내·기존 버튼·대화 UI
- `app/lib/chat/use-assistant-chat.ts`: 대화 기록·전송·오류·요청 취소 관리
- `app/lib/chat/protocol.ts`: 요청 타입, 대화 검증, 전송 맥락 길이 제한
- `app/lib/control/commands.ts`: 명령 목록·채팅 요청 변환·관제 접수 응답 문구
- `app/lib/control/client.ts`: FastAPI 명령 전송 (자동 재전송 없음)
- `app/api/chat/route.ts`: 요청 검증·저장·명령 전송
- `app/lib/chat/control-fallback.ts`, `openai.ts`: 관제 명령 미인식 시 기존 GPT-4o 일반 답변
- `app/lib/chat/hands-context.ts`: 손 관측 모듈. 현재 명령·대체 답변 경로에서는 호출하지 않음
- `app/components/voice-command.tsx`: 대시보드 음성 UI (데스크톱/모바일)
- `app/lib/voice/use-voice-session.ts`: 대시보드에서 한 번 실행하는 공용 마이크 상태 관리
- `app/lib/voice/whisper-session.ts`: 녹음, 음량 감지, 전송 순서, 무음 종료, 장치 해제
- `app/api/voice/transcribe/route.ts`: 서버 전용 OpenAI Whisper 호출
- `app/lib/voice/conversation.ts`: 호출어 판별과 대화 타입
- `app/lib/voice/conversation-store.ts`: 기록 저장 경계. DB 연결 시 `saveConversation`과 `getConversations`를 서버 API 호출로 교체

DB는 연결하지 않았습니다. 현재 저장 키는 `rokey.voice.conversations.v1`이며, 기록은 현재 브라우저에만 남습니다. 저장 실패 시 메모리에 기록을 유지하고 재시도 버튼을 표시합니다. API 라우트는 로컬 사용을 전제로 하며 외부 공개 전 인증과 사용량 제한을 추가해야 합니다.

OpenAI 공식 문서상 `whisper-1`은 2027-02-26 종료 예정입니다. 현재 구현은 요청한 모델을 그대로 사용합니다.
공식 API: https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create/

## 검증

Node.js 22.13 이상에서 외부 API/실제 마이크 없이 모의 녹음과 응답으로 테스트합니다.

```bash
node --test tests/chat.test.mjs
npx tsc --noEmit
```

대화 테스트는 가짜 환경변수와 모의 OpenAI 응답만 사용합니다. 실제 환경 파일이나 API 키를 읽지 않고 요청 형식·문답 맥락·오류 처리·하단 컴포넌트 표시를 검증합니다.

카메라 영상의 유선 직접 UDP/토픽 자동 선택은 FastAPI가 담당하며 Next.js의 영상 조회 URL은 바뀌지 않습니다.
direct_udp는 유선 직접 수신을 뜻하고, ros_topic은 토픽 수신을 뜻합니다. 명령 채팅에는 영상·손 검출 결과를 첨부하지 않습니다.
직접 영상이 없는 유선 환경에서도 토픽으로 복귀할 수 있으므로 ros_topic만 보고 Wi-Fi라고 단정하지 않습니다.

직접 유선 영상은 마지막 프레임 ID 이후의 새 JPEG를 기다려 도착 즉시 표시하며 15FPS로 제한하지 않습니다.
토픽 영상만 최대 15FPS로 조회합니다. 새 영상 대기 API의 204 응답에서는 현재 영상을 유지합니다.

## MongoDB 채팅 기록

Atlas **프로젝트 이름은 데이터베이스 이름이나 연결 문자열과 다릅니다.**
사용할 클러스터의 Connect → Drivers에서 연결 문자열을 확인하고 프로젝트 루트의
`.env.local`에 설정합니다. 이 파일은 Git에서 제외되어 있습니다.

```dotenv
MONGODB_URI=mongodb+srv://<db-user>:<url-encoded-password>@<cluster-host>/?retryWrites=true&w=majority
MONGODB_DB_NAME=rokey10-cobot2
```

`MONGODB_DB_NAME`은 실제 사용할 DB 이름입니다. 위 이름은 예시이며 기존 DB가 있으면 그 이름을 사용하세요.
Atlas Database Access에서 해당 DB에 읽기/쓰기 권한이 있는 사용자를 준비하고,
Network Access에는 Next.js 서버가 실행되는 PC/서버의 공인 IP를 허용합니다.
환경변수 변경 후 `npm run dev`를 재시작합니다. 연결 문자열이나 비밀번호를 브라우저 코드에 넣지 마세요.

채팅의 **보내기/Enter**로 확정한 질문을 먼저 `chat` 컬렉션에 기록하고,
관제 접수 응답이 오면 같은 문서에 답변을 추가합니다. 첫 저장 시 DB와 컬렉션이 없으면 생성됩니다.
한 문서는 질문/답변 한 쌍입니다. 이전 대화 전체를 매번 중복 저장하지 않습니다.

저장 필드:
- `_id`: 전송 요청 UUID (같은 질문 재시도 시 재사용하여 중복 방지)
- `sessionId`: 화면에서 이어지는 대화 구분 UUID
- `messages`: 확정한 사용자 메시지와 완료된 assistant 응답
- `status`: `queued`, `pending`, `completed`, `failed`
- `context`: 질문 시점의 UI 작업 단계
- `model`, `createdAt`, `updatedAt`
- 실패 시 `errorStatus`: 상태 코드. 키와 외부 오류 원문은 기록하지 않음

DB 저장 실패 시 전송 성공으로 표시하지 않고 입력 내용을 유지합니다.
요청 처리가 실패하면 질문은 `failed`로 남으며, 동일 요청 재시도는 같은 문서를 사용합니다.
이미 답변 저장이 완료된 요청은 저장된 답변을 반환하고 명령을 다시 전송하지 않습니다.
처리 중 중복 요청은 차단하며, 비정상 종료된 요청은 90초 뒤 다시 처리할 수 있습니다.

마이크 대기·전송 전 음성 초안은 **MongoDB에 저장하지 않습니다.** 기존 음성 대화의 브라우저 임시 저장과
MongoDB 채팅 저장은 별개입니다. 화면의 **대화 지우기**는 화면 내역만 지우며 MongoDB 기록을 삭제하지 않습니다.
DB 연결 정보가 없으면 실제 저장 검증은 진행할 수 없습니다.

## 채팅에서 관제 명령 전달

통신 경로는 `채팅 보내기 → Next.js → FastAPI /api/command → 기존 rosbridge WebSocket → /work/job_command → 관제`입니다.
음성은 기존처럼 입력창에 표시되며, **보내기를 눌러야** 실행 요청이 전송됩니다.

명확한 단일 공구 요청은 `REQUEST_TOOL`, 전체 공구 정리는 `TIDY`, 명확한 정지는 `STOP`, 그 밖의 자연어는 `TEXT`로 보냅니다.
관제의 `work_voice` 해석 서비스가 필요하며 마이크 없이 해석 서비스만 실행할 수 있습니다. LLM은 관제의 기존 설정에 따릅니다.
임의의 ROS 서비스나 로봇 좌표를 실행하지 않습니다. HTTP 요청 계약은 FastAPI의 `schemas/control.py`에 있습니다.

| 명령 | 대상·동작 |
|---|---|
| `REQUEST_TOOL` | 공구 ID 지정, 공구 가져오기 |
| `TIDY` | 작업대 공구 탐색·정리 |
| `START_ASSEMBLY` | 조립 시작·초기 검사 |
| `END_ASSEMBLY` | 확인 질문 후 조립 종료·정리 |
| `DONE` | 현재 단계 완료 알림·검사 |
| `NEXT_GUIDE` | 현재 단계 안내 다시 출력 |
| `CANCEL` | 공구 ID 지정 시 해당 대기 작업, 빈 값이면 전체 대기 작업 취소 |
| `STOP` | 긴급 정지 서비스로 전달 |
| `RESUME` | 관제가 재개 조건 확인 |
| `PREFLIGHT` | 준비 상태 재점검 |
| `TEXT` | 자연어 해석·실행·되묻기 |
| `YES`, `NO` | 관제 확인 질문에 응답 |
| `CONFIRM_STEP` | 관리자 관제 화면 전용. 작업자 API는 `admin_only`로 거절 |

`.env.local`의 `FASTAPI_URL`을 기존 FastAPI 서버 주소로 설정합니다 (기본 `http://127.0.0.1:8000`).
**FastAPI와 Next.js를 모두 재시작**해야 합니다. FastAPI의 `ROSBRIDGE_URL`은 기존 관제 주소를 사용합니다.
관제·로봇·비전 구동과 공구 위치 설정은 기존 시스템 구성을 사용합니다.

- 관제 상태와 대기열은 0.5초 간격으로 조회합니다. 오래된 상태/연결 끊김에서는 공구 요청을 실행하지 않습니다.
- 실제 접수 응답이 오면 작업 번호를 표시합니다. **접수 성공은 실제 공구 전달 완료가 아닙니다.** 작업 진행과 완료는 관제 안내·상태에서 확인합니다.
- 공용 런치는 `handoff:=true`로 직접 손 전달을 사용합니다. 일반 런치에서 손 전달이 꺼져 있으면 기본 FETCH는 HOLD합니다.
- STOP은 관제 긴급 정지 API로 연결됩니다. 2초 이내 접수를 확인하지 못하면 물리 비상정지 안내를 표시합니다. 정지 후 자동 재개하지 않습니다.
- MongoDB `robotCommand`에 전송 전 상태와 접수 응답을 기록합니다. 같은 전송 요청은 DB 저장 실패, HTTP 시간 초과, 서버 재시작 후에도 자동으로 다시 실행하지 않습니다.
- `dispatching`만 남은 기록은 실행 여부를 모르는 상태입니다. 관제를 확인해야 하며 임의로 재전송하지 않습니다.
- 정지는 채팅에서도 DB 기록보다 먼저 전송합니다. 기록 실패가 정지 요청을 막지 않습니다. 다른 명령은 기존 중복 방지 기록을 사용합니다.
- `TEXT`의 `parsing` 응답 `job_id`는 `text_id`입니다. FastAPI는 `/work/text_result`에서 같은 ID·원문·`source: ui`의 결과를 최대 12초 기다립니다. `UNRECOGNIZED`만 GPT-4o로 전환하고, `REJECTED`·`PARSE_ERROR`·`IGNORED`·통신 오류·결과 시간 초과는 전환하지 않습니다. 결과가 접수 응답보다 먼저 도착해도 짝을 맞춥니다. 중간 안내 이력 전체를 영구 저장하는 기능은 포함하지 않습니다.
- 관제 담당자는 rosbridge의 `WEB_TOPICS` 허용 목록에 `/work/text_result`를 추가해야 합니다. `TextResult`가 추가된 `work_interfaces`를 빌드·source하고 rosbridge·관제·FastAPI·Next.js를 재시작합니다. 토픽이 차단되면 결과를 확인할 수 없어 일반 대화로 전환하지 않습니다.

```bash
node tests/control-commands.test.mjs
node tests/chat-control.test.mjs
node tests/chat-store.test.mjs
npx tsc --noEmit
```

실제 로봇 동작 시험은 수행하지 않았습니다. 테스트는 모의 HTTP/서비스 응답으로 실행합니다.

## 응답 한국어 음성 출력

채팅 응답을 받으면 화면에 표시하는 동일한 텍스트를 브라우저 내장 Web Speech API로 즉시 자동 출력합니다.
보내기를 누르거나 Enter로 전송한 뒤 답변이 도착하면 별도의 읽기 버튼 조작 없이 음성이 시작됩니다.
작업 완료·확인 응답 등 같은 채팅 경로로 들어온 답변도 동일하게 처리합니다.
관제 상태 갱신이나 화면 재렌더링은 답변 음성을 다시 시작하거나 중단하지 않습니다.
TTS용 API 키, 모델 다운로드, 별도 서버 설치가 필요하지 않습니다.

기기에 제공되는 한국어 음성을 선택하며 음질과 사용 가능한 음성은 브라우저·운영체제에 따라 다릅니다.
한국어 음성이 없으면 화면에서 설치를 안내합니다. 일부 음성은 온라인 엔진을 사용하므로 오프라인 동작 여부는 음성에 따라 다릅니다.
브라우저가 자동 음성 출력을 차단하면 사이트의 소리 설정을 확인하고 화면을 한 번 누른 뒤 메시지를 보냅니다.
이 앱은 TTS를 위해 OpenAI 또는 자체 서버 API를 호출하지 않습니다. 기존 Whisper 음성 인식은 별도입니다.

- 긴 답변은 짧은 문장으로 나누어 순서대로 읽습니다.
- 재생 중에는 마이크 음성 검출을 잠시 막고 재생 경계에 걸친 녹음은 버립니다.
- 새 질문을 보내거나 대화를 지우거나 화면을 벗어나면 이전 재생을 취소합니다.
- 출력 실패 시 텍스트 답변은 그대로 표시하고 별도 음성 오류 안내를 보여줍니다.

검증: `node tests/speech.test.mjs`, `node tests/chat-speech.test.mjs` (브라우저·HTTP 응답을 대체해 검증).
실제 스피커 출력은 브라우저에서 질문을 보내 답변이 표시될 때 자동으로 들리는지 확인합니다.

### 동작 중 추가 요청

로봇의 작업 수행 중이나 이전 채팅 요청의 접수 응답 대기 중에도 새 메시지를 입력하고 보낼 수 있습니다.
‘지금 하는 일’은 관제의 `current_job`, ‘다음 순서’의 대기 작업은 관제의 `queue`를 표시합니다.
접수 응답을 아직 받지 못한 HTTP 요청은 같은 영역의 ‘관제 접수 확인 중 / 전송 중’으로 구분합니다.
UI가 별도로 실행 순서를 결정하거나 관제 대기열에 없는 작업을 접수 완료로 표시하지 않습니다.
관제의 우선순위·안전 상태·허용 명령 검증과 동일 요청 중복 방지는 유지합니다.

공구 요청(`REQUEST_TOOL`)·정리(`TIDY`)는 관제가 허용하면 BUSY 상태에서도 대기열로 보냅니다.
FastAPI가 `robot_safety` 값만으로 이 두 접수 요청을 중복 차단하지 않습니다.
관제 STOPPED/CHECKING, 오래된 상태, 허용되지 않은 명령은 계속 차단하며, 관제·로봇의 실행 안전 검증을 변경하지 않습니다.
