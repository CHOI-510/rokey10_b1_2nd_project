"""Run the hand delivery sequence inside the current FETCH job."""
import math

from work_common.types import ToolLocation
from work_interfaces.action import HandOff

from ..clients import CallError
from .base import TaskEnd, hold


def deliver(ctx, tool, source, target, hook):
    goal = HandOff.Goal
    try:
        ctx.handoff_action(goal(phase=goal.PICK_HOME, job_id=ctx.job.job_id, tool_id=tool,
                                pick_from=source, pick_hook_id=hook, target=target))
    except TaskEnd as error:
        if error.pause:
            ctx.world.set_tool(tool, ToolLocation.UNKNOWN)
        raise

    ctx.world.set_tool(tool, ToolLocation.UNKNOWN)
    try:
        ctx.check_stop()
        ctx.event(f'{tool}: HOME 도착, 공구 준비 완료', stage='HANDOFF_READY')
        ctx.announce('공구 준비됐어요. 손을 펴 주세요.')
        xy = ctx.locate_hand_xy()
        approach = ctx.handoff_action(goal(phase=goal.APPROACH, job_id=ctx.job.job_id,
                                           tool_id=tool, xy_mm=xy), holding=True)
        if not all(math.isfinite(value) for value in approach.reached_posx):
            hold('handoff: 도착 자세가 유효하지 않습니다')
        hand = ctx.locate_hand_depth(xy, list(approach.reached_posx))
        ctx.announce('공구를 내밀게요. 손잡이를 잡아 주세요.')
        result = ctx.handoff_action(goal(phase=goal.TRANSFER, job_id=ctx.job.job_id, tool_id=tool,
                                         point_mm=list(hand.point_mm), stamp=hand.stamp), holding=True)
        if not result.received:
            hold('handoff: 공구 인수가 확인되지 않았습니다')
        ctx.world.set_tool(tool, ToolLocation.HANDED)
    except TaskEnd as error:
        _left_holding(ctx, tool)
        raise TaskEnd(error.outcome, error.reason, pause=True) from error
    except CallError as error:
        _left_holding(ctx, tool)
        hold(str(error), pause=True)


def _left_holding(ctx, tool):
    """HOME 이후에 멈추면 로봇이 공구를 든 채 남을 수 있다. 공구를 빼기 전에는 다음 손 전달이 거절된다."""
    ctx.event(f'{tool}: 손 전달 중단. 로봇에 공구가 남아 있으면 빼거나 정리한 뒤 다시 요청하세요',
              level='WARN', stage='HANDOFF')
