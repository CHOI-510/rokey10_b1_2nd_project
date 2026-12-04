"use client";

import { useEffect, useRef, useState } from "react";
import { buildChatHistory, MAX_MESSAGE_LENGTH, type ChatMessage, type WorkContext } from "./protocol";

type ResponseSpeech = { speak: (text: string) => void; stop: () => void };

export function useAssistantChat(context: WorkContext, speech: ResponseSpeech) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pendingText, setPendingText] = useState("");
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  const sessionId = useRef<string | null>(null);
  const retry = useRef<{ payload: string; requestId: string } | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => () => request.current?.abort(), []);

  async function send(text: string): Promise<boolean> {
    text = text.trim();
    if (request.current || !text) return false;
    if (text.length > MAX_MESSAGE_LENGTH) { setError(`질문은 ${MAX_MESSAGE_LENGTH}자 이내로 입력해 주세요.`); return false; }
    speech.stop();
    const controller = new AbortController();
    request.current = controller;
    setPendingText(text);
    setError("");
    setSaved(false);
    sessionId.current ??= crypto.randomUUID();
    const payload = JSON.stringify({ messages: buildChatHistory(messages, text), context });
    if (retry.current?.payload !== payload) retry.current = { payload, requestId: crypto.randomUUID() };
    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...JSON.parse(payload), sessionId: sessionId.current, requestId: retry.current.requestId }),
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(90_000)]),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.error === "string" ? result.error : "AI와 대화하지 못했어요. 다시 시도해 주세요.");
      if (typeof result.text !== "string" || !result.text.trim()) throw new Error("AI 응답이 비어 있어요. 다시 시도해 주세요.");
      if (controller.signal.aborted) return false;
      setSaved(result.saved === true);
      retry.current = null;
      setMessages([...messages, { role: "user", content: text }, { role: "assistant", content: result.text }]);
      // 화면에 추가하는 바로 그 응답을 즉시 읽는다. 관제 상태 갱신과 분리해 발화가 끊기지 않게 한다.
      try { speech.speak(result.text); }
      catch { console.error("[chat:tts] 응답 음성 출력 시작 실패"); }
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
    speech.stop();
    sessionId.current = null;
    retry.current = null;
    setSaved(false);
    setMessages([]);
    setError("");
  }

  return { messages, pendingText, saved, busy: Boolean(pendingText), error, send, clear };
}
