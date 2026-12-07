"""Controller-orchestrated wrist RGB -> work_hand masks -> cached RGB-D XYZ."""
import math
import time

from work_common import names
from work_common.errors import ErrorCode
from work_common.stamps import to_ns
from work_interfaces.srv import CaptureHandFrame, LocatePalmMask, MeasureHandFrame, LocateHandDepth

from ..clients import CallError

MAX_CONSECUTIVE_FRAME_ERRORS = 3
RECOVERABLE_FRAME_ERRORS = (ErrorCode.NO_FRAME, ErrorCode.NO_DEPTH, ErrorCode.STALE_FRAME)


class SamplingDone(Exception):
    """Sampling budget spent; finalize or reject, never start another frame."""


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
    budget = min(float(ctx.t['service']), float(ctx.t.get('handoff_depth', 8.0)))
    if not math.isfinite(budget) or budget <= 0:
        hold('handoff: invalid wrist depth time budget', pause=True)
    deadline = time.monotonic() + budget
    sampling_deadline = deadline - min(1., budget/4)
    samples = []
    settled_at = max(0, ctx.io.settled_at)
    last_stamp = settled_at
    last_reason = 'INSUFFICIENT_DEPTH: no samples'
    frame_errors = 0
    completed = False

    def check_stamp(stamp):
        age = ctx.io.clock() - stamp
        return ctx.io.settled_at == settled_at and stamp > settled_at and 0 <= age <= MAX_AGE_NS

    def call(name, request, until, *, sampling=True):
        # Use the existing logged client, but keep typed acquisition failures
        # distinguishable from transport errors. No new calls after the deadline.
        ctx.check_stop()
        if ctx.io.settled_at != settled_at:
            hold('handoff: robot pose changed during wrist measurement', pause=True)
        left = until - time.monotonic()
        if left <= 0:
            if sampling:
                raise SamplingDone()
            hold('handoff: TIMEOUT before LocateHandDepth', pause=True)
        if not ctx.io.ready(name):
            hold(f'handoff: NO_SERVER {name}', pause=True)
        try:
            reply = ctx.io.call(name, request, left, ctx.aborted)
        except CallError as error:
            # A timeout does not prove that the remote callback has finished.
            # Never finalize cached success after a transport failure.
            hold(f'handoff: {name}: {error}', pause=True)
        except Exception as error:
            hold(f'handoff: {name}: service response error: {error}', pause=True)
        ctx.check_stop()
        if time.monotonic() > until:
            if sampling:
                raise SamplingDone()
            hold('handoff: TIMEOUT during LocateHandDepth', pause=True)
        ctx._need_real(reply.origin, name)
        if not reply.success and (not sampling or reply.error_code not in RECOVERABLE_FRAME_ERRORS):
            try:
                code = ErrorCode(reply.error_code).name
            except (ValueError, TypeError):
                code = str(reply.error_code)
            hold(f'{name}: {code} {reply.reason}', pause=True)
        return reply

    def reject_frame(reply, stage):
        nonlocal frame_errors, last_reason
        samples.clear()
        frame_errors += 1
        last_reason = f'{ErrorCode(reply.error_code).name}: {reply.reason}'
        ctx.event(f'손목 {stage} 표본 거부: {last_reason}', level='WARN', stage='HANDOFF')
        return frame_errors >= MAX_CONSECUTIVE_FRAME_ERRORS

    common = dict(job_id=ctx.job.job_id, view_id='robot_view')
    try:
        while time.monotonic() < sampling_deadline:
            tick = time.monotonic()
            picture = call(names.CAPTURE_HAND_FRAME, CaptureHandFrame.Request(
                **common, after_ns=last_stamp, settled_at_ns=settled_at), sampling_deadline)
            if not picture.success:
                if reject_frame(picture, '촬영'):
                    break
                continue
            stamp = to_ns(picture.image.header.stamp)
            if not picture.frame_token or not picture.image.data or stamp <= last_stamp:
                hold('handoff: invalid wrist RGB-D capture', pause=True)
            last_stamp = stamp
            if not check_stamp(stamp):
                hold('handoff: stale wrist RGB-D capture or changed robot pose', pause=True)
            masks = call(names.LOCATE_PALM_MASK, LocatePalmMask.Request(
                **common, frame_token=picture.frame_token, image=picture.image), sampling_deadline)
            if not masks.success:
                if reject_frame(masks, '손 검출'):
                    break
                continue
            if masks.frame_token != picture.frame_token or to_ns(masks.stamp) != stamp:
                hold('handoff: wrist palm mask does not match capture', pause=True)
            if not check_stamp(stamp):
                hold('handoff: stale wrist palm mask or changed robot pose', pause=True)
            result = call(names.MEASURE_HAND_FRAME, MeasureHandFrame.Request(
                **common, frame_token=picture.frame_token, stamp=masks.stamp,
                xy_mm=xy, capture_posx=pose, palm_status=masks.palm_status,
                center_uv=masks.center_uv, palm_landmarks_uv=masks.palm_landmarks_uv,
                palm_masks=masks.palm_masks), sampling_deadline)
            if not result.success:
                if reject_frame(result, 'Depth'):
                    break
                continue
            if to_ns(result.stamp) != stamp or not check_stamp(stamp):
                hold('handoff: wrist XYZ does not match capture or is stale', pause=True)
            frame_errors = 0
            ctx.origins.update((picture.origin, masks.origin, result.origin))
            if not result.valid:
                samples.clear()
                last_reason = result.reason or masks.reason or 'INSUFFICIENT_DEPTH: no valid palm XYZ'
                ctx.event('손목 XYZ 표본 거부: ' + last_reason, level='WARN', stage='HANDOFF')
                continue
            point = list(result.point_mm)
            if len(point) != 3 or not all(math.isfinite(v) for v in point):
                hold('handoff: invalid wrist XYZ', pause=True)
            last_reason = 'UNSTABLE_PALM: insufficient stable samples'
            stable = append_sample(samples, stamp, point)
            ctx.event(f'손목 XYZ 표본 {len(samples)}/{MIN_SAMPLES}, cycle={time.monotonic()-tick:.3f}s, '
                      f'age={(ctx.io.clock()-stamp)/1e9:.3f}s', stage='HANDOFF')
            if result.stable and stable:
                completed = True
                break
    except SamplingDone:
        # An unfinished frame cannot be used; finalization must reject it.
        completed = False
    if not completed:
        ctx.event('손목 측정 종료: ' + last_reason, level='WARN', stage='HANDOFF')
    # Finalize through the unchanged public service. A failure is a HOLD.
    reply = call(names.LOCATE_HAND_DEPTH, LocateHandDepth.Request(
        **common, xy_mm=xy, capture_posx=pose), deadline, sampling=False)
    final_stamp = to_ns(reply.stamp)
    if (not completed or final_stamp != last_stamp or not check_stamp(final_stamp)
            or len(reply.point_mm) != 3 or not all(math.isfinite(v) for v in reply.point_mm)
            or not samples or not append_sample_final(samples, final_stamp, reply.point_mm)):
        hold('handoff: invalid final wrist XYZ', pause=True)
    ctx.origins.add(reply.origin)
    return reply


def append_sample_final(samples, stamp, point):
    return (len(samples) >= MIN_SAMPLES and samples[-1][0] == stamp
            and stamp-samples[0][0] >= MIN_DURATION_NS
            and math.dist(samples[-1][1], point) <= 1e-6)
