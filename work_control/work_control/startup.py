# STATUS: DONE | 관제
"""시작할 때 설정을 검사한다. 잘못된 카메라·자세·단계 설정을 시연 중이 아니라 바로 알 수 있게."""
from work_common.recipe import step_ids

PROCESSES = ('board_check', 'table_scan', 'table_refine', 'hook_refine', 'hang_check', 'assembly')
HOOK_POSE = 'hook'                 # hook_refine 전용: 후크마다 board.yaml view_pose
HANG_POSE = 'hang'                 # hang_check 전용: 후크마다 board.yaml hang_view_pose (PickPlace 가 쥔 채 이동)


def config_problems(cfg):
    out, views, t, llm = [], cfg.control.get('views') or {}, cfg.control['timeouts_s'], cfg.load('llm')
    for process in PROCESSES:
        v = views.get(process) or {}
        view, pose = v.get('view'), v.get('pose')
        if view not in cfg.cameras:
            out.append(f'views.{process}: 카메라 {view!r} 가 cameras.yaml 에 없음')
            continue
        if cfg.is_wrist(view) and not pose:
            out.append(f'views.{process}: 손목 카메라({view})는 pose 가 필요함')
        if process == 'hang_check' and not cfg.is_wrist(view):
            out.append(f'views.hang_check: 손목 카메라여야 함 ({view})')
        if pose == HOOK_POSE and process == 'hook_refine':
            poses = [h.get('view_pose') for h in cfg.hooks.values()]
        elif pose == HANG_POSE and process == 'hang_check':
            poses = [h.get('hang_view_pose') for h in cfg.hooks.values()]
        else:
            poses = [pose] if pose else []
        out += [f'views.{process}: 자세 {p!r} 가 poses.yaml 에 없음' for p in poses if p not in cfg.poses]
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
    for h, c in cfg.hooks.items():
        if c.get('default_tool') and c['default_tool'] not in tools:
            out.append(f"board.yaml {h}: default_tool {c['default_tool']!r} 가 tools.yaml 에 없음")
        if c.get('view_pose') not in poses:
            out.append(f"board.yaml {h}: view_pose {c.get('view_pose')!r} 가 poses.yaml 에 없음")
    trays = cfg.control['fetch'].get('trays') or []
    if not trays:
        out.append('control.yaml fetch.trays 가 비었음')
    out += [f'control.yaml fetch.trays: 자세 {t!r} 가 poses.yaml 에 없음' for t in trays if t not in poses]
    areas = cfg.load('board').get('tray_areas_mm')
    if areas:
        ids = [a.get('id') for a in areas]
        out += [f'board.yaml tray_areas_mm: id {i!r} 가 control.yaml fetch.trays 에 없음' for i in ids if i not in trays]
        out += [f'board.yaml tray_areas_mm: 트레이 칸 {t!r} 의 영역이 없음' for t in trays if t not in ids]
    return out
