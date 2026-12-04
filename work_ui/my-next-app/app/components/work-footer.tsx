"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { useAssistantChat } from "../lib/chat/use-assistant-chat";
import { MAX_MESSAGE_LENGTH } from "../lib/chat/protocol";
import VoiceCommand from "./voice-command";
import ChatHistoryDialog from "./chat-history-dialog";
import type { VoiceSessionState } from "../lib/voice/use-voice-session";
import { appendVoiceDraft } from "../lib/voice/voice-draft";
import type { useResponseSpeech } from "../lib/voice/use-response-speech";

type WorkFooterProps = {
  instruction: string;
  chat: ReturnType<typeof useAssistantChat>;
  adminRequested: boolean;
  voice: VoiceSessionState;
  speech: ReturnType<typeof useResponseSpeech>;
  confirmQuestion?: string;
  canAnswer?: boolean;
};

export default function WorkFooter({ instruction, chat, adminRequested, voice, speech, confirmQuestion, canAnswer }: WorkFooterProps) {
  const [draft, setDraft] = useState("");
  const history = useRef<HTMLDivElement>(null);
  const lastVoiceUpdate = useRef(0);
  const { inputUpdates, acknowledgeInput } = voice;
  const { loading, speaking, error: speechError } = speech;

  useEffect(() => {
    if (history.current) history.current.scrollTop = history.current.scrollHeight;
  }, [chat.messages, chat.pendingText]);

  useEffect(() => {
    const additions = inputUpdates.filter((update) => update.id > lastVoiceUpdate.current);
    if (additions.length) {
      lastVoiceUpdate.current = additions[additions.length - 1].id;
      setDraft((current) => additions.reduce((text, update) => appendVoiceDraft(text, update.text, MAX_MESSAGE_LENGTH), current));
    }
    if (inputUpdates.length) acknowledgeInput(inputUpdates.map((update) => update.id));
  }, [inputUpdates, acknowledgeInput]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const submitted = draft.trim();
    if (!submitted) return;
    // 전송 즉시 입력창을 비워 이전 요청의 접수 대기 중에도 다음 요청을 입력할 수 있게 한다.
    setDraft("");
    if (!await chat.send(submitted)) {
      setDraft((current) => appendVoiceDraft(submitted, current, MAX_MESSAGE_LENGTH));
    }
  }

  return (
    <footer aria-label="AI 작업 도우미" className="mt-1 rounded-2xl bg-white p-3.5 shadow-[0_-8px_40px_-20px_rgba(15,23,42,0.15)] lg:mt-0 lg:px-5 lg:py-3 lg:shadow-none">
      <div className="lg:flex lg:items-center lg:gap-4">
        {/* 관제 연결 상태 배너는 UI에서만 잠시 숨긴다. 상태 확인 로직은 유지한다.
        <div className="flex min-w-0 flex-1 items-start gap-3 lg:items-center">
          <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-[#111827] text-base font-extrabold text-amber-400 lg:size-11">AI</span>
          <p role="status" className="text-base leading-relaxed lg:text-lg lg:font-medium">{adminRequested ? "관리자 호출 요청을 화면에 표시했어요. (연결 전 예시)" : instruction}</p>
        </div>
        */}
        <div className="w-full min-w-0 flex-1">
          <VoiceCommand voice={voice} />
        </div>
      </div>
      <section aria-label="로키와 대화" className="mt-4 border-t border-gray-200 pt-4">
        <div className="mb-3 flex items-center justify-between gap-3">
          <h2 className="text-sm font-bold text-gray-600">로키와 대화</h2>
          <div className="flex flex-wrap items-center gap-2">
            <ChatHistoryDialog />
            <button type="button" onClick={chat.clear} disabled={chat.busy || chat.messages.length === 0} className="min-h-9 rounded-lg px-2 text-sm text-gray-500 hover:bg-gray-100 disabled:opacity-40">대화 지우기</button>
          </div>
        </div>
        <p className="mb-2 text-xs text-gray-500">로키의 답변은 화면에 표시될 때 한국어 음성으로도 자동 출력됩니다. 재생 중에는 마이크 인식을 잠시 쉬어요.</p>
        {loading && <p role="status" className="mb-2 text-sm text-gray-500">한국어 음성을 준비하고 있어요…</p>}
        {speaking && <p role="status" className="mb-2 text-sm text-gray-500">로키가 안내를 읽고 있어요…</p>}
        {speechError && <p role="status" className="mb-2 text-sm text-amber-800">{speechError}</p>}
        <div ref={history} role="log" aria-label="대화 내역" aria-live="polite" className="max-h-64 space-y-3 overflow-y-auto rounded-xl bg-slate-50 p-3">
          {chat.messages.length === 0 && !chat.busy && <p className="text-sm text-gray-500">“조립 시작”, “드라이버 가져다줘”, “공구 정리해줘”처럼 관제에 요청해 보세요.</p>}
          {chat.messages.map((message, index) => <div key={index} className={`flex ${message.role === "user" ? "justify-end" : "justify-start"}`}>
            <div className={`max-w-[90%] whitespace-pre-wrap break-words rounded-xl px-3 py-2 text-sm leading-relaxed sm:max-w-[80%] ${message.role === "user" ? "bg-blue-600 text-white" : "border border-gray-200 bg-white text-gray-800"}`}>
              <span className="mb-1 block text-xs font-bold opacity-75">{message.role === "user" ? "나" : "로키"}</span>
              {message.content}
            </div>
          </div>)}
          {chat.busy && <>
            {chat.pendingRequests.map((item) => <div key={item.id} className="flex justify-end"><p className="max-w-[90%] whitespace-pre-wrap break-words rounded-xl bg-blue-600 px-3 py-2 text-sm text-white">{item.text}</p></div>)}
            <p role="status" className="text-sm text-gray-500">관제에 요청 {chat.pendingRequests.length}건을 전달하고 있어요…</p>
          </>}
          {/* <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm">
            <p className="font-bold text-amber-900">관제 안내</p>
            <p className="mt-1 whitespace-pre-wrap">{confirmQuestion || instruction}</p>
            {confirmQuestion && <div className="mt-2 flex gap-2">
              {['네', '아니요'].map((answer) => <button key={answer} type="button" disabled={chat.busy || !canAnswer} onClick={() => void chat.send(answer)} className="rounded-lg bg-white px-4 py-2 font-bold disabled:opacity-40">{answer}</button>)}
            </div>}
          </div> */}
        </div>
        {chat.error && <p role="alert" className="mt-2 text-sm text-red-700">{chat.error} 입력한 내용은 유지됩니다.</p>}
        <form onSubmit={submit} className="mt-3">
          <label htmlFor="assistant-message" className="sr-only">로키에게 보낼 메시지</label>
          <div className="flex items-end gap-2">
            <textarea id="assistant-message" value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                if (draft.trim()) event.currentTarget.form?.requestSubmit();
              }
            }} maxLength={MAX_MESSAGE_LENGTH} rows={2} placeholder="로키에게 메시지를 입력하세요" className="min-w-0 flex-1 resize-y rounded-xl border border-gray-300 px-3 py-2 text-base outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100 disabled:bg-gray-100" />
            <button type="submit" disabled={!draft.trim()} className="min-h-12 shrink-0 rounded-xl bg-blue-600 px-4 font-bold text-white hover:bg-blue-700 disabled:bg-gray-300">보내기</button>
          </div>
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-gray-500">
            <span>Enter로 전송 · Shift+Enter로 줄바꿈</span>
            <span>인식된 음성도 입력창에 자동으로 추가됩니다.</span>
          </div>
        </form>
      </section>
    </footer>
  );
}
