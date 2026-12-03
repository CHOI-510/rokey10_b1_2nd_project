# STATUS: DONE | 관제
"""공구 꺼내서 건네기 (FETCH).
1. 타공판(board_check: 점유 + side_view 로 잰 공구 중앙)
   -> hook_refine: 로봇이 그 공구 앞으로(MoveTo 'board') -> 비전이 손목 RealSense depth 로 잡을 점(3D)
   -> PickPlace(HOOK -> 놓는 자리, 그 점): 로봇이 들어가 잡고 들어 올려 뺀다 (로봇은 카메라를 쓰지 않는다)
2. 작업대(table_scan: top_view 로 대략 위치)
   -> table_refine: 로봇이 그 공구 위로(MoveTo 'table') -> 비전이 손목 RealSense depth 로 잡을 점(3D)·yaw
   -> PickPlace(TABLE -> 놓는 자리, 그 점)
   단, 방금 건넨(HANDED) 공구가 놓는 자리 근처(fetch.handed_radius_mm)에 그대로 있으면 다시 집지 않고 알린다
3. 둘 다 없으면 HANDED 기록 여부에 따라 안내
순서는 world 의 마지막 기록으로 정한다 (FLOOR 였으면 작업대 먼저).
트레이 칸 점유 규칙(차 있으면 멈춤)은 없앴다. 놓는 자리는 나중에 손 위치(MediaPipe)로 바뀔 예정."""
from work_common.types import Outcome, ToolLocation

from .base import hold


def run(ctx):
    tool = ctx.job.item
    name = ctx.tool_name(tool)
    cfg = ctx.cfg.control['fetch']
    for place in ctx.world.search_order(tool):
        if place == 'board' and _from_board(ctx, tool, cfg):
            break
        if place == 'table':
            got = _from_table(ctx, tool, cfg)
            if got == 'already_at_drop':
                ctx.announce(f'{name}는 놓는 자리에 이미 있어요.')
                return Outcome.PASS, 'already_at_drop'
            if got:
                break
    else:
        if ctx.world.location(tool) == ToolLocation.HANDED:
            ctx.announce(f'{name}는 아까 드렸어요. 다 쓰셨으면 작업대에 올려 주세요.')
            return Outcome.HOLD, 'already_handed'
        ctx.announce(f'{name}가 안 보여요.')
        return Outcome.HOLD, 'tool_not_found'

    ctx.announce(f'{name} 트레이에 놨어요.')
    return Outcome.PASS, 'handed'


def _from_board(ctx, tool, cfg):
    hooks = ctx.inspect_board()
    state = next((h for h in hooks if h.occupied and h.class_id == tool), None)
    if state is None:
        return False
    hook, point = state.hook_id, ctx.hook_point(state)
    if point is None:                                   # 걸려 있는 건 알지만 어디를 잡을지 모름
        ctx.announce(f'{ctx.tool_name(tool)}가 타공판에 있는데 위치를 못 쟀어요.')
        hold(f'no_board_point:{hook}')
    tray = ctx.drop_place()                             # 집기 전에 놓을 곳부터 정한다
    ctx.require_ready('hook_refine', f'손목 카메라 준비가 안 돼서 {ctx.tool_name(tool)}를 타공판에서 꺼낼 수 없어요.')
    near = ctx.locate('hook_refine', [tool], point=point)   # 공구 앞에서 손목 depth 로 잡을 점
    if not near:
        ctx.announce(f'{ctx.tool_name(tool)}를 가까이서 찾지 못했어요.')
        hold(f'not_found_near_board:{hook}')
    target = near[0]
    ctx.event(f'{tool} @ {hook} 꺼내기 {[round(v) for v in target.point_mm]}')
    ctx.pick_place(tool, 'HOOK', 'TRAY', tray, pick_hook_id=hook, target=target)
    ctx.world.set_tool(tool, ToolLocation.HANDED, tray)  # 동작 결과는 확인 단계와 따로 기록
    if cfg['verify_board_after']:
        hooks = ctx.inspect_board(after_motion=True)
        if not any(h.hook_id == hook and not h.occupied for h in hooks):
            ctx.world.set_tool(tool, ToolLocation.UNKNOWN)
            hold(f'hook_not_empty_after_fetch:{hook}', pause=True)
    return True


def _from_table(ctx, tool, cfg):
    found = ctx.locate('table_scan', [tool])
    if not found:
        return False
    if ctx.world.location(tool) == ToolLocation.HANDED and ctx.at_drop_place(found[0]):
        return 'already_at_drop'                        # 방금 건넨 공구: 다시 집지 않는다
    tray = ctx.drop_place()
    target = ctx.refine_on_table(tool, found[0])        # 공구 위에서 손목 depth 로 잡을 점
    ctx.event(f'{tool} 작업대에서 집기 (conf={target.confidence:.2f}) -> {tray}')
    ctx.pick_place(tool, 'TABLE', 'TRAY', tray, target=target)
    ctx.world.set_tool(tool, ToolLocation.HANDED, tray)
    return True
