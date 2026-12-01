# STATUS: DONE | 관제 | TODO(P1): 쥐고 있는 공구 바로 건네기
"""정리.
TIDY: 작업대(table_scan) 확인 -> 공구마다 STOW 작업을 큐에 넣는다 (낮은 우선순위).
STOW: 빈 후크 고르기(기본은 공구 자기 자리만) -> 다시 찾기 -> (위/아래 모르면 table_refine 재측정)
      -> PickPlace(TABLE -> HANG_VIEW): 집어서 쥔 채 그 후크의 hang_view_pose 로
      -> LocateHang(hang_check 손목 카메라): 고리(ring)·걸쇠(pin) 위치
      -> PickPlace(HAND -> HOOK, ring/pin): 로봇이 보정해서 건다 -> board_check 확인.
      LocateHang 이 실패하면 공구를 쥔 채 멈추고(pause) 작업자에게 알린다.
STOW 사이사이에 FETCH 가 끼어들 수 있다 (scheduler 규칙)."""
from work_common.types import JobKind, Outcome, ToolLocation

from ..scheduler import Job
from .base import TaskEnd, hold

SIZE = {'S': 0, 'M': 1, 'L': 2}


def run_tidy(ctx):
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


def run_stow(ctx):
    tool = ctx.job.item
    hooks = ctx.inspect_board()
    if any(h.occupied and h.class_id == tool for h in hooks):
        return Outcome.PASS, 'already_on_board'
    hook = _choose_hook(ctx, tool, [h.hook_id for h in hooks if not h.occupied])
    if not hook:
        if not ctx.cfg.control['tidy'].get('any_hook'):
            ctx.announce(f'{ctx.tool_name(tool)} 자리가 비어 있지 않아서 걸 수 없어요.')
        hold('no_empty_hook')
    # 스캔 후 작업자가 가져갔을 수 있다 -> 다시 찾지 못하면 옛 좌표로 움직이지 않는다
    found = ctx.locate('table_scan', [tool])
    if not found:
        ctx.world.set_tool(tool, ToolLocation.UNKNOWN)
        ctx.announce(f'{ctx.tool_name(tool)} 위치가 바뀌어서 정리하지 않을게요.')
        hold('tool_moved_before_stow')
    target = found[0]
    if not target.heading_known:            # 걸려면 위/아래(고리 쪽)를 알아야 함 -> 가까이서 재측정
        near = ctx.locate('table_refine', [tool])
        if near and near[0].heading_known:
            target = near[0]
        else:
            ctx.announce(f'{ctx.tool_name(tool)} 방향을 모르겠어요. 작업대 앞에서 봤을 때 고리가 오른쪽으로 가게 놔 주세요.')
            hold('heading_unknown')
    held = ctx.pick_place(tool, 'TABLE', 'HANG_VIEW', hook, target=target)
    try:
        hang = ctx.locate_hang(hook, held.reached_posx)
    except TaskEnd:
        ctx.world.set_tool(tool, ToolLocation.UNKNOWN)
        ctx.announce(f'{ctx.tool_name(tool)} 거는 위치를 못 찾았어요. 로봇이 공구를 들고 있으니 확인해 주세요.')
        raise
    ctx.pick_place(tool, 'HAND', 'HOOK', hook, hang=hang)
    hooks = ctx.inspect_board(after_motion=True)
    if not any(h.hook_id == hook and h.occupied and h.class_id == tool for h in hooks):
        ctx.world.set_tool(tool, ToolLocation.UNKNOWN)
        hold(f'hang_not_confirmed:{hook}', pause=True)
    ctx.world.set_tool(tool, ToolLocation.SLOT, hook)
    return Outcome.PASS, f'stowed:{hook}'


def _choose_hook(ctx, tool, empty):
    """비어 있는 후크 중 공구의 기본 후크(board.yaml default_tool)를 고른다.
    tidy.any_hook: true 일 때만 기본 후크가 차 있으면 크기가 맞는 다른 빈 후크를 쓴다
    (후크 자세는 기본 공구 기준이라 로봇이 공구별로 보정해야 한다: tools.yaml loop_to_grasp_mm)."""
    hooks = ctx.cfg.hooks
    own = [h for h in empty if hooks[h].get('default_tool') == tool]
    if own or not ctx.cfg.control['tidy'].get('any_hook'):
        return own[0] if own else ''
    need = SIZE.get(ctx.cfg.tools[tool].get('hook_size', 'S'), 0)
    fits = [h for h in empty if SIZE.get(hooks[h].get('size', 'L'), 2) >= need]
    return fits[0] if fits else ''
