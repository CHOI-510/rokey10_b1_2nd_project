import { ChatServiceError, createChatReply } from "../../lib/chat/openai";
import { MAX_REQUEST_BYTES, parseChatRequest } from "../../lib/chat/protocol";

function error(message: string, status: number) {
  return Response.json({ error: message }, { status, headers: { "Cache-Control": "no-store" } });
}

export async function POST(request: Request) {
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
    if (!apiKey) return error("서버에 OPENAI_API_KEY를 설정한 뒤 Next.js 서버를 다시 시작해 주세요.", 503);
    const text = await createChatReply(input, apiKey, request.signal);
    return Response.json({ text }, { headers: { "Cache-Control": "no-store" } });
  } catch (cause) {
    if (cause instanceof ChatServiceError) return error(cause.message, cause.status);
    if (cause instanceof Error && cause.name === "TimeoutError") return error("AI 응답 대기 시간이 초과됐어요. 다시 시도해 주세요.", 504);
    return error("AI 연결에 실패했어요. 잠시 후 다시 시도해 주세요.", 502);
  }
}
