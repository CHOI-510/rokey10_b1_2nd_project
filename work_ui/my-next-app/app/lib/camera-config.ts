// 카메라 식별자와 화면 표시 정보를 정의한다. feed 필드는 스트림 주소가 아닌 표시용 이름이다.
export type Camera = "TOP" | "ROBOT" | "SIDE";
export const cameras: Camera[] = ["TOP", "ROBOT", "SIDE"];
export const cameraInfo = {
  TOP: { title: "작업대", detail: "공구 3 · 부품 4 인식", feed: "/top_view" },
  ROBOT: { title: "그리퍼 카메라", detail: "드라이버 집는 중", feed: "/robot_view" },
  SIDE: { title: "타공판", detail: "걸림 2 / 5", feed: "/side_view" },
};
