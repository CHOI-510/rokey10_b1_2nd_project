import { controlUrl } from "../../../lib/control/client";

export async function POST(request: Request) {
  const origin = request.headers.get("origin");
  if (origin && origin !== new URL(request.url).origin) return Response.json({ accepted: false }, { status: 403 });
  try {
    const response = await fetch(controlUrl("/api/stop"), { method: "POST", signal: AbortSignal.timeout(1800), cache: "no-store" });
    if (!response.ok) throw new Error("정지 응답 실패");
    return Response.json(await response.json());
  } catch { return Response.json({ accepted: false, reason: "acknowledgement_unknown" }, { status: 503 }); }
}
