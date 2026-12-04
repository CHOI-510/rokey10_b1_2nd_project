export type ToolRequest =
  | { command: "REQUEST_TOOL"; item_id: "screwdriver" | "hammer" | "wrench" | "cutter"; text: string }
  | { command: "TIDY"; item_id: ""; text: string };

export const COMMAND_LABELS = {
  REQUEST_TOOL: "공구 요청", TIDY: "공구 정리 요청", START_ASSEMBLY: "조립 시작 요청",
  END_ASSEMBLY: "조립 종료 요청", DONE: "조립 검사 요청", NEXT_GUIDE: "현재 단계 안내 요청",
  CANCEL: "대기 작업 취소 요청", STOP: "정지 요청", RESUME: "재개 요청",
  PREFLIGHT: "준비 상태 점검 요청", TEXT: "문장 해석 요청", YES: "확인 응답",
  NO: "거절 응답", CONFIRM_STEP: "관리자 수동 통과 요청",
} as const;
export type CommandName = keyof typeof COMMAND_LABELS;
export type ControlRequest = { command: CommandName; item_id: string; text: string };

// 문장 해석은 관제의 기존 키워드·LLM 경로에 맡겨 현재 단계와 확인 질문을 함께 판단한다.
export function createControlRequest(text: string): ControlRequest {
  const normalized = text.trim().replace(/^(?:로키(?:야)?[,\s]+)/, "").replace(/[.!。！]+$/, "").trim();
  if (/^(?:STOP|멈춰|멈춰줘|멈춰\s*주세요|정지|정지해|정지해줘|긴급\s*정지|스톱|스탑)$/i.test(normalized)) {
    return { command: "STOP", item_id: "", text };
  }
  const tool = parseToolRequest(text);
  if (tool) return tool;
  // 명령 이름을 직접 입력한 경우도 지원한다. 대상 공구는 자연어 또는 HTTP item_id로 지정한다.
  if (Object.hasOwn(COMMAND_LABELS, normalized) && normalized !== "REQUEST_TOOL") {
    return { command: normalized as CommandName, item_id: "", text };
  }
  return { command: "TEXT", item_id: "", text };
}

// 명확한 단일 공구 요청만 바로 변환한다. 나머지는 관제 TEXT 해석 경로에서 판단한다.
export function parseToolRequest(text: string): ToolRequest | null {
  const normalized = text.trim().replace(/[.!。！]+$/, "").trim();
  // 정리는 관제의 작업대 공구 탐색으로 보낸다. 특정 공구만 정리하는 요청은 전체 정리로 바꾸지 않는다.
  if (/^(?:로키(?:야)?[,\s]+)?(?:(?:작업대(?:\s*위)?(?:의|에\s*있는)?\s*)?공구(?:들)?(?:를|을)?\s*(?:(?:확인하고|확인해서|찾아서)\s*)?)?정리(?:해\s*줘|해\s*주세요|해|\s*부탁해|\s*부탁해요)$/u.test(normalized)) {
    return { command: "TIDY", item_id: "", text };
  }
  const match = /^(?:로키(?:야)?[,\s]+)?(십자\s*드라이버|스크류\s*드라이버|드라이버|망치|해머|몽키\s*스패너|몽키|스패너|렌치|커터칼|커터|칼|screwdriver|hammer|wrench|cutter)(?:를|을)?\s*(?:가져와\s*줘|가져다\s*줘|가져와|가져다주세요|가져다\s*주세요|가져\s*주세요|꺼내\s*줘|꺼내\s*주세요|꺼내줘|줘|주세요|건네\s*줘|건네\s*주세요)$/i.exec(normalized);
  if (!match) return null;
  const tool = match[1].replace(/\s/g, "").toLowerCase();
  const item_id = /드라이버|screwdriver/.test(tool) ? "screwdriver" : /망치|해머|hammer/.test(tool) ? "hammer" : /몽키|스패너|렌치|wrench/.test(tool) ? "wrench" : "cutter";
  return { command: "REQUEST_TOOL", item_id, text };
}

export type ControlReply = { accepted: boolean; reply: string; job_id: string; reason: string; text_result?: string; command?: string; text_id?: string };
export const UNKNOWN_REPLY: ControlReply = { accepted: false, reply: "unknown", job_id: "", reason: "acknowledgement_unknown" };

export function describeControlReply(result: ControlReply, command?: ControlRequest): string {
  const request = COMMAND_LABELS[command?.command ?? "REQUEST_TOOL"];
  if (command?.command === "STOP") return result.accepted
    ? "관제에 정지를 요청했습니다. 로봇이 멈췄는지 확인해 주세요."
    : "STOP 이 관제에 전달됐는지 확인하지 못했어요. 물리 비상정지를 누르세요!";
  if (result.reply === "unknown") return "관제에 요청이 접수됐는지 확인하지 못했습니다. 중복 동작을 피하기 위해 자동 재전송하지 않습니다. 관제 상태를 확인해 주세요.";
  if (result.accepted) {
    if (result.reply === "parsing") return "관제가 문장을 접수해 해석 중입니다. 아래 관제 안내에서 실행 결과나 확인 질문을 확인해 주세요.";
    if (result.reason === "confirm") return "관제가 확인을 요청했습니다. 아래 관제 질문에 네 또는 아니요로 답해 주세요.";
    if (result.text_result === "EXECUTED") {
      const label = result.command && Object.hasOwn(COMMAND_LABELS, result.command) ? COMMAND_LABELS[result.command as CommandName] : "명령";
      return `관제가 ${label}을 처리했습니다.${result.job_id ? ` 작업 번호: ${result.job_id}.` : ""} 실제 동작 완료 여부는 관제 안내에서 확인해 주세요.`;
    }
    const completion = command?.command === "TIDY" ? "정리" : command?.command === "REQUEST_TOOL" || !command ? "전달" : "작업";
    return `관제가 ${request}을 접수했습니다.${result.job_id ? ` 작업 번호: ${result.job_id}.` : ""} 실제 ${completion} 완료는 관제 상태에서 확인해 주세요.`;
  }
  const reasons: Record<string, string> = {
    disconnected: "관제 연결이 끊겼거나 상태가 오래되어 요청을 보내지 않았습니다.",
    admin_only: "수동 단계 통과는 관리자 관제 화면에서만 할 수 있습니다.",
    command_not_allowed: "관제가 현재 상태에서 이 명령을 허용하지 않습니다. 관제 안내를 확인해 주세요.",
    robot_not_safe: "로봇 안전 상태 때문에 동작 요청을 보내지 않았습니다. 관제 안내를 확인해 주세요.",
    parser_unavailable: "관제의 문장 해석기가 응답하지 않습니다. 연결 상태를 확인하거나 버튼을 사용해 주세요.",
    text_ignored: "정지 또는 확인 질문 변경으로 이전 요청이 무시됐습니다. 현재 관제 안내를 확인해 주세요.",
  };
  return reasons[result.reason] ?? `관제가 ${request}을 거절했습니다.${result.reason ? ` 사유: ${result.reason}` : ""}`;
}
