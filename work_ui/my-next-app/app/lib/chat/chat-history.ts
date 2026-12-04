import { getChatDatabase } from "../db/mongodb";
import type { ChatRecord } from "./chat-store";
import type { ChatHistoryEntry } from "./history-protocol";

export async function getRecentChatHistory(): Promise<ChatHistoryEntry[]> {
  const records = await (await getChatDatabase()).collection<ChatRecord>("chat")
    .find({}, { projection: { _id: 1, title: 1, messages: 1, status: 1, createdAt: 1 } })
    .sort({ createdAt: -1, _id: -1 }).limit(10).maxTimeMS(5000).toArray();
  // 연결 정보나 내부 해시를 제외하고 화면 표시에 필요한 항목만 반환한다.
  return records.map((record) => ({
    id: String(record._id),
    title: typeof record.title === "string" ? record.title : "작업 로봇 llm의 채팅기록",
    createdAt: record.createdAt instanceof Date && Number.isFinite(record.createdAt.getTime()) ? record.createdAt.toISOString() : null,
    status: typeof record.status === "string" ? record.status : "",
    messages: Array.isArray(record.messages) ? record.messages.filter((message) =>
      message && ["user", "assistant"].includes(message.role) && typeof message.content === "string"
    ).map(({ role, content }) => ({ role, content })) : [],
  }));
}
