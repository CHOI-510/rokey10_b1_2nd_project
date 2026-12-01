import type { ReactNode } from "react";
import { cameraInfo, type Camera } from "../lib/camera-config";

export default function CameraFeed({ camera, main = false, children }: { camera: Camera; main?: boolean; children?: ReactNode }) {
  return (
    <div className={`relative overflow-hidden rounded-[10px] bg-[#202b39] ${main ? "aspect-[4/3] w-full lg:aspect-[8/5]" : "h-20 w-24 shrink-0 xl:h-24 xl:w-32"}`} role={children == null ? "img" : undefined} aria-label={`${cameraInfo[camera].title}${children == null ? " 예시" : ""} 카메라 화면`}>
      {/* Connect video, MJPEG, or WebRTC content through children. */}
      {children}
      {children == null && main && <>
        <div className="absolute left-[30%] top-[28%] h-[46%] w-[41%] rounded-md border-[3px] border-amber-400 lg:left-[32%] lg:top-[26%] lg:h-[47%] lg:w-[37%]">
          <span className="absolute -left-[3px] -top-7 whitespace-nowrap rounded bg-amber-400 px-2 py-0.5 text-sm font-bold text-amber-950">
            {camera === "SIDE" ? "타공판" : "드라이버"}<span className="hidden lg:inline"> · 파지점 · 0.91</span>
          </span>
          {camera === "ROBOT" && <span className="absolute bottom-[-10%] left-[48%] hidden h-[135%] w-[3px] rotate-[32deg] bg-amber-400 lg:block" />}
        </div>
        <span className="absolute bottom-3 left-3 hidden font-mono text-xs text-gray-400 lg:block">{cameraInfo[camera].feed} · depth aligned</span>
      </>}
    </div>
  );
}

