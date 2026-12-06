"use client";

import { useCallback, useEffect, useRef, useState } from "react";

// 긴 발화가 중간에 멈추는 브라우저를 위해 문장 단위로 나누고 길이도 제한한다.
function speechChunks(text: string): string[] {
  return (text.match(/[^.!?。\n]+[.!?。]?|[.!?。]/g) ?? []).flatMap((sentence) => {
    const chunks: string[] = [];
    let rest = sentence.trim();
    while (rest.length > 160) {
      const space = rest.lastIndexOf(" ", 160);
      const end = space > 80 ? space : 160;
      chunks.push(rest.slice(0, end));
      rest = rest.slice(end).trim();
    }
    if (rest) chunks.push(rest);
    return chunks;
  });
}

export function useResponseSpeech(setOutputPlaying: (playing: boolean) => void) {
  const current = useRef<SpeechSynthesisUtterance | null>(null);
  const pending = useRef<(() => void) | null>(null);
  const [loading, setLoading] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [error, setError] = useState("");

  const release = useCallback(() => {
    pending.current?.();
    pending.current = null;
    const utterance = current.current;
    current.current = null;
    if (utterance) {
      utterance.onstart = null;
      utterance.onend = null;
      utterance.onerror = null;
      window.speechSynthesis.cancel();
    }
    setOutputPlaying(false);
  }, [setOutputPlaying]);

  const stop = useCallback(() => {
    release();
    setLoading(false);
    setSpeaking(false);
    setError("");
  }, [release]);

  useEffect(() => release, [release]);

  const speak = useCallback((text: string) => {
    stop();
    if (!text.trim()) return;
    if (typeof window === "undefined" || !("speechSynthesis" in window) || typeof SpeechSynthesisUtterance === "undefined") {
      setError("이 브라우저는 음성 읽기를 지원하지 않아요. 최신 Chrome 또는 Edge에서 열어 주세요.");
      return;
    }
    const synthesis = window.speechSynthesis;
    setLoading(true);

    function play() {
      pending.current?.();
      pending.current = null;
      const voices = synthesis.getVoices().filter((voice) => /^ko(?:[-_]|$)/i.test(voice.lang));
      const voice = voices.find((item) => item.default) ?? voices[0];
      if (!voice) {
        setLoading(false);
        setError("한국어 음성을 찾지 못했어요. 기기 또는 브라우저에 한국어 음성을 추가해 주세요.");
        return;
      }
      const chunks = speechChunks(text);
      let index = 0;
      function next() {
        const utterance = new SpeechSynthesisUtterance(chunks[index]);
        utterance.lang = "ko-KR";
        utterance.voice = voice;
        utterance.rate = 1;
        current.current = utterance;
        // 자동 재생 제한 등으로 시작 이벤트조차 오지 않는 경우도 안내한다.
        const timer = setTimeout(() => {
          if (current.current !== utterance) return;
          release();
          setLoading(false);
          setSpeaking(false);
          setError("자동 음성 출력을 시작하지 못했어요. 브라우저의 사이트 소리 권한과 한국어 음성 설정을 확인해 주세요.");
        }, 5_000);
        pending.current = () => clearTimeout(timer);
        utterance.onstart = () => {
          if (current.current !== utterance) return;
          pending.current?.();
          pending.current = null;
          setLoading(false);
          setSpeaking(true);
          setOutputPlaying(true);
        };
        utterance.onend = () => {
          if (current.current !== utterance) return;
          pending.current?.();
          pending.current = null;
          current.current = null;
          if (++index < chunks.length) next();
          else { setLoading(false); setSpeaking(false); setOutputPlaying(false); }
        };
        utterance.onerror = (event) => {
          if (current.current !== utterance) return;
          release();
          setLoading(false);
          setSpeaking(false);
          setError(event.error === "not-allowed" ? "브라우저가 자동 음성 출력을 차단했어요. 사이트 소리를 허용하고 화면을 한 번 누른 뒤 메시지를 보내 주세요." : "한국어 음성을 재생하지 못했어요. 기기의 음성 설정을 확인해 주세요.");
        };
        try { synthesis.speak(utterance); }
        catch {
          release();
          setLoading(false);
          setSpeaking(false);
          setError("음성 재생에 실패했어요. 브라우저의 사이트 소리 권한과 한국어 음성 설정을 확인해 주세요.");
        }
      }
      next();
    }

    if (synthesis.getVoices().length) play();
    else {
      // 일부 브라우저는 음성 목록을 비동기로 제공한다.
      const onVoices = () => { if (synthesis.getVoices().length) play(); };
      const timer = setTimeout(play, 1_500);
      synthesis.addEventListener("voiceschanged", onVoices);
      pending.current = () => { clearTimeout(timer); synthesis.removeEventListener("voiceschanged", onVoices); };
    }
  }, [stop, release, setOutputPlaying]);

  return { loading, speaking, error, speak, stop };
}
