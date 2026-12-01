# STATUS: DONE | 관제 | 조립 판단 단독 시험 (교체하지 않음)
"""사진 파일로 판단 코드를 바로 돌려 본다. 관제·로봇·카메라 노드 없이 된다 (GPT-4o 를 부르므로 API 비용 발생).
  ros2 run work_assembly try_judge step1 a.jpg b.jpg
  ros2 run work_assembly try_judge step2 ~/judge_test/step2_bad/ --truth FAIL
판단 코드는 assembly_node.py 가 import 한 것을 그대로 쓴다 (그쪽 import 한 줄만 바꾸면 여기도 바뀐다).
--truth 를 주면 맞힌 수와, 정답이 FAIL 인데 PASS 로 본 수(가장 위험한 실수)를 센다."""
import argparse
import glob
import os
import time
from collections import Counter

import yaml
from ament_index_python.packages import get_package_share_directory
from work_common.config import Config
from work_common.openai_client import LlmClient, LlmUnavailable

from .assembly_node import Judge             # 노드와 같은 판단 코드
from .judgement import check_criteria, check_result

EXTS = ('.jpg', '.jpeg', '.png')


def photo_paths(paths):
    """파일과 폴더(안의 jpg·png)를 섞어 받는다."""
    out = []
    for p in paths:
        p = os.path.expanduser(p)
        if os.path.isdir(p):
            out += sorted(f for f in glob.glob(os.path.join(p, '*')) if f.lower().endswith(EXTS))
        else:
            out.append(p)
    return out


def read_jpeg(path):
    with open(path, 'rb') as f:
        data = f.read()
    if path.lower().endswith(('.jpg', '.jpeg')):
        return data
    import cv2                                   # png 는 노드가 받는 것과 같은 jpeg 로 바꾼다
    import numpy as np
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError('사진을 읽을 수 없음')
    return cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()


def main(argv=None):
    ap = argparse.ArgumentParser(description='사진으로 조립 판단 시험 (API 비용 발생)')
    ap.add_argument('step_id', help='criteria.yaml 의 단계 ID (start, step1, ...)')
    ap.add_argument('photos', nargs='+', help='사진 파일 또는 폴더')
    ap.add_argument('--truth', choices=['PASS', 'FAIL'], help='이 사진들의 정답 (정확도 계산)')
    a = ap.parse_args(argv)

    share = get_package_share_directory('work_assembly')
    with open(os.path.join(share, 'config', 'criteria.yaml'), encoding='utf-8') as f:
        criteria = yaml.safe_load(f)
    cfg = Config()
    check_criteria(criteria, cfg.recipe)
    if a.step_id not in criteria['steps']:
        raise SystemExit(f'단계 ID 가 없음: {a.step_id} (criteria.yaml: {", ".join(criteria["steps"])})')
    lcfg = cfg.load('llm')
    llm = LlmClient(lcfg, timeout_s=lcfg['judge_timeout_s'])
    if not llm.ready:
        raise SystemExit('OpenAI 를 쓸 수 없음 (.env 의 OPENAI_API_KEY 또는 openai 패키지)')
    judge = Judge(llm, criteria, os.path.join(share, 'references'))

    files = photo_paths(a.photos)
    if not files:
        raise SystemExit('사진이 없음')
    count, times = Counter(), []
    for path in files:
        name = os.path.basename(path)
        try:
            jpeg = read_jpeg(path)
            t = time.monotonic()
            j = check_result(judge.judge(a.step_id, jpeg), criteria['min_confidence'])
            times.append(time.monotonic() - t)
        except LlmUnavailable as e:
            count['ERROR'] += 1
            print(f'{name}: API 실패 {e}')
            continue
        except (OSError, AttributeError, KeyError, TypeError, ValueError) as e:
            count['ERROR'] += 1
            print(f'{name}: 형식 오류 {e!r}')
            continue
        count[j.verdict] += 1
        print(f'{name}: {j.verdict} ({j.confidence:.2f}, {times[-1]:.1f}s) {j.advice}')

    print('\n' + '  '.join(f'{k}={count[k]}' for k in ('PASS', 'FAIL', 'UNSURE', 'ERROR')) + f'  (총 {len(files)}장)')
    if times:
        limit = lcfg['judge_timeout_s']
        print(f'시간: 평균 {sum(times) / len(times):.1f}s, 최대 {max(times):.1f}s (llm.yaml judge_timeout_s={limit})'
              + ('  <- 제한에 가까움. 사진 수·image_detail 을 줄이거나 제한을 늘린다' if max(times) > 0.7 * limit else ''))
    if a.truth:
        print(f'정답 {a.truth}: 맞힘 {count[a.truth]}/{len(files)}')
        if a.truth == 'FAIL' and count['PASS']:
            print(f'!! 미완성을 PASS 로 본 사진 {count["PASS"]}장. 기준 문장·정답 사진·min_confidence 를 고친다')


if __name__ == '__main__':
    main()
