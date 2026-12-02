import type { Conversation } from "./conversation";

const STORAGE_KEY = "rokey.voice.conversations.v1";

export function getConversations(): Conversation[] {
  const value: unknown = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "[]");
  if (!Array.isArray(value) || !value.every((item) =>
    item && typeof item.id === "string" && typeof item.transcript === "string" &&
    typeof item.startedAt === "string" && typeof item.endedAt === "string" &&
    typeof item.wakeWord === "string" && ["silence", "manual", "error"].includes(item.reason))) {
    throw new Error("저장된 대화 기록 형식을 확인할 수 없어요.");
  }
  return value;
}

// DB 연결 지점: 인증된 API 호출로 이 구현을 교체한다.
// 저장이 성공한 뒤 완료하며, 실패하면 호출한 쪽에서 기록을 보관한다.
export async function saveConversation(record: Conversation): Promise<void> {
  const records = getConversations();
  localStorage.setItem(STORAGE_KEY, JSON.stringify([record, ...records.filter((item) => item.id !== record.id)]));
}
