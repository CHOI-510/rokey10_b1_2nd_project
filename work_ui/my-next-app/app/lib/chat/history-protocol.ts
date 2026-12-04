import type { ChatMessage } from "./protocol";

export type ChatHistoryEntry = {
  id: string;
  title: string;
  createdAt: string | null;
  status: string;
  messages: ChatMessage[];
};
