"use client";

import type { VoiceSessionState } from "../lib/voice/use-voice-session";

const labels = {
  off: "마이크 꺼짐",
  starting: "마이크 연결 중",
  waiting: "호출어 대기",
  listening: "듣는 중",
  finishing: "대화 마무리 중",
};

function Microphone() {
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
      <rect x="9" y="2" width="6" height="13" rx="3" />
      <path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3M9 22h6" />
    </svg>
  );
}

export default function VoiceCommand({ compact = false, voice }: { compact?: boolean; voice: VoiceSessionState }) {
  const active = voice.status !== "off";
  const saving = voice.saveStatus === "saving";
  const text = voice.status === "listening" || voice.status === "finishing" ? "음성은 채팅 입력창에 표시됩니다" : "“하이 로키”라고 불러 주세요";
  return (
    <div className={compact ? "hidden min-w-0 max-w-md flex-col gap-1 lg:flex" : "rounded-2xl border-2 border-blue-200 bg-white p-4"}>
      <div className={compact ? "flex min-w-0 flex-wrap items-center gap-2 rounded-full bg-slate-800 px-3 py-2 text-sm" : "flex flex-wrap items-center gap-3"}>
        <span className={compact ? "text-blue-300" : "text-blue-600"}><Microphone /></span>
        <span role="status" className={`shrink-0 text-sm font-bold ${compact ? "text-blue-300" : "text-blue-700"}`}>{labels[voice.status]}{voice.status === "listening" ? ` · ${voice.remaining}초` : ""}</span>
        <span title={text} className={compact ? "min-w-0 flex-1 truncate text-gray-300" : "min-w-0 flex-1 basis-36 text-base font-bold"}>{text}</span>
        <button onClick={active ? voice.stop : voice.start} disabled={voice.status === "finishing" || voice.status === "starting" || saving || voice.saveStatus === "failed"} className={`min-h-9 shrink-0 rounded-full px-3 py-1.5 text-sm font-bold disabled:opacity-50 ${compact ? "bg-blue-500/20 text-blue-200 hover:bg-blue-500/30" : "bg-blue-100 text-blue-800 hover:bg-blue-200"}`}>
          {active ? "대기 중지" : "마이크 연결"}
        </button>
      </div>
      <div className={compact ? "flex flex-wrap items-center gap-2 px-3 text-xs text-slate-300" : "mt-2 flex flex-wrap items-center gap-2 text-sm text-slate-500"}>
        {voice.pending > 0 && <span>음성 변환 중 {voice.pending}건</span>}
        {/* {voice.saveStatus === "saved" && <span className={compact ? "text-emerald-300" : "text-emerald-700"}>✓ 대화 기록 저장됨 (브라우저)</span>} */}
        {saving && <span>대화 저장 중</span>}
        {!active && voice.saveStatus === "idle" && <span>Whisper · 호출어 이후 5초 무음 시 종료</span>}
        {voice.saveStatus === "failed" && <button onClick={voice.retrySave} className="rounded border border-current px-2 py-1 font-bold">저장 재시도</button>}
      </div>
      {voice.error && <p role="alert" className={`mt-2 text-sm ${compact ? "px-3 text-red-300" : "text-red-700"}`}>{voice.error}</p>}
      {/* <p className={compact ? "px-3 text-xs text-slate-400" : "mt-2 text-xs text-slate-500"}>호출어 전 내용은 저장하지 않습니다. 호출어 확인을 위해 대기 중 음성도 OpenAI에 전송됩니다.</p> */}
    </div>
  );
}
