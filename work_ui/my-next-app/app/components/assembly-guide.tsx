"use client";

import Image from "next/image";
import { useEffect, useState } from "react";
import { assemblyImages } from "../lib/assembly-guide";

const SLIDE_INTERVAL_MS = 5000;

export default function AssemblyGuide() {
  const [selected, setSelected] = useState(0);
  const [autoplay, setAutoplay] = useState(true);
  const [reducedMotion, setReducedMotion] = useState(false);
  const image = assemblyImages[selected];

  useEffect(() => {
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReducedMotion(preference.matches);
    update();
    preference.addEventListener("change", update);
    return () => preference.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    // 마지막 사진 다음에는 첫 사진으로 돌아가며 순환한다.
    if (!autoplay || reducedMotion) return;
    const timer = setInterval(() => setSelected((current) => (current + 1) % assemblyImages.length), SLIDE_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [autoplay, reducedMotion, selected]);

  function select(index: number) {
    setSelected((index + assemblyImages.length) % assemblyImages.length);
    // 번호를 선택해도 재생 상태를 유지하고, 선택한 사진부터 다시 5초를 센다.
  }

  return (
    <section aria-labelledby="assembly-heading" aria-roledescription="이미지 슬라이드" className="flex min-w-0 flex-col rounded-2xl bg-white p-4 lg:col-start-2 lg:row-start-3 lg:p-5"
      onKeyDown={(event) => {
        if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
          event.preventDefault();
          select(selected + (event.key === "ArrowLeft" ? -1 : 1));
        }
      }}>
      <div className="flex items-center justify-between gap-3">
        <h2 id="assembly-heading" className="text-sm font-bold tracking-wider text-gray-600">조립 안내</h2>
        <span className="rounded-full bg-slate-100 px-3 py-1 text-sm font-bold tabular-nums text-slate-600">{selected + 1} / {assemblyImages.length}</span>
      </div>
      <h3 aria-live={autoplay ? "off" : "polite"} className="mb-4 mt-4 text-[23px] font-extrabold lg:text-[26px]">{selected + 1}. {image.title}</h3>
      <div id="assembly-photo" role="group" aria-label={`${selected + 1}번 안내 사진: ${image.title}`} className="relative aspect-video w-full overflow-hidden rounded-xl border border-slate-200 bg-slate-100">
        <Image src={image.src} alt={`${selected + 1}단계 조립 참고 사진: ${image.title}`} fill sizes="(min-width: 1920px) 690px, (min-width: 1024px) 40vw, 100vw" className="object-contain" />
      </div>
      <div className="mt-4 grid grid-cols-7 gap-1.5" role="group" aria-label="조립 안내 사진 선택">
        {assemblyImages.map((item, index) => <button key={item.src} type="button" onClick={() => select(index)} aria-controls="assembly-photo" aria-pressed={selected === index} aria-label={`${index + 1}번 ${item.title} 사진 보기`} title={item.title}
          className={`min-h-11 min-w-0 rounded-lg text-base font-bold transition-colors ${selected === index ? "bg-blue-600 text-white shadow-sm" : "bg-slate-100 text-slate-600 hover:bg-blue-100 hover:text-blue-800"}`}>{index + 1}</button>)}
      </div>
      <div className="mt-3 flex justify-end">
        {!reducedMotion && <button type="button" onClick={() => { setAutoplay((current) => !current); }} aria-pressed={autoplay} className="min-h-10 rounded-lg border border-slate-200 px-3 text-sm font-bold text-slate-600 hover:bg-slate-50">{autoplay ? "자동 넘김 일시정지" : "자동 넘김 시작"}</button>}
      </div>
    </section>
  );
}
