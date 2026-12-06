"""Run the hand delivery sequence inside the current FETCH job."""
import math
import os

from work_common.errors import ErrorCode
from work_common.types import ToolLocation
from work_interfaces.action import HandOff

from ..clients import CallError
from .base import TaskEnd, hold


MAX_TRANSFER_ATTEMPTS = 3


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
        for attempt in range(1, MAX_TRANSFER_ATTEMPTS + 1):
            ctx.check_stop()
            xy = ctx.locate_hand_xy()
            approach = ctx.handoff_action(goal(phase=goal.APPROACH, job_id=ctx.job.job_id,
                                               tool_id=tool, xy_mm=xy), holding=True)
            if not all(math.isfinite(value) for value in approach.reached_posx):
                hold('handoff: 도착 자세가 유효하지 않습니다')
            hand = ctx.locate_hand_depth(xy, list(approach.reached_posx))
            plan = []
            if _hand_depth_samples(ctx) >= 2:      # 시험용: 처음 잰 손 좌표를 plan 으로, 한 번 더 잰 값을 최근 값으로 (로봇이 z 변화를 제한)
                plan = list(hand.point_mm)
                hand = ctx.locate_hand_depth(xy, list(approach.reached_posx))
                ctx.event(f'리인포스 2차 측정: 손 {[round(v, 1) for v in hand.point_mm]} (처음 z {plan[2]:.1f})', stage='REINFORCE')
            ctx.announce('공구를 내밀게요. 손잡이를 잡아 주세요.')
            result = ctx.handoff_action(goal(phase=goal.TRANSFER, job_id=ctx.job.job_id, tool_id=tool,
                                             point_mm=list(hand.point_mm), plan_point_mm=plan, stamp=hand.stamp), holding=True)
            ctx.check_stop()
            if result.success and result.received:
                ctx.world.set_tool(tool, ToolLocation.HANDED)
                return
            if (result.success or result.received or result.error_code != ErrorCode.HANDOFF_RETRY_READY
                    or not result.motion_started or not all(math.isfinite(v) for v in result.reached_posx)):
                hold('handoff: 공구 인수 또는 HOME 복귀가 확인되지 않았습니다')
            ctx.event(f'{tool}: 손 전달 {attempt}/{MAX_TRANSFER_ATTEMPTS}회 실패, 공구를 쥔 채 HOME 복귀'
                      f' ({result.message})', level='WARN', stage='HANDOFF_RETRY')
            if attempt == MAX_TRANSFER_ATTEMPTS:
                hold(f'handoff: 손 전달 {attempt}회 실패, 공구를 쥔 채 HOME에서 중지 ({result.message})', pause=True)
            ctx.announce('공구를 든 채 돌아왔어요. 손을 다시 펴 주세요.')
    except TaskEnd as error:
        _left_holding(ctx, tool)
        raise TaskEnd(error.outcome, error.reason, pause=True) from error
    except CallError as error:
        _left_holding(ctx, tool)
        hold(str(error), pause=True)


def _hand_depth_samples(ctx):
    """control.yaml handoff.hand_depth_samples (기본 1 = 한 번만 잼). 2 면 전달 직전에 한 번 더 잰다."""
    try:
        return int(os.environ.get('WORK_RL_SAMPLES') or ((ctx.cfg.control.get('handoff') or {}).get('hand_depth_samples')) or 1)
    except (TypeError, ValueError):
        return 1


def _left_holding(ctx, tool):
    """HOME 이후에 멈추면 로봇이 공구를 든 채 남을 수 있다. 공구를 빼기 전에는 다음 손 전달이 거절된다."""
    ctx.event(f'{tool}: 손 전달 중단. 로봇에 공구가 남아 있으면 빼거나 정리한 뒤 다시 요청하세요',
              level='WARN', stage='HANDOFF')
