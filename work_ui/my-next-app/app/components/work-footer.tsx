"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useAssistantChat } from "../lib/chat/use-assistant-chat";
import { MAX_MESSAGE_LENGTH, type WorkContext } from "../lib/chat/protocol";
import VoiceCommand from "./voice-command";
import type { VoiceSessionState } from "../lib/voice/use-voice-session";
import { appendVoiceDraft } from "../lib/voice/voice-draft";

type WorkFooterProps = {
  instruction: string;
  context: WorkContext;
  adminRequested: boolean;
  voice: VoiceSessionState;
};

export default function WorkFooter({ instruction, context, adminRequested, voice }: WorkFooterProps) {
  const [draft, setDraft] = useState("");
  const chat = useAssistantChat(context);
  const history = useRef<HTMLDivElement>(null);
  const lastVoiceUpdate = useRef(0);

  useEffect(() => {
    if (history.current) history.current.scrollTop = history.current.scrollHeight;
  }, [chat.messages, chat.pendingText]);

  useEffect(() => {
    const additions = voice.inputUpdates.filter((update) => update.id > lastVoiceUpdate.current);
    if (additions.length) {
      lastVoiceUpdate.current = additions[additions.length - 1].id;
      setDraft((current) => additions.reduce((text, update) => appendVoiceDraft(text, update.text, MAX_MESSAGE_LENGTH), current));
    }
    if (voice.inputUpdates.length) voice.acknowledgeInput(voice.inputUpdates.map((update) => update.id));
  }, [voice.inputUpdates, voice.acknowledgeInput]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const submitted = draft;
    if (await chat.send(submitted)) {
      // Keep speech that arrived while the previous message was being sent.
      setDraft((current) => current === submitted ? "" : current.startsWith(submitted) ? current.slice(submitted.length).trimStart() : current);
    }
  }

  return (
    <footer aria-label="AI 작업 도우미" className="mt-1 rounded-2xl bg-white p-3.5 shadow-[0_-8px_40px_-20px_rgba(15,23,42,0.15)] lg:mt-0 lg:px-5 lg:py-3 lg:shadow-none">
      <div className="lg:flex lg:items-center lg:gap-4">
        <div className="flex min-w-0 flex-1 items-start gap-3 lg:items-center">
          <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-[#111827] text-base font-extrabold text-amber-400 lg:size-11">AI</span>
          <p role="status" className="text-base leading-relaxed lg:text-lg lg:font-medium">{adminRequested ? "관리자 호출 요청을 화면에 표시했어요. (연결 전 예시)" : instruction}</p>
        </div>
        <div className="mt-4 min-w-0 lg:mt-0 lg:w-96 lg:shrink-0">
          <VoiceCommand voice={voice} />
        </div>
      </div>
      <section aria-label="로키와 대화" className="mt-4 border-t border-gray-200 pt-4">
        <div className="mb-3 flex items-center justify-between gap-3">
          <h2 className="text-sm font-bold text-gray-600">로키와 대화</h2>
          <button type="button" onClick={chat.clear} disabled={chat.busy || chat.messages.length === 0} className="min-h-9 rounded-lg px-2 text-sm text-gray-500 hover:bg-gray-100 disabled:opacity-40">대화 지우기</button>
        </div>
        <div ref={history} role="log" aria-label="대화 내역" aria-live="polite" className="max-h-64 space-y-3 overflow-y-auto rounded-xl bg-slate-50 p-3">
          {chat.messages.length === 0 && !chat.busy && <p className="text-sm text-gray-500">작업 방법이나 화면 사용법을 물어보세요.</p>}
          {chat.messages.map((message, index) => <div key={index} className={`flex ${message.role === "user" ? "justify-end" : "justify-start"}`}>
            <div className={`max-w-[90%] whitespace-pre-wrap break-words rounded-xl px-3 py-2 text-sm leading-relaxed sm:max-w-[80%] ${message.role === "user" ? "bg-blue-600 text-white" : "border border-gray-200 bg-white text-gray-800"}`}>
              <span className="mb-1 block text-xs font-bold opacity-75">{message.role === "user" ? "나" : "로키"}</span>
              {message.content}
            </div>
          </div>)}
          {chat.busy && <>
            <div className="flex justify-end"><p className="max-w-[90%] whitespace-pre-wrap break-words rounded-xl bg-blue-600 px-3 py-2 text-sm text-white">{chat.pendingText}</p></div>
            <p role="status" className="text-sm text-gray-500">로키가 답변하고 있어요…</p>
          </>}
        </div>
        {/* {chat.saved && !chat.busy && <p role="status" className="mt-2 text-sm text-emerald-700">✓ 채팅이 DB에 저장되었습니다.</p>}
        {chat.error && <p role="alert" className="mt-2 text-sm text-red-700">{chat.error} 입력한 내용은 유지됩니다.</p>} */}
        <form onSubmit={submit} className="mt-3">
          <label htmlFor="assistant-message" className="sr-only">로키에게 보낼 메시지</label>
          <div className="flex items-end gap-2">
            <textarea id="assistant-message" value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                if (!chat.busy && draft.trim()) event.currentTarget.form?.requestSubmit();
              }
            }} disabled={chat.busy} maxLength={MAX_MESSAGE_LENGTH} rows={2} placeholder="로키에게 메시지를 입력하세요" className="min-w-0 flex-1 resize-y rounded-xl border border-gray-300 px-3 py-2 text-base outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100 disabled:bg-gray-100" />
            <button type="submit" disabled={chat.busy || !draft.trim()} className="min-h-12 shrink-0 rounded-xl bg-blue-600 px-4 font-bold text-white hover:bg-blue-700 disabled:bg-gray-300">{chat.busy ? "답변 중" : "보내기"}</button>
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
