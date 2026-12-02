"use client";

import { useEffect, useRef, useState } from "react";
import { buildChatHistory, MAX_MESSAGE_LENGTH, type ChatMessage, type WorkContext } from "./protocol";

export function useAssistantChat(context: WorkContext) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pendingText, setPendingText] = useState("");
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);

  useEffect(() => () => request.current?.abort(), []);

  async function send(text: string): Promise<boolean> {
    text = text.trim();
    if (request.current || !text) return false;
    if (text.length > MAX_MESSAGE_LENGTH) { setError(`질문은 ${MAX_MESSAGE_LENGTH}자 이내로 입력해 주세요.`); return false; }
    const controller = new AbortController();
    request.current = controller;
    setPendingText(text);
    setError("");
    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: buildChatHistory(messages, text), context }),
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(40_000)]),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.error === "string" ? result.error : "AI와 대화하지 못했어요. 다시 시도해 주세요.");
      if (typeof result.text !== "string" || !result.text.trim()) throw new Error("AI 응답이 비어 있어요. 다시 시도해 주세요.");
      if (controller.signal.aborted) return false;
      setMessages([...messages, { role: "user", content: text }, { role: "assistant", content: result.text }]);
      return true;
    } catch (cause) {
      if (!controller.signal.aborted) setError(cause instanceof Error && cause.name === "TimeoutError" ? "응답 시간이 초과됐어요. 다시 보내 주세요." : cause instanceof Error ? cause.message : "AI 연결에 실패했어요.");
      return false;
    } finally {
      if (!controller.signal.aborted) setPendingText("");
      if (request.current === controller) request.current = null;
    }
  }

  function clear() {
    if (request.current) return;
    setMessages([]);
    setError("");
  }

  return { messages, pendingText, busy: Boolean(pendingText), error, send, clear };
}
