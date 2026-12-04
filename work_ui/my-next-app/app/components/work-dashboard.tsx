"use client";

import { useEffect, useState } from "react";
import CameraPanel from "./camera-panel";
import WorkFooter from "./work-footer";
import { useControlStatus } from "../lib/control/use-control-status";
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

function TaskCard({ title, detail }: { title: string; detail: string }) {
  return <section aria-labelledby="task-heading" className="rounded-2xl border-2 border-amber-300 bg-amber-50 p-4 lg:p-5">
    <h2 id="task-heading" className="text-sm font-bold text-amber-800">지금 하는 일</h2>
    <p className="mt-3 text-2xl font-extrabold">{title}</p>
    <p className="mt-3 text-sm text-gray-600">{detail}</p>
  </section>;
}

export default function WorkDashboard() {
  const voice = useVoiceSession();
  const [step, setStep] = useState(2);
  const control = useControlStatus();
  const stopped = control.status?.state === "STOPPED";
  const toolNames: Record<string, string> = { screwdriver: "드라이버", hammer: "망치", wrench: "스패너", cutter: "커터" };
  const currentJob = control.status?.has_current_job ? control.status.current_job : null;
  const taskTitle = !control.online ? "관제 연결 끊김" : stopped ? "작업 중지" : currentJob ? `${toolNames[currentJob.item_id] ?? currentJob.item_id} · ${currentJob.kind}` : "요청 대기 중";
  const queue = control.online && Array.isArray(control.status?.queue) ? control.status.queue : [];
  const [completed, setCompleted] = useState(false);
  const [adminRequested, setAdminRequested] = useState(false);
  const instruction = !control.online ? "관제 연결 끊김 (보이는 상태는 옛날 값)" : control.status?.last_announce || "공구 요청을 입력하고 보내기를 눌러 주세요.";

  function advanceStep() {
    if (step < 3) setStep(step + 1);
    else setCompleted(true);
  }

  return (
    <main className="mx-auto flex min-h-svh w-full max-w-[1920px] flex-col gap-3 p-3 sm:gap-4 sm:p-5 lg:gap-4 lg:p-6">
      <h1 className="sr-only">협동로봇 작업 대시보드</h1>
      <header className="flex flex-wrap min-h-[78px] items-center gap-3 rounded-2xl bg-[#111827] px-4 py-3 text-white sm:gap-4 lg:min-h-[82px] lg:px-6">
        <Clock />
        <span className={`flex items-center gap-2 whitespace-nowrap rounded-full px-3 py-2 text-sm font-bold lg:px-4 lg:text-base ${stopped ? "bg-red-100 text-red-800" : completed ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-900"}`}>
          <span className={`size-2.5 rounded-full ${stopped ? "bg-red-600" : completed ? "bg-emerald-600" : "bg-amber-700"}`} />
          {!control.online ? "연결 끊김" : control.status?.state}<span className="hidden xl:inline"> · {control.status?.mode ?? "UNKNOWN"}</span>
        </span>
        <div className="order-last grid w-full grid-cols-2 gap-2.5 lg:order-none lg:ml-auto lg:flex lg:w-auto lg:gap-3">
          <button type="button" onClick={advanceStep} disabled={!control.online || stopped || completed} className="min-h-14 rounded-xl bg-blue-600 px-6 text-lg font-bold text-white transition-colors hover:bg-blue-700 disabled:bg-gray-500 lg:min-w-28">{completed ? "완료했어요" : "작업 완료"}</button>
          <button type="button" onClick={() => setAdminRequested(!adminRequested)} disabled={!control.online} aria-pressed={adminRequested} className="min-h-14 rounded-xl border-2 border-gray-300 bg-white px-4 text-lg font-bold text-gray-900 transition-colors hover:bg-gray-100 lg:min-w-36">{adminRequested ? "호출 취소" : "관리자 호출"}</button>
        </div>
        <div className="ml-auto flex shrink-0 items-center lg:ml-0">
          <button type="button" onClick={() => void control.stop()} aria-label="관제 긴급 정지 요청" className="min-h-14 min-w-[96px] shrink-0 rounded-xl border-[3px] border-red-300 bg-red-600 px-4 text-[23px] font-black tracking-wider text-white hover:bg-red-700 sm:min-w-[120px] lg:min-w-[140px]">STOP</button>
        </div>
      </header>
      {control.stopError && <p role="alert" className="rounded-xl bg-red-100 p-4 font-bold text-red-800">{control.stopError}</p>}

      <div className="grid flex-1 gap-3 sm:gap-4 lg:grid-cols-[minmax(0,1.53fr)_minmax(0,1fr)] lg:grid-rows-[auto_auto_1fr]">
        <div className="lg:col-start-2 lg:row-start-1"><TaskCard title={taskTitle} detail={control.online ? control.status?.hold_reason || control.status?.last_announce || "관제 상태 수신 중" : "관제 연결 끊김 (보이는 상태는 옛날 값)"} /></div>
        <CameraPanel stopped={stopped} />
        <section aria-labelledby="queue-heading" className="hidden rounded-2xl bg-white p-5 lg:col-start-2 lg:row-start-2 lg:block">
          <div className="mb-2 flex justify-between text-sm font-bold text-gray-600"><h2 id="queue-heading">다음 순서</h2><span>대기 {queue.length}건</span></div>
          <ol className="space-y-2">
            {queue.map((job, index) => <li key={job.job_id} className="flex items-center gap-3 text-base"><span className="text-gray-500">{index + 1}</span>{toolNames[job.item_id] ?? job.item_id}<span className="ml-auto text-xs text-gray-500">{job.kind}</span></li>)}
          </ol>
          {!queue.length && <p className="mt-3 text-sm text-gray-500">대기 중인 작업이 없습니다.</p>}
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
      <WorkFooter
        instruction={instruction}
        context={{ step, title: steps[step - 1].title, stopped, completed }}
        adminRequested={adminRequested}
        voice={voice}
      />
    </main>
  );
}
