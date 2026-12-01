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

// DB integration point: replace this implementation with your authenticated API call.
// Resolve only after persistence succeeds; callers retain the record on failure.
export async function saveConversation(record: Conversation): Promise<void> {
  const records = getConversations();
  localStorage.setItem(STORAGE_KEY, JSON.stringify([record, ...records.filter((item) => item.id !== record.id)]));
}
