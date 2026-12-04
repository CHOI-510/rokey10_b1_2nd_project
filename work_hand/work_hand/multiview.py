"""세 카메라의 자세를 통합하고, 탑뷰 좌표를 반환해도 되는지 판단한다."""
import math
from dataclasses import dataclass

from .palm import Palm

VIEWS = ('top_view', 'side_view', 'robot_view')


@dataclass(frozen=True)
class Observation:
    view: str
    captured_at: float
    palm: Palm | None = None
    status: str = 'ok'
    reason: str = ''


@dataclass(frozen=True)
class FusionResult:
    palm: Palm | None
    approved: bool
    reason: str
    supporting_views: tuple[str, ...] = ()


def fuse(observations, now, min_views=2, max_age_s=1.5, max_skew_s=.5):
    """한 작업자가 한 손을 내민 조건에서 판정을 합친다. 좌표는 탑뷰만 사용한다."""
    by_view = {o.view: o for o in observations}
    valid = {}
    notes = []
    for view in VIEWS:
        o = by_view.get(view)
        if o is None:
            notes.append(f'{view}=waiting')
        elif o.status != 'ok':
            notes.append(f'{view}={o.status}({o.reason})')
        elif not math.isfinite(o.captured_at) or not 0 <= now-o.captured_at <= max_age_s:
            notes.append(f'{view}=stale')
        else:
            valid[view] = o
            gesture = 'open' if o.palm and o.palm.is_open else o.palm.gesture if o.palm else 'not_found'
            side = o.palm.handedness if o.palm else '-'
            notes.append(f'{view}={side}/{gesture}')

    def result(palm, approved, reason, supporters=()):
        return FusionResult(palm, approved, f'{reason}; ' + ', '.join(notes), tuple(supporters))

    top = valid.get('top_view')
    if top is None or top.palm is None:
        return result(None, False, '유효한 탑뷰 손 좌표가 없습니다')
    palm = top.palm
    for o in by_view.values():
        # 복수 손은 좌표 대상의 모호성이므로 가림이나 미검출처럼 무시하지 않는다.
        if o.status == 'ambiguous' and math.isfinite(o.captured_at) and 0 <= now-o.captured_at <= max_age_s and abs(o.captured_at-top.captured_at) <= max_skew_s:
            return result(palm, False, '여러 손이 검출되어 대상을 선택할 수 없습니다')
    if palm.handedness not in ('Left', 'Right'):
        return result(palm, False, '탑뷰 손의 좌우를 판단할 수 없습니다')
    supporters = []
    for view, o in valid.items():
        if abs(o.captured_at-top.captured_at) > max_skew_s:
            notes.append(f'{view}=unsynced')
            continue
        if o.palm is None:
            continue
        if o.palm.handedness in ('Left', 'Right') and o.palm.handedness != palm.handedness:
            return result(palm, False, '카메라 간 좌우 손 판정이 다릅니다')
        if o.palm.handedness != palm.handedness:
            continue
        if o.palm.gesture == 'closed':
            return result(palm, False, '카메라에서 접힌 손이 검출되었습니다')
        if o.palm.is_open:
            supporters.append(view)
    if not palm.is_open:
        return result(palm, False, '탑뷰에서 손 펼침을 확인하지 못했습니다', supporters)
    if len(supporters) < min_views:
        return result(palm, False, f'같은 손 펼침 확인이 부족합니다 ({len(supporters)}/{min_views})', supporters)
    return result(palm, True, '여러 카메라에서 손 펼침을 확인했습니다', supporters)
