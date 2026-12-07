# 손목 손바닥 Depth V2 — Ring 내부 및 대체점

기준: main `89c6df6fe01f9f5f2021db10d860256edfc97e2d`. V1 대신 적용.

- 동일한 cached RGB-D에서 MediaPipe의 실제 랜드마크 0,5,9,13,17을 `palm_landmarks_uv`로 전달한다. `LocatePalmMask`와 `MeasureHandFrame` 인터페이스 변경 때문에 모든 PC에서 동일 브랜치/인터페이스를 클린 빌드하고 재시작해야 한다.
- 공구 본체 마스크는 2px 확장 후 제외. Ring 모델의 `ring`만 ROI로 사용하며 `pin`은 사용하지 않는다. Ring ROI의 독립적인 가까운 표면(최소 7픽셀)과 외부 손바닥의 유효한 Depth(최소 30픽셀, P90-P10 <=20mm)를 찾는다. 가까운 표면 P90과 외부 손바닥 P50이 25mm 이상 분리되어야 하며, 외부 손바닥 P50±10mm에 속하는 실제 관측 픽셀만 복원 후보로 사용한다. 결측, 모호한 영역, 공구 본체와 겹친 부분은 제외한다. 가까운 표면/나머지 ROI는 2px 확장한다. Ring 내부를 기하학적으로 추측하거나 Depth를 보간하지 않는다.
- 기존 P0 중심 및 P1~P5=(center+landmark)/2 를 사용한다. P0 실패 시 각 후보의 실제 관측 Depth, 12px 원의 65% 지지율, P90-P10 <=20mm, 기존 높이·65mm XY·15mm 내부·7×7/30픽셀 검사를 적용한다. 중심에서 재투영 25px 및 측면 25mm 이내, 최소 두 실제 측정점이 동일 연결 성분에 속하고 12px 이상 분리되며 깊이/BASE Z 차이 20mm 이하일 때 가장 중심에 가까운 실제 측정점을 선택한다. 알려지지 않은 중앙 전경과 단일 후보는 거부한다. 후보 ID가 바뀌면 비전 안정성 표본을 초기화한다. 3표본/0.5초/10mm, 1.5초 유효시간, 전체 8초 예산과 로봇 안전 검사 유지.
- Ring 내부 후보와 외부가 Ring에 의해 분리된 경우, 복원 검증된 후보 위치의 연결 성분만 측정하며 다른 유효 성분의 깊이 P90-P10이 20mm 이하인 경우에만 허용한다. 임의의 분리 성분 선택이나 합성 좌표는 금지한다.
- **대체점은 기본적으로 진단 전용이다.** P0 실패 시 `alternate_xyz`를 로그/NPZ로 남기고 HOLD. 실제 대체점을 인계 목표로 사용할 경우 팀의 안전 검토 및 작업자 없는 검증을 완료한 뒤에만 비전 노드 시작 전에 `WORK_HAND_ALLOW_ALTERNATE=1`을 설정한다. 기본값 0이며 `unset WORK_HAND_ALLOW_ALTERNATE` 후 재시작하면 비활성화된다. P0의 관측된 Ring 내부 측정은 기본 적용. 모델/표면 검증이 실패하면 HOLD. 실제 로봇 경로와 힘 제한은 변경하지 않는다.

## 디버그

기존 `vision_preview:=true`와 `/work/vision/preview/robot_view/compressed`에서 손바닥/Depth/공구/Ring 및 P0~P5 유효 여부, 선택점 십자를 확인한다. Ring 제외 영역 주황, 복원 후보 초록. 실패 로그 `HAND_DEPTH_DEBUG`에는 Depth 통계, 복원 픽셀 수, 대체점 XYZ, 모델 추론 시간이 포함된다.

실패한 RGB-D 원본 및 마스크/후보 기록은 선택적으로 저장한다.

```bash
export WORK_HAND_DEBUG_DIR="$HOME/handoff_debug"
```

실행당 최대 12개, 1초 간격 NPZ, 기본 비활성화. 동기 저장으로 지연이 발생할 수 있으며 작업자 영상의 보관·공유에 유의한다. `unset WORK_HAND_DEBUG_DIR` 후 노드 재시작으로 비활성화.

## 검증

```bash
python -m pytest -v work_vision/test/test_hand_occlusion.py work_vision/test/test_hand_surface.py work_vision/test/test_hand_depth.py work_vision/test/test_hand_frame_invalidation.py work_control/test/test_handoff_frame_flow.py work_hand/test/test_wrist_palm_mask.py
```

합성 테스트는 실제 Ring 모델의 정확도, 깊이 구분 성능, 실제 인계 안전성을 보장하지 않는다. 특히 Ring 내부의 깊이가 손과 비슷하면 구분을 보장할 수 없다. 장비 시험에서 두 모델의 추론 시간과 안정성, 실제 측정점의 적절성을 확인한다.
