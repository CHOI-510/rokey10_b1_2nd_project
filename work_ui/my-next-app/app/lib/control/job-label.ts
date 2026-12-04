type JobLabelInput = { kind: string; item_id: string };

const toolNames: Record<string, string> = {
  screwdriver: "드라이버", hammer: "망치", wrench: "스패너", cutter: "커터",
};
const jobNames: Record<string, string> = {
  FETCH: "공구 가져오기",
  STOW: "공구 정리",
  TIDY: "작업대 공구 정리",
  INSPECT: "조립 상태 검사",
  FASTEN: "볼트 체결",
};

// user·system 등은 관제 내부 식별자다. 화면에는 작업 종류와 실제 공구 이름을 표시한다.
export function formatJobLabel(job: JobLabelInput): string {
  const title = jobNames[job.kind] ?? "작업 정보 확인 필요";
  const tool = toolNames[job.item_id];
  return tool ? `${title} · ${tool}` : title;
}
