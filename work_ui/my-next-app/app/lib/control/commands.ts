export type ToolRequest = { command: "REQUEST_TOOL"; item_id: "screwdriver" | "hammer" | "wrench" | "cutter"; text: string };

// 실행 의도가 명확한 단일 공구 요청만 허용한다. 질문·인용·부정·복수 명령은 LLM 대화로 남긴다.
export function parseToolRequest(text: string): ToolRequest | null {
  const normalized = text.trim().replace(/[.!。！]+$/, "").trim();
  const match = /^(?:로키(?:야)?[,\s]+)?(십자\s*드라이버|스크류\s*드라이버|드라이버|망치|해머|몽키\s*스패너|몽키|스패너|렌치|커터칼|커터|칼|screwdriver|hammer|wrench|cutter)(?:를|을)?\s*(?:가져와\s*줘|가져다\s*줘|가져와|가져다주세요|가져다\s*주세요|가져\s*주세요|꺼내\s*줘|꺼내\s*주세요|꺼내줘|줘|주세요|건네\s*줘|건네\s*주세요)$/i.exec(normalized);
  if (!match) return null;
  const tool = match[1].replace(/\s/g, "").toLowerCase();
  const item_id = /드라이버|screwdriver/.test(tool) ? "screwdriver" : /망치|해머|hammer/.test(tool) ? "hammer" : /몽키|스패너|렌치|wrench/.test(tool) ? "wrench" : "cutter";
  return { command: "REQUEST_TOOL", item_id, text };
}

export type ControlReply = { accepted: boolean; reply: string; job_id: string; reason: string };
export const UNKNOWN_REPLY: ControlReply = { accepted: false, reply: "unknown", job_id: "", reason: "acknowledgement_unknown" };

export function describeControlReply(result: ControlReply): string {
  if (result.accepted) return `관제가 공구 요청을 접수했습니다.${result.job_id ? ` 작업 번호: ${result.job_id}.` : ""} 실제 전달 완료는 관제 상태에서 확인해 주세요.`;
  if (result.reply === "unknown") return "관제에 요청이 접수됐는지 확인하지 못했습니다. 중복 동작을 피하기 위해 자동 재전송하지 않습니다. 관제 상태를 확인해 주세요.";
  return result.reason === "disconnected" ? "관제 연결이 끊겼거나 상태가 오래되어 공구 요청을 보내지 않았습니다." : "관제가 현재 상태에서 공구 요청을 허용하지 않았습니다. 정지·안전 상태와 관제 화면을 확인해 주세요.";
}
