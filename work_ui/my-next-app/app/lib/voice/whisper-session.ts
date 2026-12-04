import { detectWakeWord, SILENCE_MS, type Conversation, type EndReason } from "./conversation";

export type VoiceStatus = "off" | "starting" | "waiting" | "listening" | "finishing";
export type VoiceSnapshot = { conversationId: string | null; status: VoiceStatus; transcript: string; remaining: number; pending: number };
type Callbacks = { onChange: (snapshot: VoiceSnapshot) => void; onRecord: (record: Conversation) => void | Promise<void>; onError: (message: string) => void };

const WAKE_SEGMENT_MS = 1_200;
const COMMAND_SEGMENT_MS = 2_000;
const SPEECH_PAUSE_MS = 300;

// 완성된 MediaRecorder 파일을 순서대로 전송한다. 시간 단위로 나눈 조각은 독립된 파일이 아니다.
export class WhisperSession {
  private callbacks: Callbacks;
  private stream?: MediaStream;
  private context?: AudioContext;
  private analyser?: AnalyserNode;
  private recorder?: MediaRecorder;
  private interval?: ReturnType<typeof setInterval>;
  private queue: Promise<void> = Promise.resolve();
  private ending?: Promise<void>;
  private segmentDone: Promise<void> = Promise.resolve();
  private failed = false;
  private cancelled = false;
  private disposed = false;
  private autoRestart: boolean;
  private suppressRestart = false;
  private running = false;
  private speechAt = 0;
  private segmentAt = 0;
  private segmentHasSpeech = false;
  private segmentSpeechAt = 0;
  private wakePrefix = "";
  private wakePrefixAt = 0;
  private mimeType = "";
  private pending = 0;
  private conversation?: { id: string; startedAt: string; wakeWord: string; parts: string[] };
  private status: VoiceStatus = "off";
  private lastSnapshot = "";
  private outputPlaying = false;
  private outputEpoch = 0;

  setOutputPlaying(playing: boolean) {
    if (this.outputPlaying === playing) return;
    this.outputPlaying = playing;
    this.outputEpoch++;
    this.segmentHasSpeech = false;
    this.wakePrefix = "";
    // 재생 시작·종료 경계를 포함한 녹음은 버려서 로키의 목소리가 입력되지 않게 한다.
    if (this.recorder?.state === "recording") this.recorder.stop();
  }

  constructor(callbacks: Callbacks, options: { autoRestart?: boolean } = {}) {
    this.callbacks = callbacks;
    this.autoRestart = options.autoRestart ?? false;
  }

  private emit() {
    const snapshot = { conversationId: this.conversation?.id ?? null, status: this.status, transcript: this.conversation?.parts.join(" ") ?? "", remaining: this.conversation ? Math.max(0, Math.ceil((SILENCE_MS - (Date.now() - this.speechAt)) / 1000)) : 5, pending: this.pending };
    const serialized = JSON.stringify(snapshot);
    if (serialized !== this.lastSnapshot) { this.lastSnapshot = serialized; this.callbacks.onChange(snapshot); }
  }

