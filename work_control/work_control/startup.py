# STATUS: DONE | 관제
"""시작할 때 설정을 검사한다. 잘못된 카메라·자세·단계 설정을 시연 중이 아니라 바로 알 수 있게."""
from work_common.recipe import step_ids

PROCESSES = ('board_check', 'table_scan', 'table_refine', 'hook_refine', 'assembly')
HOOK_POSE = 'hook'                 # hook_refine 전용: 후크마다 board.yaml view_pose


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
        if pose == HOOK_POSE and process == 'hook_refine':
            poses = [h.get('view_pose') for h in cfg.hooks.values()]
        else:
            poses = [pose] if pose else []
        out += [f'views.{process}: 자세 {p!r} 가 poses.yaml 에 없음' for p in poses if p not in cfg.poses]
    for mine, theirs in (('llm', 'timeout_s'), ('judge', 'judge_timeout_s')):
        if t[mine] <= llm[theirs]:
            out.append(f'control.yaml timeouts_s.{mine} 는 llm.yaml {theirs} 보다 길어야 함')
    try:
        step_ids(cfg.recipe)
    except (KeyError, TypeError, ValueError) as e:
        out.append(f'recipe.yaml: {e!r}')
    return out
