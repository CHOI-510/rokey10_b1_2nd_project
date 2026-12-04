"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { getConversations, saveConversation } from "./conversation-store";
import type { Conversation } from "./conversation";
import { WhisperSession, type VoiceSnapshot } from "./whisper-session";
import { createVoiceInputBuffer, type VoiceInputUpdate } from "./voice-draft";

const initialSnapshot: VoiceSnapshot = { conversationId: null, status: "off", transcript: "", remaining: 5, pending: 0 };

// 대시보드에서 한 번만 호출하며, 데스크톱과 모바일 표시가 같은 마이크 세션을 공유한다.
export function useVoiceSession() {
  const [snapshot, setSnapshot] = useState(initialSnapshot);
  const [lastRecord, setLastRecord] = useState<Conversation | null>(null);
  const [saveStatus, setSaveStatus] = useState<"idle" | "saving" | "saved" | "failed">("idle");
  const [error, setError] = useState("");
  const session = useRef<WhisperSession | null>(null);
  const status = useRef(snapshot.status);
  const mounted = useRef(false);
  const inputBuffer = useRef(createVoiceInputBuffer());
  const outputPlaying = useRef(false);
  const setOutputPlaying = useCallback((playing: boolean) => {
    outputPlaying.current = playing;
    session.current?.setOutputPlaying(playing);
  }, []);
  const [inputUpdates, setInputUpdates] = useState<VoiceInputUpdate[]>([]);
  const acknowledgeInput = useCallback((ids: number[]) => {
    const consumed = new Set(ids);
    setInputUpdates((current) => current.filter((update) => !consumed.has(update.id)));
  }, []);

  useEffect(() => {
    mounted.current = true;
    // React Strict Mode의 정리 함수가 첫 자동 실행을 취소할 수 있도록 다음 실행 시점으로 미룬다.
    const automaticStart = setTimeout(() => {
      try {
        const record = getConversations()[0];
        if (record) { setLastRecord(record); setSaveStatus("saved"); }
      } catch { setError("브라우저 기록을 읽지 못했어요. 저장 공간과 브라우저 설정을 확인해 주세요."); }
      start();
    }, 0);
    return () => {
      clearTimeout(automaticStart);
      mounted.current = false;
      session.current?.dispose();
      session.current = null;
      status.current = "off";
    };
  }, []);

  async function persist(record: Conversation) {
    if (mounted.current) setSaveStatus("saving");
    try {
      await saveConversation(record);
      if (mounted.current) setSaveStatus("saved");
    } catch {
      if (mounted.current) {
        setSaveStatus("failed");
        setError("대화를 저장하지 못했어요. 저장 재시도를 눌러 주세요. 저장 전에는 페이지를 닫지 마세요.");
      }
      throw new Error("Conversation persistence failed");
    }
  }

  function start() {
    if (status.current !== "off" || saveStatus === "failed" || saveStatus === "saving") return;
    setError("");
    const next = new WhisperSession({
      onChange: (value) => {
        if (session.current === next) {
          status.current = value.status;
          if (mounted.current) {
            const update = inputBuffer.current.capture(value);
            if (update) setInputUpdates((current) => [...current, update]);
            setSnapshot(value);
          }
        }
      },
      onError: (message) => { if (mounted.current && session.current === next) setError(message); },
      onRecord: async (record) => {
        if (mounted.current) setLastRecord(record);
        await persist(record);
      },
    }, { autoRestart: true });
    session.current = next;
    next.setOutputPlaying(outputPlaying.current);
    status.current = "starting";
    void next.start();
  }

  return {
    ...snapshot,
    inputUpdates,
    acknowledgeInput,
    setOutputPlaying,
    error,
    saveStatus,
    lastRecord,
    start,
    stop: () => { void session.current?.stop(); },
    retrySave: () => { if (lastRecord) { setError(""); void persist(lastRecord).catch(() => {}); } },
  };
}

export type VoiceSessionState = ReturnType<typeof useVoiceSession>;
