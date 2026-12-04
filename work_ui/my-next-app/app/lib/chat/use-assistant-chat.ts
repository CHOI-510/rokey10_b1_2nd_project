"use client";

import { useEffect, useRef, useState } from "react";
import { buildChatHistory, MAX_MESSAGE_LENGTH, type ChatMessage, type WorkContext } from "./protocol";

type ResponseSpeech = { speak: (text: string) => void; stop: () => void };
type PendingRequest = { id: string; text: string };
type Turn = { id: string; text: string; reply?: string };

export function useAssistantChat(context: WorkContext, speech: ResponseSpeech) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pendingRequests, setPendingRequests] = useState<PendingRequest[]>([]);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const requests = useRef(new Map<string, AbortController>());
  const inFlight = useRef(new Set<string>());
  const turns = useRef<Turn[]>([]);
  const completedHistory = useRef<ChatMessage[]>([]);
  const sessionId = useRef<string | null>(null);
  const retries = useRef(new Map<string, { payload: string; requestId: string }>());
  const disposed = useRef(false);

  useEffect(() => {
    disposed.current = false;
    return () => { disposed.current = true; requests.current.forEach((controller) => controller.abort()); };
  }, []);

  async function send(text: string): Promise<boolean> {
    text = text.trim();
    if (!text || disposed.current) return false;
    if (text.length > MAX_MESSAGE_LENGTH) { setError(`질문은 ${MAX_MESSAGE_LENGTH}자 이내로 입력해 주세요.`); return false; }
    const key = JSON.stringify({ text, context });
    if (inFlight.current.has(key)) { setError("같은 요청을 이미 전달 중이에요. 접수 결과를 기다려 주세요."); return false; }
    // 다른 응답이 먼저 도착해도 실패한 요청은 원래 전송 번호와 본문으로 재시도한다.
    const attempt = retries.current.get(key) ?? {
      payload: JSON.stringify({ messages: buildChatHistory(completedHistory.current, text), context }),
      requestId: crypto.randomUUID(),
    };
    retries.current.set(key, attempt);
    const controller = new AbortController();
    requests.current.set(attempt.requestId, controller);
    inFlight.current.add(key);
    turns.current = turns.current.filter((turn) => turn.id !== attempt.requestId);
    const turn: Turn = { id: attempt.requestId, text };
    turns.current.push(turn);
    speech.stop();
    setPendingRequests((current) => [...current, { id: attempt.requestId, text }]);
    setError("");
    setSaved(false);
    sessionId.current ??= crypto.randomUUID();
    try {
      const response = await fetch("/api/chat", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...JSON.parse(attempt.payload), sessionId: sessionId.current, requestId: attempt.requestId }),
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(90_000)]),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.error === "string" ? result.error : "요청을 전달하지 못했어요. 다시 시도해 주세요.");
      if (typeof result.text !== "string" || !result.text.trim()) throw new Error("응답이 비어 있어요. 다시 시도해 주세요.");
      if (disposed.current || controller.signal.aborted) return false;
      turn.reply = result.text;
      // 응답 도착 순서가 바뀌어도 문답을 서로 섞거나 기존 메시지를 덮어쓰지 않는다.
      const history: ChatMessage[] = turns.current.flatMap((item) => item.reply === undefined ? [] : [
        { role: "user" as const, content: item.text }, { role: "assistant" as const, content: item.reply },
      ]);
      completedHistory.current = history;
      setMessages(history);
      setSaved(result.saved === true);
      retries.current.delete(key);
      try { speech.speak(result.text); }
      catch { console.error("[chat:tts] 응답 음성 출력 시작 실패"); }
      return true;
    } catch (cause) {
      if (!disposed.current && !controller.signal.aborted) setError(`“${text}”: ${cause instanceof Error && cause.name === "TimeoutError" ? "응답 시간이 초과됐어요. 다시 보내 주세요." : cause instanceof Error ? cause.message : "연결에 실패했어요."}`);
      return false;
    } finally {
      requests.current.delete(attempt.requestId);
      inFlight.current.delete(key);
      if (!disposed.current) setPendingRequests((current) => current.filter((item) => item.id !== attempt.requestId));
    }
  }

  function clear() {
    if (requests.current.size) return;
    speech.stop();
    sessionId.current = null;
    retries.current.clear();
    turns.current = [];
    completedHistory.current = [];
    setSaved(false);
    setMessages([]);
    setError("");
  }

  return { messages, pendingRequests, pendingText: pendingRequests.map((item) => item.text).join("\n"), saved, busy: pendingRequests.length > 0, error, send, clear };
}