  async start() {
    this.status = "starting";
    this.emit();
    try {
      if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") throw new Error("마이크를 사용할 수 없어요. HTTPS 또는 localhost에서 최신 브라우저로 열어 주세요.");
      this.mimeType = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"].find((type) => MediaRecorder.isTypeSupported(type)) ?? "";
      if (!this.mimeType) throw new Error("이 브라우저의 녹음 형식을 지원하지 않아요.");
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      if (this.cancelled || this.ending) { stream.getTracks().forEach((track) => track.stop()); return; }
      this.stream = stream;
      this.context = new AudioContext();
      let resumeTimeout: ReturnType<typeof setTimeout> | undefined;
      try {
        await Promise.race([
          this.context.resume(),
          new Promise<never>((_, reject) => { resumeTimeout = setTimeout(() => reject(new Error("브라우저가 자동 마이크 연결을 제한했어요. 마이크 연결 버튼을 한 번 눌러 주세요.")), 3000); }),
        ]);
      } finally { if (resumeTimeout) clearTimeout(resumeTimeout); }
      if (this.cancelled || this.ending) { this.release(); return; }
      this.analyser = this.context.createAnalyser();
      this.analyser.fftSize = 2048;
      this.context.createMediaStreamSource(stream).connect(this.analyser);
      this.running = true;
      this.status = "waiting";
      this.recordSegment();
      const samples = new Float32Array(this.analyser.fftSize);
      this.interval = setInterval(() => {
        if (!this.running || !this.analyser) return;
        this.analyser.getFloatTimeDomainData(samples);
        const rms = Math.sqrt(samples.reduce((sum, sample) => sum + sample * sample, 0) / samples.length);
        const now = Date.now();
        if (this.outputPlaying) { this.speechAt = now; return; }
        // 음량 기반 음성 감지: 실제 마이크와 작업장 소음에 맞춰 임계값을 조정한다.
        if (rms > 0.02) {
          if (!this.segmentHasSpeech) this.segmentSpeechAt = now;
          this.speechAt = now;
          this.segmentHasSpeech = true;
        }
        const segmentLimit = this.conversation ? COMMAND_SEGMENT_MS : WAKE_SEGMENT_MS;
        if (this.conversation && now - this.speechAt >= SILENCE_MS) {
          void this.stop("silence");
        } else if (this.recorder?.state === "recording" && ((this.segmentHasSpeech && (now - this.speechAt >= SPEECH_PAUSE_MS || now - this.segmentSpeechAt >= segmentLimit)) || now - this.segmentAt >= 8_000)) {
          this.recorder.stop();
        }
        this.emit();
      }, 50);
      this.emit();
    } catch (error) {
      this.release();
      if (!this.cancelled) this.callbacks.onError(error instanceof Error ? error.message : "마이크 권한과 연결 상태를 확인해 주세요.");
      this.status = "off";
      this.emit();
    }
  }

  private recordSegment() {
    if (!this.running || !this.stream) return;
    const recorder = new MediaRecorder(this.stream, { mimeType: this.mimeType });
    this.recorder = recorder;
    this.segmentAt = Date.now();
    this.segmentHasSpeech = false;
    this.segmentSpeechAt = 0;
    const chunks: Blob[] = [];
    const outputEpoch = this.outputEpoch;
    recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
    recorder.onerror = () => { this.callbacks.onError("마이크 녹음 중 오류가 발생했어요."); void this.stop("error"); };
    let segmentResolved: () => void = () => {};
    this.segmentDone = new Promise<void>((resolve) => { segmentResolved = resolve; });
    recorder.onstop = () => {
      const hasSpeech = this.segmentHasSpeech;
      if (hasSpeech && !this.cancelled && !this.outputPlaying && outputEpoch === this.outputEpoch) this.enqueue(new Blob(chunks, { type: this.mimeType }), Date.now());
      segmentResolved();
      if (this.running) this.recordSegment();
    };
    recorder.start();
  }

