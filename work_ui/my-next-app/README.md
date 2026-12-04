# COBOT 작업 대시보드

Next.js App Router, React, Tailwind CSS로 구현한 반응형 작업 화면입니다.

## 실행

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

## GPT-4o 대화

하단의 **로키와 대화** 입력창에서 메시지를 보내면 서버의 `/api/chat`이 OpenAI Responses API의
`gpt-4o` 모델을 호출합니다. 기존 Whisper와 같은 `OPENAI_API_KEY` 환경변수를 사용하며 키는
서버에서만 접근합니다. 키나 환경변수를 바꿨다면 Next.js 개발 서버를 다시 시작하세요.

- Enter로 보내고 Shift+Enter로 줄을 바꿉니다. 이전 질문과 답변을 함께 전달해 후속 질문을 처리합니다.
- **최근 음성 불러오기**는 마지막 Whisper 인식 결과를 입력창에 가져옵니다. 내용을 확인한 후
  **보내기**를 눌러야 GPT-4o에 전달됩니다. 음성 기록을 자동으로 다시 전송하지 않습니다.
- 응답 대기 중에는 중복 전송을 막고, 실패하면 입력을 유지해 다시 보낼 수 있습니다.
- 질문은 최대 4,000자이며 API에는 최근 최대 10개 문답과 새 질문을 총 16,000자 이내로 전달합니다.
  화면의 대화는 페이지 메모리에만 보관하며 **대화 지우기** 또는 새로고침으로 초기화됩니다.
- UI의 현재 조립 단계와 중지·완료 상태를 참고 정보로 전달합니다. 서버는 FASTAPI_URL의 `/api/hands`도 조회해
  최신 손 검출 결과(좌우·펼침/주먹/판단 불가·카메라 상태)를 함께 제공합니다. 만료되거나 조회에 실패하면
  현재 손 상태를 확인할 수 없다고 답합니다. 원본 카메라 영상이나 음성 파일은 이 대화 API로 보내지 않습니다.
- 기존 **다 했어**, **관리자 호출** 버튼의 UI 동작은 유지합니다. 대화 답변은 로봇 명령을 실행하거나
  해당 버튼을 자동으로 조작하지 않습니다.

공식 문서: [Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create),
[GPT-4o](https://developers.openai.com/api/docs/models/gpt-4o).

## 코드 구성

- `app/components/work-footer.tsx`: 하단 안내·기존 버튼·대화 UI
- `app/lib/chat/use-assistant-chat.ts`: 대화 기록·전송·오류·요청 취소 관리
- `app/lib/chat/protocol.ts`: 요청 타입, 대화 검증, 전송 맥락 길이 제한
- `app/lib/chat/hands-context.ts`: FastAPI에서 최신 손 관측을 서버가 조회하고 유효성을 검사
- `app/lib/chat/openai.ts`: 서버 전용 GPT-4o 요청과 응답 추출
- `app/api/chat/route.ts`: 요청 검증과 서버 환경변수를 사용하는 대화 API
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
채팅 LLM에는 카메라별 transport도 전달합니다. direct_udp는 유선 직접 수신을 뜻하고, ros_topic은 토픽 수신을 뜻합니다.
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
LLM 답변이 오면 같은 문서에 답변을 추가합니다. 첫 저장 시 DB와 컬렉션이 없으면 생성됩니다.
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
LLM이 실패하면 질문은 `failed`로 남으며, 동일 요청 재시도는 같은 문서를 사용합니다.
이미 답변 저장이 완료된 요청은 저장된 답변을 반환하고 LLM을 다시 호출하지 않습니다.
처리 중 중복 요청은 차단하며, 비정상 종료된 요청은 90초 뒤 다시 처리할 수 있습니다.

마이크 대기·전송 전 음성 초안은 **MongoDB에 저장하지 않습니다.** 기존 음성 대화의 브라우저 임시 저장과
MongoDB 채팅 저장은 별개입니다. 화면의 **대화 지우기**는 화면 내역만 지우며 MongoDB 기록을 삭제하지 않습니다.
DB 연결 정보가 없으면 실제 저장 검증은 진행할 수 없습니다.

## 채팅에서 공구 가져오기 요청

통신 경로는 `채팅 보내기 → Next.js → FastAPI /api/command → 기존 rosbridge WebSocket → /work/job_command → 관제 FETCH`입니다.
음성은 기존처럼 입력창에 표시되며, **보내기를 눌러야** 실행 요청이 전송됩니다.

명확한 단일 공구 요청만 `REQUEST_TOOL`로 변환합니다. 예: `드라이버 가져와`, `드라이버 꺼내줘`, `드라이버를 가져와 줘`.
드라이버·망치·스패너/렌치·커터를 지원합니다. 질문, 인용, 부정문, 복합 명령은 이 실행 경로에 보내지 않고 기존 LLM 대화로 처리합니다.
LLM 출력으로 임의의 ROS 서비스나 로봇 좌표를 실행하지 않습니다.

`.env.local`의 `FASTAPI_URL`을 기존 FastAPI 서버 주소로 설정합니다 (기본 `http://127.0.0.1:8000`).
**FastAPI와 Next.js를 모두 재시작**해야 합니다. FastAPI의 `ROSBRIDGE_URL`은 기존 관제 주소를 사용합니다.
관제·로봇·비전 구동과 공구 위치 설정은 기존 시스템 구성을 사용합니다.

- 관제 상태와 대기열은 0.5초 간격으로 조회합니다. 오래된 상태/연결 끊김에서는 공구 요청을 실행하지 않습니다.
- 실제 접수 응답이 오면 작업 번호를 표시합니다. **접수 성공은 실제 공구 전달 완료가 아닙니다.** 작업 진행과 완료는 관제 안내·상태에서 확인합니다.
- 기본 FETCH는 기존 관제 설정의 트레이로 전달합니다. 작업자 손 전달은 기존 시스템의 `handoff:=true` 구성에 따릅니다.
- STOP은 관제 긴급 정지 API로 연결됩니다. 2초 이내 접수를 확인하지 못하면 물리 비상정지 안내를 표시합니다. 정지 후 자동 재개하지 않습니다.
- MongoDB `robotCommand`에 전송 전 상태와 접수 응답을 기록합니다. 같은 전송 요청은 DB 저장 실패, HTTP 시간 초과, 서버 재시작 후에도 자동으로 다시 실행하지 않습니다.
- `dispatching`만 남은 기록은 실행 여부를 모르는 상태입니다. 관제를 확인해야 하며 임의로 재전송하지 않습니다.
- 작업 완료/단계 선택/관리자 호출은 기존 UI 예시 동작입니다. 이번 연결은 채팅의 공구 요청과 STOP에 적용됩니다.

```bash
node tests/control-commands.test.mjs
node tests/chat-store.test.mjs
npx tsc --noEmit
```

실제 로봇 동작 시험은 수행하지 않았습니다. 테스트는 모의 HTTP/서비스 응답으로 실행합니다.
