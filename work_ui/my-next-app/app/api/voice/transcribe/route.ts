const MAX_AUDIO_BYTES = 5 * 1024 * 1024;
const AUDIO_TYPES = new Set(["audio/webm", "audio/mp4", "audio/ogg", "audio/wav"]);

export async function POST(request: Request) {
  // This endpoint is intended for the local UI. Add authentication before a public deployment.
  const origin = request.headers.get("origin");
  if (origin && origin !== new URL(request.url).origin) {
    return Response.json({ error: "허용되지 않은 요청입니다." }, { status: 403 });
  }
  const apiKey = process.env.OPENAI_API_KEY;
  if (!apiKey) {
    return Response.json({ error: ".env.local에 OPENAI_API_KEY를 설정한 뒤 서버를 다시 시작해 주세요." }, { status: 503 });
  }
  if (Number(request.headers.get("content-length")) > MAX_AUDIO_BYTES + 65536) {
    return Response.json({ error: "음성 파일이 너무 커요." }, { status: 413 });
  }
  try {
    const data = await request.formData();
    const file = data.get("file");
    if (!(file instanceof File) || file.size === 0 || !AUDIO_TYPES.has(file.type.split(";")[0])) {
      return Response.json({ error: "올바른 음성 파일을 보내 주세요." }, { status: 400 });
    }
    if (file.size > MAX_AUDIO_BYTES) return Response.json({ error: "음성 파일이 너무 커요." }, { status: 413 });
    const form = new FormData();
    form.append("file", file);
    form.append("model", "whisper-1");
    form.append("response_format", "json");
    // Let Whisper detect Korean/English rather than forcing a language for the wake word.
    const response = await fetch("https://api.openai.com/v1/audio/transcriptions", {
      method: "POST",
      headers: { Authorization: `Bearer ${apiKey}` },
      body: form,
      signal: AbortSignal.timeout(30_000),
      cache: "no-store",
    });
    if (!response.ok) {
      const message = response.status === 401 ? "OpenAI API 키를 확인해 주세요." : response.status === 429 ? "OpenAI 요청 한도 또는 결제 설정을 확인해 주세요." : "Whisper 음성 변환에 실패했어요. 잠시 후 다시 시도해 주세요.";
      return Response.json({ error: message }, { status: 502 });
    }
    const result = await response.json();
    if (typeof result.text !== "string") throw new Error("Invalid transcription response");
    return Response.json({ text: result.text }, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return Response.json({ error: "음성 요청 처리에 실패했어요. 네트워크와 파일 형식을 확인해 주세요." }, { status: 502 });
  }
}
