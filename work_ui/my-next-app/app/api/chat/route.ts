import { createControlRequest, describeControlReply } from "../../lib/control/commands";
import { dispatchCommand } from "../../lib/control/client";
import { randomUUID } from "node:crypto";
import { beginChatRecord, ChatStorageError } from "../../lib/chat/chat-store";
import { MAX_REQUEST_BYTES, parseChatRequest } from "../../lib/chat/protocol";
import { createControlFallback } from "../../lib/chat/control-fallback";
import { ChatServiceError } from "../../lib/chat/openai";

function error(message: string, status: number) {
  return Response.json({ error: message }, { status, headers: { "Cache-Control": "no-store" } });
}

export async function POST(request: Request) {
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
    const ids = data as { requestId?: unknown; sessionId?: unknown };
    const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
    if ((ids.requestId !== undefined && (typeof ids.requestId !== "string" || !uuid.test(ids.requestId))) ||
        (ids.sessionId !== undefined && (typeof ids.sessionId !== "string" || !uuid.test(ids.sessionId)))) return error("대화 요청 번호 형식이 올바르지 않아요.", 400);
    const requestId = ids.requestId as string ?? randomUUID();
    const command = createControlRequest(input.messages[input.messages.length - 1].content);
    // 정지는 DB 기록을 기다리지 않는다. 기록 실패도 이미 보낸 정지 응답을 가리지 않는다.
    if (command.command === "STOP") {
      const result = await dispatchCommand(requestId, command);
      const text = describeControlReply(result, command);
      let saved = false;
      try {
        record = await beginChatRecord(requestId, ids.sessionId as string ?? randomUUID(), input);
        await record.dispatch(command, async () => result);
        await record.complete(text);
        saved = true;
      } catch { console.error("[chat:storage] 정지 요청 기록 실패"); }
      return Response.json({ text, saved, control: result }, { headers: { "Cache-Control": "no-store" } });
    }
    record = await beginChatRecord(requestId, ids.sessionId as string ?? randomUUID(), input);
    if (record.text) return Response.json({ text: record.text, saved: true }, { headers: { "Cache-Control": "no-store" } });
    const result = await record.dispatch(command, () => dispatchCommand(requestId, command));
    const fallback = await createControlFallback(input, command, result, request.signal);
    const text = fallback ?? describeControlReply(result, command);
    await record.complete(text, fallback ? "gpt-4o" : "control");
    return Response.json({ text, saved: true, control: result }, { headers: { "Cache-Control": "no-store" } });
  } catch (cause) {
    if (record && !(cause instanceof ChatStorageError)) await record.fail(cause instanceof ChatServiceError ? cause.status : 502);
    if (cause instanceof ChatStorageError) {
      console.error("[chat:storage] " + JSON.stringify({ status: cause.status }));
      return error(cause.message, cause.status);
    }
    if (cause instanceof ChatServiceError) return error(cause.message, cause.status);
    return error("관제 요청을 처리하지 못했어요. 연결 상태를 확인해 주세요.", 502);
  }
}
