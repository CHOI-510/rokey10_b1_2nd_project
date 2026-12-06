"""Controller-orchestrated wrist RGB -> work_hand masks -> cached RGB-D XYZ."""
import math
import time

from work_common import names
from work_common.stamps import to_ns
from work_interfaces.srv import CaptureHandFrame, LocatePalmMask, MeasureHandFrame, LocateHandDepth

MAX_AGE_NS = 1_500_000_000
MAX_SAMPLE_GAP_NS = 1_000_000_000
WINDOW_NS = 2_000_000_000
MIN_DURATION_NS = 500_000_000
TOLERANCE_MM = 10.0
MIN_SAMPLES = 3


def append_sample(samples, stamp, point):
    """Keep the prior 3-frame/0.5s/10mm stability contract, without NumPy."""
    if samples and (stamp <= samples[-1][0] or stamp - samples[-1][0] > MAX_SAMPLE_GAP_NS
                    or any(math.dist(point, p) > TOLERANCE_MM for _, p in samples)):
        samples.clear()
    samples.append((stamp, tuple(point)))
    samples[:] = [s for s in samples if stamp - s[0] <= WINDOW_NS]
    return (len(samples) >= MIN_SAMPLES and stamp - samples[0][0] >= MIN_DURATION_NS)


def locate_hand_depth_real(ctx, xy, pose, hold):
    budget = min(float(ctx.t['service']), float(ctx.t.get('handoff_depth', 5.0)))
    if not math.isfinite(budget) or budget <= 0:
        hold('handoff: invalid wrist depth time budget', pause=True)
    deadline = time.monotonic() + budget
    sampling_deadline = deadline - min(.5, budget/4)
    samples = []
    settled_at = max(0, ctx.io.settled_at)
    last_stamp = settled_at
    last_reason = 'insufficient stable frames'

    def remaining():
        ctx.check_stop()
        seconds = sampling_deadline - time.monotonic()
        return max(.01, seconds)

    def check_stamp(stamp):
        age = ctx.io.clock() - stamp
        return ctx.io.settled_at == settled_at and stamp > settled_at and 0 <= age <= MAX_AGE_NS

    common = dict(job_id=ctx.job.job_id, view_id='robot_view')
    while time.monotonic() < sampling_deadline:
        picture = ctx._call(names.CAPTURE_HAND_FRAME,
                            CaptureHandFrame.Request(**common, after_ns=last_stamp, settled_at_ns=settled_at),
                            pause=True, timeout=remaining())
        ctx._need_real(picture.origin, '손목 RGB-D')
        stamp = to_ns(picture.image.header.stamp)
        if (not picture.frame_token or not picture.image.data or stamp <= last_stamp
                or not check_stamp(stamp)):
            hold('handoff: invalid or stale wrist RGB-D capture', pause=True)
        last_stamp = stamp
        masks = ctx._call(names.LOCATE_PALM_MASK, LocatePalmMask.Request(
            **common, frame_token=picture.frame_token, image=picture.image),
            pause=True, timeout=remaining())
        ctx._need_real(masks.origin, '손바닥 마스크')
        if masks.frame_token != picture.frame_token or to_ns(masks.stamp) != stamp or not check_stamp(stamp):
            hold('handoff: wrist palm mask does not match capture', pause=True)
        result = ctx._call(names.MEASURE_HAND_FRAME, MeasureHandFrame.Request(
            **common, frame_token=picture.frame_token, stamp=masks.stamp,
            xy_mm=xy, capture_posx=pose, palm_status=masks.palm_status,
            center_uv=masks.center_uv, palm_masks=masks.palm_masks),
            pause=True, timeout=remaining())
        ctx._need_real(result.origin, '손 XYZ')
        if to_ns(result.stamp) != stamp or not check_stamp(stamp):
            hold('handoff: wrist XYZ does not match capture or is stale', pause=True)
        ctx.origins.update((picture.origin, masks.origin, result.origin))
        if not result.valid:
            samples.clear()
            last_reason = result.reason or masks.reason or 'no valid palm XYZ'
            ctx.event('손목 XYZ 표본 거부: ' + last_reason, level='WARN', stage='HANDOFF')
            continue
        point = list(result.point_mm)
        if len(point) != 3 or not all(math.isfinite(v) for v in point):
            hold('handoff: invalid wrist XYZ', pause=True)
        last_reason = 'UNSTABLE_PALM: insufficient stable samples'
        stable = append_sample(samples, stamp, point)
        if result.stable and stable:
            break
    ctx.check_stop()
    if ctx.io.settled_at != settled_at:
        hold('handoff: robot pose changed during wrist measurement', pause=True)
    # Finalize through the unchanged public service; NO_DEPTH reason comes from vision.
    reply = ctx._call(names.LOCATE_HAND_DEPTH, LocateHandDepth.Request(
        **common, xy_mm=xy, capture_posx=pose), pause=True, timeout=max(.01, deadline-time.monotonic()))
    ctx._need_real(reply.origin, '최종 손 XYZ')
    final_stamp = to_ns(reply.stamp)
    if (time.monotonic() > deadline or final_stamp != last_stamp or not check_stamp(final_stamp)
            or not all(math.isfinite(v) for v in reply.point_mm)
            or not samples or not append_sample_final(samples, final_stamp, reply.point_mm)):
        hold('handoff: invalid final wrist XYZ', pause=True)
    ctx.origins.add(reply.origin)
    return reply


def append_sample_final(samples, stamp, point):
    return (len(samples) >= MIN_SAMPLES and samples[-1][0] == stamp
            and stamp-samples[0][0] >= MIN_DURATION_NS
            and math.dist(samples[-1][1], point) <= 1e-6)
