# STATUS: DONE | 관제 | TODO(P1): 쥐고 있는 공구 바로 건네기
"""정리.
시작 점검에서 걸기(hang_check)가 안 되면 TIDY·STOW 모두 집기 전에 멈춘다.
TIDY: 작업대(table_scan) 확인 -> 공구마다 STOW 작업을 큐에 넣는다 (낮은 우선순위).
STOW: 빈 후크 고르기(아무 빈 후크, board.yaml 위치가 있는 것) -> 다시 찾기(table_scan: 촬영 위치용 XY 만)
      -> table_refine: 그 공구 위(MoveTo 'table')에서 손목 RGB-D 로 잡을 점·yaw·방향
         (손목도 손잡이 쪽을 모르면 집지 않고 멈춘다 -> 그 공구는 작업대에 남는다)
      -> PickPlace(TABLE -> HANG_VIEW, hook_mm): 집어서 쥔 채 그 후크 앞 촬영 자세로 (로봇이 후크 좌표로 계산)
      -> LocateHang(hang_check 손목 카메라): 고리(ring)·걸쇠(pin) 위치. 걸쇠가 그 후크 위치(y, z)와 pin_match_mm 안인지 확인
      -> PickPlace(HAND -> HOOK, ring/pin): 로봇이 보정해서 건다 -> board_check 확인.
      LocateHang 이 실패하면 공구를 쥔 채 멈추고(pause) 작업자에게 알린다.
STOW 사이사이에 FETCH 가 끼어들 수 있다 (scheduler 규칙)."""
import math
import os

from work_common.types import JobKind, Outcome, ToolLocation

from ..scheduler import Job
from .base import TaskEnd, hold


def _hang_ready(ctx):
    """시작 점검에서 걸기(hang_check: 손목 영상·depth·보정·걸기 모델)가 안 되면 집기 전에 멈춘다
    (공구를 쥔 다음에 알게 되면 쥔 채 멈춰야 하므로)."""
    ctx.require_ready('hang_check', '걸기 준비가 안 돼서 정리할 수 없어요.')


def run_tidy(ctx):
    _hang_ready(ctx)
    if ctx.cfg.control['tidy'].get('vision_order') is True:
        return _run_vision_order_tidy(ctx)
    rnd = ctx.job.payload.get('round', 0)
    cands = [t for t in ctx.locate('table_scan') if t.class_id in ctx.cfg.tools]
    pending = set(ctx.sched.pending_items(JobKind.STOW))
    cands = [c for c in cands if c.class_id not in pending]
    if not cands:
        if rnd == 0:
            ctx.announce('정리할 공구가 없어요.')
        else:
            ctx.announce('정리 끝났어요.')
        return Outcome.PASS, 'tidy_done'
    if rnd >= ctx.cfg.control['tidy']['max_rounds']:
        ctx.announce('몇 개는 정리하지 못했어요. 확인해 주세요.')
        return Outcome.HOLD, 'tidy_rounds_exceeded'
    with ctx.commit():
        for c in cands:
            ctx.world.set_tool(c.class_id, ToolLocation.FLOOR)
            ctx.sched.submit(Job(JobKind.STOW, c.class_id, 'system'))    # 좌표는 STOW 가 새로 잰다
        ctx.sched.submit(Job(JobKind.TIDY, f'rescan_{rnd + 1}', 'system', {'round': rnd + 1}))
    if rnd == 0:
        ctx.announce(f'공구 {len(cands)}개 정리할게요.')
    return Outcome.PASS, f'stow_queued:{len(cands)}'


def _run_vision_order_tidy(ctx):
    """Opt-in: use a local wrist response to choose one existing STOW job.

    STOW remeasures the chosen class before picking. No grasp pose is cached.
    A failed vision service remains HOLD; do not hide calibration/transport errors.
    """
    if (ctx.cfg.load('cameras').get('table_overlap') or {}).get('mode') != 'guard':
        hold('vision_order_requires_overlap_guard')
    ctx.require_ready('table_refine', '손목 카메라 준비가 안 됐어요.')
    rough = [t for t in ctx.locate('table_scan') if t.class_id in ctx.cfg.tools]
    if not rough:
        ctx.announce('정리할 공구가 없어요.')
        return Outcome.PASS, 'tidy_done'
    if len({t.class_id for t in rough}) != len(rough):
        hold('vision_order_duplicate_tool_class')
    # Existing max_rounds remains a per-class attempt limit for this opt-in flow.
    attempts = dict(ctx.job.payload.get('vision_order_attempts', {}))
    limit = int(ctx.cfg.control['tidy']['max_rounds'])
    if limit <= 0:
        hold('tidy_rounds_exceeded')
    def reserved():
        return set(ctx.sched.pending_items(JobKind.FETCH)) | set(ctx.sched.pending_items(JobKind.STOW))
    allowed = {t.class_id for t in rough if attempts.get(t.class_id, 0) < limit} - reserved()
    if not allowed:
        return Outcome.HOLD, 'vision_order_no_unreserved_candidate'
    for aim in rough:
        if aim.class_id not in allowed:
            continue
        ctx.check_stop()
        # Empty filter: vision can return a different visible, admissible tool.
        targets = ctx.locate('table_refine', (), point=aim.point_mm, preserve_order=True)
        for target in targets:
            if target.class_id not in allowed or not target.heading_known:
                continue
            # locate() already rejects non-finite coordinates/low confidence.
            if not 0 <= target.yaw_deg < 360 or not ctx.min_conf <= target.confidence <= 1:
                continue
            tool = target.class_id
            with ctx.commit():
                if tool in reserved():
                    continue
                # Queue the existing STOW, then a fresh TIDY scan. The scheduler
                # already orders equal-priority jobs by creation time; FETCH wins.
                ctx.sched.submit(Job(JobKind.STOW, tool, 'system',
                                     {'vision_order_selected': True}))
                ctx.world.set_tool(tool, ToolLocation.FLOOR)
                attempts[tool] = attempts.get(tool, 0) + 1
                ctx.sched.submit(Job(JobKind.TIDY, f'vision_rescan_{ctx.job.job_id}',
                                     'system', {'vision_order_attempts': attempts}))
            ctx.event(f'vision_order: aim={aim.class_id}, queued={tool}')
            return Outcome.PASS, f'stow_queued:{tool}'
    return Outcome.HOLD, 'vision_order_no_eligible_target'


