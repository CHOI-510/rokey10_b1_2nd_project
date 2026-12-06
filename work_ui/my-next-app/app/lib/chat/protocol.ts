export const MAX_MESSAGE_LENGTH = 4000;
export const MAX_HISTORY_MESSAGES = 21;
export const MAX_HISTORY_LENGTH = 16000;
export const MAX_REQUEST_BYTES = 128 * 1024;

export type ChatMessage = { role: "user" | "assistant"; content: string };
export type WorkContext = { step: number; title: string; stopped: boolean; completed: boolean };
export type ChatRequest = { messages: ChatMessage[]; context: WorkContext };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function parseChatRequest(value: unknown): ChatRequest | null {
  if (!isRecord(value) || !Array.isArray(value.messages) || !isRecord(value.context)) return null;
  const { messages, context } = value;
  if (!messages.length || messages.length > MAX_HISTORY_MESSAGES || messages.length % 2 !== 1) return null;
  const parsed: ChatMessage[] = [];
  let total = 0;
  for (const [index, message] of messages.entries()) {
    const role = index % 2 === 0 ? "user" : "assistant";
    if (!isRecord(message) || message.role !== role || typeof message.content !== "string") return null;
    const content = message.content.trim();
    if (!content || content.length > MAX_MESSAGE_LENGTH) return null;
    total += content.length;
    parsed.push({ role, content });
  }
  if (total > MAX_HISTORY_LENGTH || typeof context.step !== "number" || !Number.isInteger(context.step) || context.step < 1 || context.step > 255 ||
      typeof context.title !== "string" || !context.title.trim() || context.title.length > 100 ||
      typeof context.stopped !== "boolean" || typeof context.completed !== "boolean") return null;
  return { messages: parsed, context: { step: context.step, title: context.title.trim(), stopped: context.stopped, completed: context.completed } };
}

export function buildChatHistory(history: ChatMessage[], text: string): ChatMessage[] {
  const messages: ChatMessage[] = [...history, { role: "user", content: text.trim() }];
  // 오래된 문답을 쌍으로 제외해 사용자 질문부터 시작하는 대화 순서를 유지한다.
  while (messages.length > 1 && (messages.length > MAX_HISTORY_MESSAGES || messages.reduce((sum, message) => sum + message.content.length, 0) > MAX_HISTORY_LENGTH)) {
    messages.splice(0, 2);
  }
  return messages;
}
