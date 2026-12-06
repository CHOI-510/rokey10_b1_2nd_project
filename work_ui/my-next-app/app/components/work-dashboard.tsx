"use client";

import { useEffect, useState } from "react";
import CameraPanel from "./camera-panel";
import AssemblyGuide from "./assembly-guide";
import WorkFooter from "./work-footer";
import { formatJobLabel } from "../lib/control/job-label";
import { useControlStatus } from "../lib/control/use-control-status";
import { useVoiceSession } from "../lib/voice/use-voice-session";
import { useAssistantChat } from "../lib/chat/use-assistant-chat";
import { useResponseSpeech } from "../lib/voice/use-response-speech";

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
  const speech = useResponseSpeech(voice.setOutputPlaying);
  const control = useControlStatus();
  const step = Math.max(1, control.status?.step ?? 1);
  const stepTitle = control.status?.step_id || "조립 대기";
  const stopped = control.status?.state === "STOPPED";
  const chat = useAssistantChat({ step, title: stepTitle, stopped, completed: false }, speech);
  const toolNames: Record<string, string> = { screwdriver: "드라이버", hammer: "망치", wrench: "스패너", cutter: "커터" };
  const currentJob = control.status?.has_current_job ? control.status.current_job : null;
  const taskTitle = !control.online ? "관제 연결 끊김" : stopped ? "작업 중지" : currentJob ? `${toolNames[currentJob.item_id] ?? currentJob.item_id} · ${currentJob.kind}` : "요청 대기 중";
  const queue = control.online && Array.isArray(control.status?.queue) ? control.status.queue : [];
  const [adminRequested, setAdminRequested] = useState(false);
  const instruction = !control.online ? "관제 연결 끊김 (보이는 상태는 옛날 값)" : control.status?.last_announce || "공구 요청을 입력하고 보내기를 눌러 주세요.";

  return (
    <main className="mx-auto flex min-h-svh w-full max-w-[1920px] flex-col gap-3 p-3 sm:gap-4 sm:p-5 lg:gap-4 lg:p-6">
      <h1 className="sr-only">협동로봇 작업 대시보드</h1>
      <header className="flex flex-wrap min-h-[78px] items-center gap-3 rounded-2xl bg-[#111827] px-4 py-3 text-white sm:gap-4 lg:min-h-[82px] lg:px-6">
        <Clock />
        <span className={`flex items-center gap-2 whitespace-nowrap rounded-full px-3 py-2 text-sm font-bold lg:px-4 lg:text-base ${stopped ? "bg-red-100 text-red-800" : "bg-amber-100 text-amber-900"}`}>
          <span className={`size-2.5 rounded-full ${stopped ? "bg-red-600" : "bg-amber-700"}`} />
          {!control.online ? "연결 끊김" : control.status?.state}<span className="hidden xl:inline"> · {control.status?.mode ?? "UNKNOWN"}</span>
        </span>
        <div className="order-last grid w-full grid-cols-2 gap-2.5 lg:order-none lg:ml-auto lg:flex lg:w-auto lg:gap-3">
          <button type="button" onClick={() => void chat.send("DONE")} disabled={!control.online || !control.status?.allowed_commands?.includes("DONE")} className="min-h-14 rounded-xl bg-blue-600 px-6 text-lg font-bold text-white transition-colors hover:bg-blue-700 disabled:bg-gray-500 lg:min-w-28">조립 작업 확인</button>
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
          <div className="mb-2 flex justify-between text-sm font-bold text-gray-600"><h2 id="queue-heading">다음 순서</h2><span>대기 {queue.length}건{chat.pendingRequests.length > 0 && ` · 전송 중 ${chat.pendingRequests.length}건`}</span></div>
          <ol className="space-y-2">
            {queue.map((job, index) => <li key={job.job_id} className="flex items-center gap-3 text-base"><span className="text-gray-500">{index + 1}</span>{formatJobLabel(job)}<span className="ml-auto text-xs text-gray-500">대기</span></li>)}
          </ol>
          {chat.pendingRequests.length > 0 && <div className="mt-3 border-t border-dashed border-blue-200 pt-3">
            <p className="mb-2 text-xs font-bold text-blue-700">관제 접수 확인 중</p>
            <ul className="space-y-2">{chat.pendingRequests.map((item) => <li key={item.id} className="flex items-center gap-3 text-sm text-gray-600"><span className="min-w-0 flex-1 break-words">{item.text}</span><span className="shrink-0 text-xs text-blue-700">전송 중</span></li>)}</ul>
          </div>}
          {!queue.length && !chat.pendingRequests.length && <p className="mt-3 text-sm text-gray-500">대기 중인 작업이 없습니다.</p>}
        </section>
        <AssemblyGuide />
      </div>
      <WorkFooter
        instruction={instruction}
        chat={chat}
        confirmQuestion={control.online ? control.status?.confirm_question : ""}
        canAnswer={control.online && control.status?.allowed_commands?.includes("YES") && control.status?.allowed_commands?.includes("NO")}
        adminRequested={adminRequested}
        voice={voice}
        speech={speech}
      />
    </main>
  );
}
