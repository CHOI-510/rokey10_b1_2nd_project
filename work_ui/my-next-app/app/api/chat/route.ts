import { parseToolRequest, describeControlReply } from "../../lib/control/commands";
import { dispatchTool } from "../../lib/control/client";
import { randomUUID } from "node:crypto";
import { beginChatRecord, ChatStorageError } from "../../lib/chat/chat-store";
import { fetchHandsContext } from "../../lib/chat/hands-context";
import { ChatServiceError, createChatReply } from "../../lib/chat/openai";
import { MAX_REQUEST_BYTES, parseChatRequest } from "../../lib/chat/protocol";

function error(message: string, status: number) {
  return Response.json({ error: message }, { status, headers: { "Cache-Control": "no-store" } });
}

export async function POST(request: Request) {
  const startedAt = Date.now();
  let stage = "request";
  let handsMs = 0;
  let record: Awaited<ReturnType<typeof beginChatRecord>> | undefined;
  const origin = request.headers.get("origin");
  if (origin && origin !== new URL(request.url).origin) return error("허용되지 않은 요청입니다.", 403);
  if (request.headers.get("content-type")?.split(";")[0].trim() !== "application/json") return error("JSON 형식으로 요청해 주세요.", 415);
  if (Number(request.headers.get("content-length")) > MAX_REQUEST_BYTES) return error("대화 내용이 너무 길어요.", 413);
  try {
    // 실제 수신량도 제한해 Content-Length가 없는 요청을 처리한다.
    const reader = request.body?.getReader();
    if (!reader) return error("대화 내용을 보내 주세요.", 400);
    const chunks: Uint8Array[] = [];
    let size = 0;
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        size += value.byteLength;
        if (size > MAX_REQUEST_BYTES) {
          await reader.cancel();
          return error("대화 내용이 너무 길어요.", 413);
        }
        chunks.push(value);
      }
    } finally { reader.releaseLock(); }
    const bytes = new Uint8Array(size);
    let offset = 0;
    for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength; }
    let data: unknown;
    try { data = JSON.parse(new TextDecoder().decode(bytes)); }
    catch { return error("대화 요청 형식이 올바르지 않아요.", 400); }
    const input = parseChatRequest(data);
    if (!input) return error("질문과 대화 기록의 형식 또는 길이를 확인해 주세요.", 400);
    const apiKey = process.env.OPENAI_API_KEY;
    const ids = data as { requestId?: unknown; sessionId?: unknown };
    const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
    if ((ids.requestId !== undefined && (typeof ids.requestId !== "string" || !uuid.test(ids.requestId))) ||
        (ids.sessionId !== undefined && (typeof ids.sessionId !== "string" || !uuid.test(ids.sessionId)))) return error("대화 요청 번호 형식이 올바르지 않아요.", 400);
    stage = "mongodb";
    const requestId = ids.requestId as string ?? randomUUID();
    record = await beginChatRecord(requestId, ids.sessionId as string ?? randomUUID(), input);
    if (record.text) return Response.json({ text: record.text, saved: true }, { headers: { "Cache-Control": "no-store" } });
    const command = parseToolRequest(input.messages[input.messages.length - 1].content);
    if (command) {
      stage = "control";
      const result = await record.dispatch(command, () => dispatchTool(requestId, command));
      const text = describeControlReply(result);
      await record.complete(text);
      return Response.json({ text, saved: true, control: result }, { headers: { "Cache-Control": "no-store" } });
    }
    if (!apiKey) throw new ChatServiceError(503, "서버에 OPENAI_API_KEY를 설정한 뒤 Next.js 서버를 다시 시작해 주세요.");
    stage = "hands";
    const handsStartedAt = Date.now();
    const hands = await fetchHandsContext(request.signal);
    handsMs = Date.now() - handsStartedAt;
    stage = "openai";
    const text = await createChatReply(input, apiKey, request.signal, hands);
    stage = "mongodb";
    await record.complete(text);
    return Response.json({ text, saved: true }, { headers: { "Cache-Control": "no-store" } });
  } catch (cause) {
    if (record && !(cause instanceof ChatStorageError)) await record.fail(cause instanceof ChatServiceError ? cause.status : 502);
    if (cause instanceof ChatStorageError) {
      console.error("[chat:storage] " + JSON.stringify({ status: cause.status }));
      return error(cause.message, cause.status);
    }
    if (cause instanceof ChatServiceError) {
      // 키, 질문, 외부 오류 원문은 로그에 남기지 않는다.
      console.error("[chat] " + JSON.stringify({ stage, elapsedMs: Date.now() - startedAt, handsMs, status: cause.status, message: cause.message }));
      return error(cause.message, cause.status);
    }
    if (cause instanceof Error && cause.name === "TimeoutError") return error("AI 응답 대기 시간이 초과됐어요. 다시 시도해 주세요.", 504);
    return error("AI 연결에 실패했어요. 잠시 후 다시 시도해 주세요.", 502);
  }
}
