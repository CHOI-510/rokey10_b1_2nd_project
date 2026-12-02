// 아래 값은 예시 인식 결과가 아니라, UI에서 사용하는 카메라 식별자다.
// 영상 주소나 연결 설정은 이 파일에서 관리하지 않는다.

// 카메라 종류를 제한하는 TypeScript 타입. 다른 이름을 사용하면 타입 오류로 알려준다.
// 카메라를 추가하거나 이름을 바꾸면 아래 cameras 배열과 영상 연결 코드도 함께 수정한다.
export type Camera = "TOP VIEW" | "ROBOT GRIPPER" | "SIDE VIEW";

// 카메라 선택 버튼과 썸네일을 만드는 목록. 배열 순서대로 화면에 표시된다.
// 이 목록을 비우면 선택 버튼과 썸네일도 표시되지 않는다.
export const cameras: Camera[] = ["TOP VIEW", "ROBOT GRIPPER", "SIDE VIEW"];
