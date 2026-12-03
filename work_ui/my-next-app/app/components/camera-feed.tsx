"use client";

import { useEffect, useState } from "react";
import type { Camera } from "../lib/camera-config";

const FRAME_INTERVAL_MS = 1000 / 15;

export default function CameraFeed({ camera, main = false }: { camera: Camera; main?: boolean }) {
  const [frame, setFrame] = useState<{ url: string; camera: Camera } | null>(null);
  const [status, setStatus] = useState("연결 중");

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let currentUrl: string | null = null;
    let frameId = "";
    let transport = "ros_topic";

    async function receive() {
      const started = performance.now();
      let retryMs = 0;
      try {
        const query = transport === "direct_udp" && frameId ? `?after_id=${encodeURIComponent(frameId)}&wait_ms=1000` : "";
        const response = await fetch(`/api/cameras/${camera}/frame${query}`, {
          cache: "no-store", signal: AbortSignal.any([controller.signal, AbortSignal.timeout(4000)]),
        });
        transport = response.headers.get("X-Camera-Transport") || transport;
        if (response.status === 204) return;
        if (!response.ok || !response.headers.get("content-type")?.startsWith("image/jpeg")) {
          throw new Error("No camera signal");
        }
        frameId = response.headers.get("X-Camera-Frame-Id") || "";
        const blob = await response.blob();
        if (controller.signal.aborted) return;
        const url = URL.createObjectURL(blob);
        const previousUrl = currentUrl;
        currentUrl = url;
        setFrame({ url, camera });
        setStatus("실시간");
        if (previousUrl) URL.revokeObjectURL(previousUrl);
      } catch {
        if (controller.signal.aborted) return;
        setFrame(null);
        setStatus("신호 없음 · 재연결 중");
        if (currentUrl) URL.revokeObjectURL(currentUrl);
        currentUrl = null;
        retryMs = 1000;
      } finally {
        // 유선 직접 영상은 새 프레임 도착 즉시 받고 토픽 영상만 15FPS로 제한한다.
        const delay = retryMs || (transport === "direct_udp" ? 0 : Math.max(0, FRAME_INTERVAL_MS - (performance.now() - started)));
        if (!controller.signal.aborted) timer = setTimeout(receive, delay);
      }
    }

    void receive();
    return () => {
      controller.abort();
      clearTimeout(timer);
      if (currentUrl) URL.revokeObjectURL(currentUrl);
    };
  }, [camera]);

  const visibleFrame = frame?.camera === camera ? frame : null;
  return (
    <div className={`relative overflow-hidden rounded-[10px] bg-[#202b39] ${main ? "aspect-[4/3] w-full lg:aspect-[8/5]" : "h-20 w-24 shrink-0 xl:h-24 xl:w-32"}`}>
      {visibleFrame ? (
        // Live JPEG blobs change continuously; the Next.js image optimizer isn't applicable.
        // eslint-disable-next-line @next/next/no-img-element
        <img src={visibleFrame.url} alt={`${camera} 실시간 카메라 화면`} className="absolute inset-0 h-full w-full object-contain" />
      ) : (
        <div role="status" className={`absolute inset-0 flex items-center justify-center text-center text-gray-300 ${main ? "text-sm" : "px-1 text-xs"}`}>
          {frame?.camera !== camera && frame ? "연결 중" : status}
        </div>
      )}
      {main && visibleFrame && <span className="absolute bottom-3 left-3 rounded bg-black/60 px-2 py-1 text-xs text-white">● 실시간 · {camera}</span>}
    </div>
  );
}
