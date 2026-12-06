# STATUS: DONE | 관제
"""시작할 때 설정을 검사한다. 잘못된 카메라·자세·단계 설정을 시연 중이 아니라 바로 알 수 있게."""
from work_common.recipe import step_ids

PROCESSES = ('board_check', 'table_scan', 'hook_refine', 'table_refine', 'hang_check', 'assembly')
# hang_check 는 pose 를 쓰지 않는다: 로봇이 공구를 쥔 채 후크 좌표(비전) + robot.yaml hang_view 로 계산한 자세로 간다
BOARD_POSE = 'board'      # hook_refine 전용: 타공판 공구 앞. 로봇이 side_view 좌표 + robot.yaml board 로 계산 (MoveTo point_mm)
TABLE_POSE = 'table'      # table_refine 전용: 작업대 공구 위. 로봇이 top_view 좌표 + robot.yaml table.view_* 로 계산 (MoveTo point_mm)
REFINE_POSES = {'hook_refine': BOARD_POSE, 'table_refine': TABLE_POSE}   # 손목 depth 로 다시 재는 과정 -> 좌표로 계산하는 자세
POINT_POSES = frozenset(REFINE_POSES.values())                          # poses.yaml 이 아니라 MoveTo point_mm 로 계산하는 자세


def config_problems(cfg):
    out, views, t, llm = [], cfg.control.get('views') or {}, cfg.control['timeouts_s'], cfg.load('llm')
    for process in PROCESSES:
        v = views.get(process) or {}
        view, pose = v.get('view'), v.get('pose')
        if view not in cfg.cameras:
            out.append(f'views.{process}: 카메라 {view!r} 가 cameras.yaml 에 없음')
            continue
        if process == 'hang_check':
            if not cfg.is_wrist(view):
                out.append(f'views.hang_check: 손목 카메라여야 함 ({view})')
            if pose:
                out.append('views.hang_check: pose 를 쓰지 않음 (로봇이 후크 좌표로 계산)')
            continue
        if process in REFINE_POSES:
            want = REFINE_POSES[process]
            if not cfg.is_wrist(view) or pose != want:
                out.append(f"views.{process}: 손목 카메라 + pose: {want} 여야 함 ({view}, {pose})")
            continue
        if pose in POINT_POSES:
            owner = next(p for p, q in REFINE_POSES.items() if q == pose)
            out.append(f'views.{process}: pose {pose!r} 는 {owner} 에서만 쓴다')
            continue
        if cfg.is_wrist(view) and not pose:
            out.append(f'views.{process}: 손목 카메라({view})는 pose 가 필요함')
        if pose and pose not in cfg.poses:
            out.append(f'views.{process}: 자세 {pose!r} 가 poses.yaml 에 없음')
    for mine, theirs in (('llm', 'timeout_s'), ('judge', 'judge_timeout_s')):
        if t[mine] <= llm[theirs]:
            out.append(f'control.yaml timeouts_s.{mine} 는 llm.yaml {theirs} 보다 길어야 함')
    out += _vision_time(cfg, t['service'])
    try:
        step_ids(cfg.recipe)
    except (KeyError, TypeError, ValueError) as e:
        out.append(f'recipe.yaml: {e!r}')
    return out + _names(cfg)


def _vision_time(cfg, service_s):
    """비전 응답이 관제 대기 시간 안에 오는지. 영상 대기(udp 는 더 김) + 추론, 점검은 카메라마다 기다린다."""
    cam = cfg.load('cameras')
    wait = max(cam['settle_s'], cam['udp']['settle_s']) + cam['frame_timeout_s']
    check = cam['frame_timeout_s'] * (len(cfg.cameras) + 1)      # 손목 depth 까지
    out = []
    if service_s <= wait + 1.0:
        out.append(f'control.yaml timeouts_s.service({service_s}s) 가 영상 대기 {wait:.1f}s + 추론보다 짧음')
    if service_s <= check:
        out.append(f'control.yaml timeouts_s.service({service_s}s) 가 카메라 점검 최대 {check:.1f}s 보다 짧음')
    return out


def _names(cfg):
    """설정 파일끼리 이름이 맞는지 (오타가 시연 중에 '공구가 안 보여요' 로 나타나지 않게)."""
    out, tools, poses = [], set(cfg.tools), cfg.poses
    for s in cfg.recipe.get('steps') or []:
        out += [f"recipe.yaml {s.get('id')}: 공구 {t!r} 가 tools.yaml 에 없음" for t in s.get('tools') or [] if t not in tools]
    if not cfg.hooks:
        out.append('board.yaml hooks 가 비었음')
    trays = cfg.control['fetch'].get('trays') or []
    if 'trays' in cfg.control['fetch'] and not trays:
        out.append('명시한 구형 전달 설정 control.yaml fetch.trays 가 비었음')
    out += [f'control.yaml fetch.trays: 자세 {t!r} 가 poses.yaml 에 없음' for t in trays if t not in poses]
    for name, part in (('robot.yaml grip', cfg.load('robot').get('grip') or {}),
                       ('cameras.yaml tools', cfg.load('cameras').get('tools') or {})):
        out += [f'{name}: {t!r} 가 tools.yaml 에 없음' for t in part if t not in tools]
    rois = cfg.cameras.get(cfg.control['views']['board_check']['view'], {}).get('hook_rois') or {}
    out += [f'cameras.yaml hook_rois: {h!r} 가 board.yaml hooks 에 없음' for h in rois if h not in cfg.hooks]
    return out
