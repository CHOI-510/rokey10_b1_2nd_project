# /work/text_result : JobCommand(TEXT) 문장을 해석한 결과. 문장 하나마다 한 번 (화면·음성이 결과를 알 수 있게)
# JobCommand(TEXT) 응답은 바로 reply=parsing, job_id=text_id 로 온다 (해석은 LLM 때문에 따로 실행).
# 해석이 끝나면 같은 text_id 로 이 메시지가 나간다.
builtin_interfaces/Time stamp
string text_id          # JobCommand(TEXT) 응답의 job_id
string source           # cli / ui / voice / admin
string text
string result           # EXECUTED(명령 실행·접수) / CONFIRM(되물음, confirm_question) / REJECTED(명령은 알아들었지만 지금 못 함)
                        # UNRECOGNIZED(명령을 못 찾음) / PARSE_ERROR(해석기 응답 없음) / IGNORED(STOP·질문 바뀜으로 버림)
string command          # 해석된 명령 (UNRECOGNIZED·PARSE_ERROR 면 '')
string item_id
string method           # KEYWORD / LLM
string job_id           # EXECUTED 로 작업이 등록됐으면 그 작업 ID
string reason           # UNRECOGNIZED 면 unrecognized_command, REJECTED 면 관제가 거절한 이유
