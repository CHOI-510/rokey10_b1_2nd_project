"""Presentation only: keep original diagnostics and split fields into readable lines."""
import re

TITLES = {
    'START': '걸기 검사 시작', 'CONFIG': '보정 및 재시도 설정',
    'ATTEMPT': '측정 시도', 'FRAME': 'RGB-D 프레임', 'YOLO': '모델 추론',
    'DET': '검출 마스크', 'SELECT': '선택된 대상', 'GEOMETRY': '픽셀 기준점',
    'RING': '고리 좌표', 'PIN': '걸쇠 좌표', 'BOARD': '타공판 평면',
    'DEPTH': '타공판 Depth 표본', 'DEPTH_HIST': '대표 평면 분포',
    'DEPTH_PLANE': '평면 품질 검사', 'HOOK_MATCH': '목표 후크 비교',
    'SUCCESS': '측정 성공', 'FAIL': '최종 실패', 'ATTEMPT_FAIL': '시도 실패',
    'ring': '고리 마스크', 'pin': '걸쇠 마스크',
}
FIELDS = {
    'view': '카메라', 'capture_posx': '촬영 TCP (mm/deg)', 'model_ready': '모델 준비',
    'validated': '실측 검증 플래그', 'rectified': '왜곡 보정 플래그', 'repair': '복구 사용',
    'attempts': '최대 시도', 'budget': '시간 예산', 'ring_plane': '고리 평면 (TCP)',
    'protrusion_mm': '걸쇠 돌출 길이 (mm)', 'hook_ref': '목표 후크 BASE (mm)', 'yz_tol': 'YZ 허용 오차 (mm)',
    'rgb': 'RGB 크기', 'depth': 'Depth 크기', 'scale_m': 'Depth 단위 (m/unit)', 'wait': '수신 시간',
    'count': '검출 수', 'inference': '추론 시간', 'retina': 'Retina Masks',
    'class': '종류', 'conf': '신뢰도 (0~1)', 'components': '연결 성분 수', 'areas': '성분 면적 (px)',
    'dominant': '최대 성분 비율', 'ring_conf': '고리 신뢰도', 'pin_conf': '걸쇠 신뢰도',
    'mode': '복구 방식', 'modes': '복구 방식 (고리/걸쇠)', 'removed': '제거 픽셀 수',
    'added': '추가 픽셀 수', 'kernel': '복구 커널', 'overlap': '중첩 픽셀 수',
    'uv': '기준 픽셀', 'ring_uv': '고리 중심 (px)', 'pin_uv': '걸쇠 끝 (px)',
    'tcp': 'TCP 좌표 (mm)', 'base': 'BASE 좌표 (mm)', 'plane_point': '평면 기준점 (mm)',
    'normal': '평면 법선', 'roi': '측정 ROI (px)', 'stride': '표본 간격 (px)',
    'eligible': '측정 후보 수', 'valid': '유효 표본 수', 'ratio': '표본 비율',
    'bins': 'Histogram 구간 수', 'selected': '선택 구간 (mm)', 'support': '대표 평면 표본 수',
    'p10': 'P10 (mm)', 'median': '중앙값 (mm)', 'p90': 'P90 (mm)', 'spread': '편차 P90-P10',
    'span_px': '표본 분포 폭/높이 (px)', 'xyz_error': '목표 대비 XYZ 오차 (mm)',
    'yz_error': 'YZ 오차', 'limit': '허용 한계', 'attempt': '시도 번호',
    'ring': '고리 BASE (mm)', 'pin': '걸쇠 BASE (mm)', 'offset': 'Pin - Ring (mm)',
    'elapsed': '소요 시간', 'reason': '실패 원인',
}


def hang_message(message):
    # Split only known key=value boundaries; retain the entire original value,
    # including lists, spaces, negative values, and error reasons.
    head, _, body = message.partition(' ')
    if head not in TITLES:
        return message
    pattern = r'(?<!\S)(' + '|'.join(map(re.escape, FIELDS)) + r')='
    matches = list(re.finditer(pattern, body))
    if not matches:
        return TITLES[head] + (' | ' + body if body else '')
    prefix = body[:matches[0].start()].strip()
    lines = [TITLES[head] + (' | ' + prefix if prefix else '')]
    for i, m in enumerate(matches):
        end = matches[i+1].start() if i+1 < len(matches) else len(body)
        value = body[m.end():end].strip()
        lines.append(f'    {FIELDS[m.group(1)]}: {value}')
    return '\n'.join(lines)
