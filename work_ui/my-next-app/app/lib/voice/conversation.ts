export const SILENCE_MS = 5_000;
export const WAKE_WORD = /(?:하이[\s,.!?]*로키|hi[\s,.!?]*rokey)/iu;
export type EndReason = "silence" | "manual" | "error";
export type Conversation = {
  id: string;
  startedAt: string;
  endedAt: string;
  transcript: string;
  wakeWord: string;
  reason: EndReason;
};

// 호출어와 같은 발화에 포함된 명령까지 포함해 호출어 뒤의 내용만 반환한다.
export function detectWakeWord(text: string) {
  const match = WAKE_WORD.exec(text);
  return match ? { wakeWord: match[0], command: text.slice(match.index + match[0].length).replace(/^[\s,.!?]+/, "").trim() } : null;
}
