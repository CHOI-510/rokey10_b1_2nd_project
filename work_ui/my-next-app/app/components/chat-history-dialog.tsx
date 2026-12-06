"use client";

import { useEffect, useRef, useState } from "react";
import type { ChatHistoryEntry } from "../lib/chat/history-protocol";

const statusNames: Record<string, string> = { completed: "응답 완료", pending: "응답 대기", queued: "요청 접수", failed: "응답 실패" };

export default function ChatHistoryDialog() {
  const dialog = useRef<HTMLDialogElement>(null);
  const request = useRef<AbortController | null>(null);
  const [records, setRecords] = useState<ChatHistoryEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => () => request.current?.abort(), []);

  async function load() {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError("");
    setRecords([]);
    try {
      const response = await fetch("/api/chat/history", { cache: "no-store", signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]) });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "대화를 불러오지 못했어요.");
      if (!Array.isArray(result.records)) throw new Error("대화 기록 형식을 확인하지 못했어요.");
      if (!controller.signal.aborted) setRecords(result.records);
    } catch (cause) {
      if (!controller.signal.aborted) setError(cause instanceof Error && cause.name === "TimeoutError" ? "조회 시간이 초과됐어요. 다시 시도해 주세요." : cause instanceof Error ? cause.message : "대화를 불러오지 못했어요.");
    } finally {
      if (request.current === controller && !controller.signal.aborted) setLoading(false);
    }
  }

  return <>
    <button type="button" onClick={() => { dialog.current?.showModal(); void load(); }} className="min-h-9 rounded-lg px-2 text-sm font-bold text-blue-700 hover:bg-blue-50">대화 불러오기</button>
    <dialog ref={dialog} aria-labelledby="chat-history-title" aria-describedby="chat-history-description" onClose={() => request.current?.abort()}
      onClick={(event) => { if (event.target === event.currentTarget) dialog.current?.close(); }}
      className="m-auto max-h-[85svh] w-[calc(100%_-_2rem)] max-w-2xl overflow-hidden rounded-2xl bg-white p-0 text-gray-900 shadow-2xl backdrop:bg-slate-900/50">
      <div className="flex max-h-[85svh] flex-col">
        <header className="flex shrink-0 items-start justify-between gap-3 border-b border-gray-200 p-5">
          <div><h2 id="chat-history-title" className="text-xl font-bold">저장된 대화</h2><p id="chat-history-description" className="mt-1 text-sm text-gray-500">MongoDB에 저장된 최신 대화 10건 · 최신순</p></div>
          <button type="button" autoFocus onClick={() => dialog.current?.close()} className="min-h-10 shrink-0 rounded-lg bg-slate-100 px-4 text-sm font-bold hover:bg-slate-200">닫기</button>
        </header>
        <div className="min-h-0 overflow-y-auto p-5">
          {loading && <p role="status" className="py-10 text-center text-gray-500">대화를 불러오고 있어요…</p>}
          {error && <div role="alert" className="rounded-xl bg-red-50 p-4 text-sm text-red-800"><p>{error}</p><button type="button" onClick={() => void load()} className="mt-3 rounded-lg border border-red-200 px-3 py-2 font-bold hover:bg-red-100">다시 불러오기</button></div>}
          {!loading && !error && records.length === 0 && <p className="py-10 text-center text-gray-500">저장된 대화가 없습니다.</p>}
          {!loading && !error && <ol className="space-y-4">{records.map((record) => <li key={record.id} className="rounded-xl border border-slate-200 p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-xs text-gray-500">
              <time dateTime={record.createdAt ?? undefined}>{record.createdAt ? new Date(record.createdAt).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" }) : "날짜 정보 없음"}</time>
              <span className="rounded-full bg-slate-100 px-2 py-1">{statusNames[record.status] ?? "저장된 기록"}</span>
            </div>
            <h3 className="mb-3 text-sm font-bold text-gray-600">{record.title}</h3>
            <div className="space-y-3">{record.messages.map((message, index) => <div key={index} className={`flex ${message.role === "user" ? "justify-end" : "justify-start"}`}>
              <div className={`max-w-[95%] whitespace-pre-wrap break-words rounded-xl px-3 py-2 text-sm leading-relaxed sm:max-w-[85%] ${message.role === "user" ? "bg-blue-600 text-white" : "bg-slate-100 text-gray-800"}`}>
                <span className="mb-1 block text-xs font-bold opacity-75">{message.role === "user" ? "나" : "로키"}</span>{message.content}
              </div>
            </div>)}</div>
          </li>)}</ol>}
        </div>
      </div>
    </dialog>
  </>;
}
