import type { ControlReply, ControlRequest } from "../control/commands";
import { ChatServiceError, createChatReply } from "./openai";
import type { ChatRequest } from "./protocol";

// 미인식이 확정된 문장만 일반 대화로 전환한다. 안전 거절·접수 미확인·통신 장애는 전환하지 않는다.
export async function createControlFallback(
  input: ChatRequest, command: ControlRequest, result: ControlReply, signal: AbortSignal,
): Promise<string | null> {
  if (command.command !== "TEXT" || result.accepted || result.text_result !== "UNRECOGNIZED" || result.reason !== "unrecognized_command") return null;
  const apiKey = process.env.OPENAI_API_KEY;
  if (!apiKey) throw new ChatServiceError(503, "관제가 명령을 찾지 못했어요. 일반 대화 응답을 위해 서버의 OPENAI_API_KEY를 설정해 주세요.");
  // 일반 질문에 손 검출을 붙이지 않는다. 제어 권한이 없는 기존 대화 모듈만 사용한다.
  return createChatReply(input, apiKey, signal);
}
