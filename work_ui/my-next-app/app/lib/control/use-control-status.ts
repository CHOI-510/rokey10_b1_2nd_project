"use client";

import { useEffect, useRef, useState } from "react";

type Job = { job_id: string; kind: string; item_id: string; state: string };
export type ControlStatus = {
  state: string; mode: string; last_announce: string; hold_reason: string; robot_safety: string;
  current_job: Job; has_current_job: boolean; queue: Job[];
  session: string; step: number; total_steps: number; step_id: string;
  last_verdict: string; attempts: number; confirm_question: string; allowed_commands: string[];
};

export function useControlStatus() {
  const [status, setStatus] = useState<ControlStatus | null>(null);
  const [online, setOnline] = useState(false);
  const [stopError, setStopError] = useState("");
  const lastReceived = useRef(0);
  useEffect(() => {
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    const watchdog = setInterval(() => { if (Date.now() - lastReceived.current > 2000) setOnline(false); }, 250);
    async function poll() {
      try {
        const response = await fetch("/api/control/status", { cache: "no-store", signal: AbortSignal.any([controller.signal, AbortSignal.timeout(1500)]) });
        const value = await response.json();
        if (disposed) return;
        const valid = response.ok && value.connected === true && typeof value.age_s === "number" && value.age_s <= 2 && typeof value.status?.state === "string";
        setOnline(valid);
        if (valid) { lastReceived.current = Date.now(); setStatus(value.status); }
      } catch { if (!disposed) setOnline(false); }
      finally { if (!disposed) timer = setTimeout(poll, 500); }
    }
    void poll();
    return () => { disposed = true; clearTimeout(timer); clearInterval(watchdog); controller.abort(); };
  }, []);

  async function stop() {
    setStopError("");
    try {
      const response = await fetch("/api/control/stop", { method: "POST", signal: AbortSignal.timeout(2000) });
      if (!response.ok || (await response.json()).accepted !== true) throw new Error("정지 미확인");
    } catch { setStopError("STOP 이 관제에 전달됐는지 확인하지 못했어요. 물리 비상정지를 누르세요!"); }
  }
  return { status, online, stop, stopError };
}