  private enqueue(audio: Blob, capturedAt: number) {
    if (this.pending >= 6) { this.failed = true; this.callbacks.onError("음성 변환이 지연되고 있어요. 잠시 후 다시 시작해 주세요."); void this.stop("error"); return; }
    this.pending++;
    this.queue = this.queue.then(async () => {
      if (this.cancelled) return;
      const form = new FormData();
      const extension = this.mimeType.includes("mp4") ? "mp4" : this.mimeType.includes("ogg") ? "ogg" : "webm";
      form.append("file", audio, `speech.${extension}`);
      try {
        const response = await fetch("/api/voice/transcribe", { method: "POST", body: form, signal: AbortSignal.timeout(35_000) });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error ?? "음성 변환에 실패했어요.");
        if (this.cancelled) return;
        const text = typeof result.text === "string" ? result.text.trim() : "";
        if (!text) return;
        if (!this.conversation) {
          // 짧은 파일 경계에서 “하이” / “로키”로 나뉜 호출어도 확인한다.
          // 이 임시 문자열은 대화 기록이나 입력창에 전달하지 않는다.
          const prefix = capturedAt - this.wakePrefixAt <= SILENCE_MS ? this.wakePrefix : "";
          const wake = detectWakeWord(text) ?? detectWakeWord(`${prefix} ${text}`);
          if (!wake) {
            this.wakePrefix = `${prefix} ${text}`.slice(-80);
            this.wakePrefixAt = capturedAt;
            return;
          }
          this.wakePrefix = "";
          this.wakePrefixAt = 0;
          this.conversation = { id: crypto.randomUUID(), startedAt: new Date().toISOString(), wakeWord: wake.wakeWord, parts: wake.command ? [wake.command] : [] };
          this.speechAt = Math.max(this.speechAt, Date.now());
          if (this.running) this.status = "listening";
          // UI/입력창에 즉시 전달하고, 응답을 기다리는 동안 녹음한 후속 발화도 바로 전송한다.
          this.emit();
          if (this.running && this.segmentHasSpeech && this.recorder?.state === "recording") this.recorder.stop();
        } else {
          this.conversation.parts.push(text);
        }
      } catch (error) {
        if (!this.cancelled) {
          this.failed = true;
          this.callbacks.onError(error instanceof Error ? error.message : "Whisper 연결에 실패했어요.");
          // stop은 현재 요청을 포함한 대기열이 끝나기를 기다리므로 여기서는 await하지 않는다.
          void this.stop("error");
        }
      } finally { this.pending--; this.emit(); }
    });
    this.emit();
  }

  stop(reason: EndReason = "manual"): Promise<void> {
    if (reason !== "silence") this.suppressRestart = true;
    if (reason === "error") this.failed = true;
    if (this.ending) return this.ending;
    this.running = false;
    this.status = "finishing";
    if (this.interval) clearInterval(this.interval);
    this.emit();
    this.ending = (async () => {
      const recorder = this.recorder;
      if (recorder && recorder.state !== "inactive") recorder.stop();
      await this.segmentDone;
      // 이후 처리가 실행되기 전에 onstop이 마지막 파일을 대기열에 추가한다.
      this.release();
      await this.queue;
      if (!this.cancelled && this.conversation) {
        const { parts, ...data } = this.conversation;
        try {
          await this.callbacks.onRecord({ ...data, transcript: parts.join(" "), endedAt: new Date().toISOString(), reason: this.failed ? "error" : reason });
        } catch {
          this.failed = true;
          this.callbacks.onError("대화 기록 저장에 실패했어요. 저장 재시도를 눌러 주세요.");
        }
      }
      this.status = "off";
      this.emit();
    })();
    void this.ending.then(() => {
      if (this.autoRestart && reason === "silence" && !this.failed && !this.disposed && !this.suppressRestart) {
        this.ending = undefined;
        this.queue = Promise.resolve();
        this.segmentDone = Promise.resolve();
        this.conversation = undefined;
        this.recorder = undefined;
        this.speechAt = 0;
        this.wakePrefix = "";
        this.wakePrefixAt = 0;
        void this.start();
      }
    });
    return this.ending;
  }

  private release() {
    this.running = false;
    if (this.interval) clearInterval(this.interval);
    this.stream?.getTracks().forEach((track) => track.stop());
    if (this.context && this.context.state !== "closed") void this.context.close();
  }

  dispose() {
    this.disposed = true;
    // 화면을 벗어날 때 진행 중인 대화를 종료하고 저장한 뒤 마이크를 해제한다.
    if (this.status !== "off") void this.stop("manual");
    else { this.cancelled = true; this.release(); }
  }
}
