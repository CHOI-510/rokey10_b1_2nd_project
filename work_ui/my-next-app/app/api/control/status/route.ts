import { controlUrl } from "../../../lib/control/client";

export async function GET() {
  try {
    const response = await fetch(controlUrl("/api/status"), { signal: AbortSignal.timeout(1500), cache: "no-store" });
    if (!response.ok) throw new Error("관제 조회 실패");
    return Response.json(await response.json(), { headers: { "Cache-Control": "no-store" } });
  } catch { return Response.json({ connected: false, status: null, age_s: null }, { status: 503 }); }
}
