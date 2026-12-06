# 작업자 UI 인수인계

작업자 화면은 Next.js, ROS 연동과 영상은 FastAPI가 담당합니다. 작업 순서와 단계 판정은 관제가 관리합니다.

| 기능 | 현재 경로 |
|---|---|
| 관제 상태 | 브라우저의 Next.js `/api/control/status` → FastAPI `/api/status` → rosbridge의 `/work/control_status` |
| STOP | Next.js `/api/control/stop` → FastAPI `/api/stop` → `/work/emergency_stop` |
| 채팅 명령 | Next.js `/api/chat` → FastAPI `/api/command` → `JobCommand(TEXT)` → `/work/text_result` |
| 미인식 문장 | `UNRECOGNIZED`일 때 Next.js에서 GPT-4o 일반 답변 |
| 음성 | Next.js `/api/voice/transcribe`에서 Whisper 전사, 브라우저에서 음성 재생 |
| 영상 | Next.js 프록시 → FastAPI `/api/cameras`와 JPEG 프레임 API |
| 기록 | Next.js 채팅은 `chat`, 작업과 이벤트는 `task_results`와 `event_logs` |

`ControlStatus`의 `state`, `hold_reason`, `allowed_commands`, `resume_ready`, 조립 단계와 안내 필드를 사용합니다.
상태가 오래되면 연결 끊김을 표시하고 STOP 요청의 응답 여부를 따로 확인합니다. `CONFIRM_STEP`은 관리자 GUI에서만 사용합니다.

공구 손 전달은 관제가 `work_hand`, `work_vision`, `work_robot`을 호출합니다.
`work_hand`는 보조 영상을 FastAPI에서 읽습니다. 웹용 `/api/hands`는 외부 관측 호환 경로이며 현재 채팅이나 공구 전달에서 호출하지 않습니다.

- 실행·환경변수와 HTTP 계약은 [웹 UI](../work_ui/README.md)와 [FastAPI](../work_ui/fast_api/README.md)를 참고합니다.
- 채팅·마이크·브라우저 재생은 [Next.js](../work_ui/my-next-app/README.md)를 참고합니다.
- ROS 메시지와 정지·재개는 [인터페이스](INTERFACES.md)를 참고합니다.