def run_stow(ctx):
    tool = ctx.job.item
    _hang_ready(ctx)
    hooks = ctx.inspect_board()
    if any(h.occupied and h.class_id == tool for h in hooks):
        return Outcome.PASS, 'already_on_board'
    hook, hook_mm = _choose_hook(ctx, hooks)
    if not hook:
        ctx.announce('빈 후크가 없어서 걸 수 없어요.')
        hold('no_empty_hook')
    # 스캔 후 작업자가 가져갔을 수 있다 -> 다시 찾지 못하면 옛 좌표로 움직이지 않는다
    found = ctx.locate('table_scan', [tool])
    if not found:
        ctx.world.set_tool(tool, ToolLocation.UNKNOWN)
        ctx.announce(f'{ctx.tool_name(tool)} 위치가 바뀌어서 정리하지 않을게요.')
        hold('tool_moved_before_stow')
    # Ranked TIDY uses the same relaxed policy at the actual fresh remeasurement.
    # On failure before gripping, the already queued TIDY rescan can choose again.
    ranked = ctx.job.payload.get('vision_order_selected') is True
    target = ctx.refine_on_table(tool, found[0], ranked=ranked)
    held = ctx.pick_place(tool, 'TABLE', 'HANG_VIEW', hook, target=target, hook_mm=hook_mm)
    hang = _measure_hang(ctx, tool, hook, hook_mm, held.reached_posx)
    plan = None
    samples = int(os.environ.get('WORK_RL_SAMPLES') or ctx.cfg.control['tidy'].get('hang_samples') or 1)
    if samples >= 2:
        plan = hang
        hang = _measure_hang(ctx, tool, hook, hook_mm, held.reached_posx,
                             stage='REINFORCE', prefix='리인포스 2차 측정: ')
    ctx.pick_place(tool, 'HAND', 'HOOK', hook, hang=hang, hang_plan=plan)
    hooks = ctx.inspect_board(after_motion=True)
    if not any(h.hook_id == hook and h.occupied and h.class_id == tool for h in hooks):
        ctx.world.set_tool(tool, ToolLocation.UNKNOWN)
        hold(f'hang_not_confirmed:{hook}', pause=True)
    ctx.world.set_tool(tool, ToolLocation.SLOT, hook)
    return Outcome.PASS, f'stowed:{hook}'


def _measure_hang(ctx, tool, hook, hook_mm, capture_posx, **log_fields):
    try:
        hang = ctx.locate_hang(hook, capture_posx, **log_fields)
    except TaskEnd:
        ctx.world.set_tool(tool, ToolLocation.UNKNOWN)
        ctx.announce(f'{ctx.tool_name(tool)} 거는 위치를 못 찾았어요. 로봇이 공구를 들고 있으니 확인해 주세요.')
        raise
    off = math.hypot(hang.pin_mm[1] - hook_mm[1], hang.pin_mm[2] - hook_mm[2])
    if off > ctx.cfg.control['tidy']['pin_match_mm']:       # 화면 가운데 걸쇠가 다른 후크의 것
        ctx.world.set_tool(tool, ToolLocation.UNKNOWN)
        ctx.announce(f'{hook} 걸쇠를 확인하지 못했어요. 로봇이 공구를 들고 있으니 확인해 주세요.')
        hold(f'pin_not_at_hook:{hook} ({off:.0f}mm)', pause=True)
    return hang


def _choose_hook(ctx, hooks):
    """빈 후크 중 side_view 좌표가 있는 첫 후크 (board.yaml hooks 순서). 반환: (hook_id, hook_mm) 또는 ('', None)"""
    order = {h: i for i, h in enumerate(ctx.cfg.hooks)}
    for h in sorted((h for h in hooks if not h.occupied and h.hook_id in order), key=lambda h: order[h.hook_id]):
        point = ctx.hook_point(h)
        if point is not None:
            return h.hook_id, point
    return '', None
