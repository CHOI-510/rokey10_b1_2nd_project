import { UNKNOWN_REPLY, type ControlReply, type ControlRequest } from "./commands";

export function controlUrl(path: string) {
  return `${(process.env.FASTAPI_URL || "http://127.0.0.1:8000").replace(/\/$/, "")}${path}`;
}

// 실제 동작 명령은 타임아웃이나 연결 오류가 나도 자동 재전송하지 않는다.
export async function dispatchCommand(requestId: string, command: ControlRequest): Promise<ControlReply> {
  try {
    const response = await fetch(controlUrl("/api/command"), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...command, request_id: requestId }),
      signal: AbortSignal.timeout(command.command === "TEXT" ? 16_000 : 5000), cache: "no-store",
    });
    if (!response.ok) return UNKNOWN_REPLY;
    const result = await response.json();
    if (typeof result.accepted !== "boolean" || !["reply", "job_id", "reason"].every((key) => typeof result[key] === "string")) return UNKNOWN_REPLY;
    return result;
  } catch { return UNKNOWN_REPLY; }
}
