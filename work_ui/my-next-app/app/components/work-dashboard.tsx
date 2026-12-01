"use client";

import { useEffect, useState } from "react";
import VoiceCommand from "./voice-command";
import CameraPanel from "./camera-panel";
import { useVoiceSession } from "../lib/voice/use-voice-session";

const steps = [
  { title: "부품 배치", tool: "스패너" },
  { title: "볼트 체결", tool: "드라이버" },
  { title: "조립 확인", tool: "없음" },
];

function Clock() {
  const [now, setNow] = useState<Date | null>(null);
  useEffect(() => {
    const update = () => setNow(new Date());
    update();
    const interval = setInterval(update, 1000);
    return () => clearInterval(interval);
  }, []);
  const time = now?.toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour12: false, hour: "2-digit", minute: "2-digit" }) ?? "--:--";
  const date = now?.toLocaleDateString("ko-KR", { timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", weekday: "short" }).replace(/\. /g, ".").replace(/\.(?=\()/, " ") ?? "--.--";
  return (
    <div className="flex shrink-0 flex-col lg:flex-row-reverse lg:items-baseline lg:gap-5">
      <time className="font-mono text-[24px] font-bold leading-tight tracking-wide lg:text-[26px]">{time}</time>
      <span className="mt-1 text-sm text-gray-400 lg:mt-0 lg:font-mono lg:text-base">{date}</span>
    </div>
  );
}

function TaskCard({ stopped, completed }: { stopped: boolean; completed: boolean }) {
  return (
    <section aria-labelledby="task-heading" className={`rounded-2xl border-2 p-4 lg:p-5 ${stopped ? "border-red-300 bg-red-50" : "border-amber-300 bg-amber-50"}`}>
      <h2 id="task-heading" className={`text-sm font-bold tracking-wider ${stopped ? "text-red-700" : "text-amber-800"}`}>지금 하는 일</h2>
      <div className="mt-4 flex flex-wrap items-center gap-2 lg:mt-3">
        <p className="text-[24px] font-extrabold leading-tight lg:text-[26px]">{stopped ? "작업이 중지되었어요" : completed ? "조립 작업 완료" : "드라이버 가져오는 중"}</p>
        <span className="hidden rounded-md bg-amber-200 px-2 py-1 text-xs font-bold text-amber-800 lg:inline-block">{completed ? "DONE" : stopped ? "STOP" : "FETCH"}</span>
      </div>
      <ol aria-label="공구 전달 진행 상황" className="mt-4 flex items-center gap-2 text-sm lg:mt-3">
        <li className="shrink-0 font-bold text-emerald-700">✓ 찾기</li>
        <li aria-hidden="true" className="h-[3px] flex-1 bg-amber-500" />
        <li className="shrink-0 font-bold text-amber-700">● 집기</li>
        <li aria-hidden="true" className={`h-[3px] flex-1 ${completed ? "bg-emerald-500" : "bg-gray-200"}`} />
        <li className={`shrink-0 ${completed ? "font-bold text-emerald-700" : "text-gray-500"}`}>{completed ? "✓" : "○"} 놓기</li>
      </ol>
      <p className="mt-3 border-t border-amber-200 pt-3 text-sm text-gray-500 lg:hidden">다음: 공구 정리 2건 (스패너, 망치)</p>
    </section>
  );
}

export default function WorkDashboard() {
  const voice = useVoiceSession();
  const [step, setStep] = useState(2);
  const [stopped, setStopped] = useState(false);
  const [completed, setCompleted] = useState(false);
  const [adminRequested, setAdminRequested] = useState(false);
  const instruction = stopped ? "작업을 중지했어요. 작업 상태를 확인한 뒤 다시 시작해 주세요." : completed ? "모든 조립 단계를 마쳤어요. 수고하셨습니다." : "드라이버 먼저 가져다드릴게요. 정리는 그다음에 이어서 할게요.";

  function advanceStep() {
    if (step < 3) setStep(step + 1);
    else setCompleted(true);
  }

  return (
    <main className="mx-auto flex min-h-svh w-full max-w-[1920px] flex-col gap-3 p-3 sm:gap-4 sm:p-5 lg:gap-4 lg:p-6">
      <h1 className="sr-only">협동로봇 작업 대시보드</h1>
      <header className="flex min-h-[78px] items-center gap-3 rounded-2xl bg-[#111827] px-4 py-3 text-white sm:gap-4 lg:min-h-[82px] lg:px-6">
        <Clock />
        <span className={`flex items-center gap-2 whitespace-nowrap rounded-full px-3 py-2 text-sm font-bold lg:px-4 lg:text-base ${stopped ? "bg-red-100 text-red-800" : completed ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-900"}`}>
          <span className={`size-2.5 rounded-full ${stopped ? "bg-red-600" : completed ? "bg-emerald-600" : "bg-amber-700"}`} />
          {stopped ? "중지됨" : completed ? "완료" : "작업 중"}<span className="hidden xl:inline"> · {stopped ? "STOPPED" : completed ? "DONE" : "BUSY"}</span>
        </span>
        <div className="ml-auto flex min-w-0 items-center gap-4">
          <VoiceCommand compact voice={voice} />
          <button onClick={() => setStopped(!stopped)} aria-label={stopped ? "UI 작업 다시 시작" : "UI 작업 중지"} className={`min-h-14 min-w-[96px] shrink-0 rounded-xl border-[3px] px-4 text-[23px] font-black tracking-wider transition-colors sm:min-w-[120px] lg:min-w-[140px] ${stopped ? "border-emerald-300 bg-emerald-600 hover:bg-emerald-700" : "border-red-300 bg-red-600 hover:bg-red-700"}`}>
            {stopped ? "재시작" : "STOP"}
          </button>
        </div>
      </header>
      <VoiceCommand voice={voice} />
      <div className="grid flex-1 gap-3 sm:gap-4 lg:grid-cols-[minmax(0,1.53fr)_minmax(0,1fr)] lg:grid-rows-[auto_auto_1fr]">
        <div className="lg:col-start-2 lg:row-start-1"><TaskCard stopped={stopped} completed={completed} /></div>
        <CameraPanel stopped={stopped} />
        <section aria-labelledby="queue-heading" className="hidden rounded-2xl bg-white p-5 lg:col-start-2 lg:row-start-2 lg:block">
          <div className="mb-2 flex justify-between text-sm font-bold text-gray-600"><h2 id="queue-heading">다음 순서</h2><span>대기 2건</span></div>
          <ol className="space-y-2">
            {["스패너", "망치"].map((tool, index) => <li key={tool} className="flex items-center gap-3 text-base"><span className="text-gray-500">{index + 1}</span>공구 정리 · {tool}<span className="ml-auto font-mono text-xs text-gray-500">TIDY</span></li>)}
          </ol>
          <p className="mt-3 text-xs text-gray-500">↑ 드라이버 요청이 먼저 들어가 정리를 뒤로 미뤘어요</p>
        </section>
        <section aria-labelledby="assembly-heading" className="flex min-w-0 flex-col rounded-2xl bg-white p-4 lg:col-start-2 lg:row-start-3 lg:p-5">
          <div className="flex items-center justify-between gap-3">
            <h2 id="assembly-heading" className="text-sm font-bold tracking-wider text-gray-600">조립 안내</h2>
            <div role="group" aria-label="조립 단계 선택" className="flex gap-1.5">
              {steps.map((item, index) => <button key={item.title} aria-label={`${index + 1}단계 ${item.title}`} aria-pressed={step === index + 1} onClick={() => { setStep(index + 1); setCompleted(false); }} className={`min-h-7 min-w-7 rounded-lg px-2 text-sm font-bold ${index + 1 < step || completed ? "bg-emerald-500 text-white" : index + 1 === step ? "bg-blue-600 text-white" : "bg-gray-200 text-gray-500"}`}>{index + 1}{(index + 1 < step || completed) && "✓"}</button>)}
            </div>
          </div>
          <h3 className="mb-4 mt-4 text-[23px] font-extrabold lg:text-[26px]">{step}단계 · {steps[step - 1].title}</h3>
          <div className="flex min-h-[170px] flex-1 items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-slate-50 p-6 text-sm text-slate-500 sm:min-h-[240px] lg:min-h-[240px]">[{step}단계 조립 그림]</div>
          <p className="mt-3 text-base font-bold text-blue-800 lg:text-sm">필요 공구: {steps[step - 1].tool}</p>
        </section>
      </div>
      <footer className="mt-12 rounded-2xl bg-white p-3.5 shadow-[0_-8px_40px_-20px_rgba(15,23,42,0.15)] lg:mt-0 lg:flex lg:items-center lg:gap-4 lg:px-5 lg:py-3 lg:shadow-none">
        <div className="flex flex-1 items-start gap-3 lg:items-center">
          <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-[#111827] text-base font-extrabold text-amber-400 lg:size-11">AI</span>
          <p role="status" className="text-base leading-relaxed lg:text-lg lg:font-medium">{adminRequested ? "관리자 호출 요청을 화면에 표시했어요. (연결 전 예시)" : instruction}</p>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-2.5 lg:mt-0 lg:flex lg:shrink-0 lg:gap-3">
          <button onClick={advanceStep} disabled={stopped || completed} className="min-h-14 rounded-xl bg-blue-600 px-6 text-lg font-bold text-white transition-colors hover:bg-blue-700 disabled:bg-gray-300 lg:min-w-28">{completed ? "완료했어요" : "다 했어"}</button>
          <button onClick={() => setAdminRequested(!adminRequested)} aria-pressed={adminRequested} className="min-h-14 rounded-xl border-2 border-gray-300 px-4 text-lg font-bold transition-colors hover:bg-gray-50 lg:min-w-36">{adminRequested ? "호출 취소" : "관리자 호출"}</button>
        </div>
      </footer>
    </main>
  );
}
