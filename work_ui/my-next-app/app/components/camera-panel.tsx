"use client";

import { useState, type ReactNode } from "react";
import { cameras, cameraInfo, type Camera } from "../lib/camera-config";
import CameraFeed from "./camera-feed";

type CameraPanelProps = {
  stopped: boolean;
  // Supply actual camera media here later for both main and thumbnail views.
  renderFeed?: (camera: Camera, main: boolean) => ReactNode;
};

export default function CameraPanel({ stopped, renderFeed }: CameraPanelProps) {
  const [camera, setCamera] = useState<Camera>("ROBOT");

  return (
    <section aria-label="로봇 카메라" className="min-w-0 rounded-2xl bg-white p-2.5 sm:p-3 lg:col-start-1 lg:row-span-3 lg:row-start-1">
      <div className="mb-3 hidden items-center justify-between gap-3 text-sm lg:flex">
        <h2 className="font-bold text-gray-600">{camera} · {cameraInfo[camera].title}<span className="font-normal text-gray-500"> — 지금 작업에 맞춰 자동 전환</span></h2>
        <span className="shrink-0 font-bold text-amber-700">● {stopped ? "작업 중지" : cameraInfo[camera].detail}</span>
      </div>
      <div role="group" aria-label="카메라 선택" className="mb-2.5 grid grid-cols-3 gap-1 rounded-xl bg-gray-100 p-1 lg:hidden">
        {cameras.map((view) => <button key={view} aria-pressed={camera === view} onClick={() => setCamera(view)} className={`min-h-11 rounded-lg text-base font-bold transition-colors ${camera === view ? "bg-white text-amber-700 shadow-sm" : "text-gray-600 hover:bg-white/60"}`}>{camera === view && <span aria-hidden="true">● </span>}{view}</button>)}
      </div>
      <CameraFeed camera={camera} main>{renderFeed?.(camera, true)}</CameraFeed>
      <div className="mt-3 hidden grid-cols-2 gap-3 lg:grid">
        {cameras.filter((view) => view !== camera).map((view) => <button key={view} onClick={() => setCamera(view)} className="flex items-center gap-3 rounded-xl border-2 border-gray-200 bg-gray-50 p-2 text-left transition-colors hover:border-blue-300">
          <CameraFeed camera={view}>{renderFeed?.(view, false)}</CameraFeed>
          <span><span className="block text-sm font-bold">{view} · {cameraInfo[view].title}</span><span className="mt-1 block text-sm text-gray-500">{cameraInfo[view].detail}</span></span>
        </button>)}
      </div>
    </section>
  );
}
