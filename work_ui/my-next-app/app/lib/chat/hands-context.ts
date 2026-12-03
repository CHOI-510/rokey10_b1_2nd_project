// 손 관측은 브라우저 입력이 아니라 기존 FastAPI에서 서버가 직접 읽는다.
export type HandsContext = {
  available: boolean;
  reason?: string;
  age_s?: number;
  observation?: {
    decision: string;
    recognition_state: string;
    detector_ready: boolean;
    hands: { handedness: string; gesture: string; views: string[] }[];
    cameras: Record<string, { status: string; found: boolean | null; hand_count: number | null; transport: string }>;
  };
};

const VIEWS = new Set(["top_view", "side_view", "robot_view"]);
const STATES = new Set(["recognized", "model_error", "inference_error", "api_error", "bridge_error", "camera_waiting", "camera_timing_error", "camera_decode_error", "hand_not_found", "hand_pose_unknown"]);
function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function parseHandsContext(value: unknown): HandsContext {
  const unavailable = { available: false, reason: "유효한 손 검출 결과를 확인할 수 없음" };
  if (!record(value) || value.available !== true || typeof value.age_s !== "number" || !Number.isFinite(value.age_s) || value.age_s < 0 || value.age_s > 3 || !record(value.observation)) return unavailable;
  const data = value.observation;
  if (!["recognized", "unknown"].includes(String(data.decision)) || !STATES.has(String(data.recognition_state)) || typeof data.detector_ready !== "boolean" || !Array.isArray(data.hands) || data.hands.length > 2 || !record(data.cameras)) return unavailable;
  const hands = [];
  for (const hand of data.hands) {
    if (!record(hand) || !["Left", "Right"].includes(String(hand.handedness)) || !["open", "closed", "unknown"].includes(String(hand.gesture)) || !Array.isArray(hand.views) || hand.views.length > 3 || !hand.views.every((view: unknown) => typeof view === "string" && VIEWS.has(view))) return unavailable;
    hands.push({ handedness: String(hand.handedness), gesture: String(hand.gesture), views: hand.views as string[] });
  }
  const cameras: NonNullable<HandsContext["observation"]>["cameras"] = {};
  for (const [view, camera] of Object.entries(data.cameras)) {
    if (!VIEWS.has(view) || !record(camera) || !["ok", "waiting", "stale", "unsynced", "error", "detector_error"].includes(String(camera.status))) return unavailable;
    cameras[view] = { transport: camera.transport === "direct_udp" ? "direct_udp" : "ros_topic", status: String(camera.status), found: typeof camera.found === "boolean" ? camera.found : null,
      hand_count: typeof camera.hand_count === "number" && Number.isInteger(camera.hand_count) && camera.hand_count >= 0 && camera.hand_count <= 2 ? camera.hand_count : null };
  }
  if (!Object.keys(cameras).length) return unavailable;
  return { available: true, age_s: value.age_s, observation: { decision: String(data.decision), recognition_state: String(data.recognition_state), detector_ready: data.detector_ready, hands, cameras } };
}

export async function fetchHandsContext(signal: AbortSignal): Promise<HandsContext> {
  try {
    const base = (process.env.FASTAPI_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
    const response = await fetch(`${base}/api/hands`, { cache: "no-store", signal: AbortSignal.any([signal, AbortSignal.timeout(1500)]) });
    if (!response.ok) return { available: false, reason: "손 검출 결과 API에 연결할 수 없음" };
    return parseHandsContext(await response.json());
  } catch {
    return { available: false, reason: "손 검출 결과 API에 연결할 수 없음" };
  }
}
