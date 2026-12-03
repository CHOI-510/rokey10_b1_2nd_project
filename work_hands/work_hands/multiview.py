"""카메라별 최신 결과 통합. 좌표를 섞거나 손을 사람 ID 로 추적하지 않는다."""
import math

import numpy as np


def classify_gesture(points):
    """투영된 네 손가락이 모두 펴짐/접힘일 때만 open/closed, 나머지는 unknown."""
    points = np.asarray(points, dtype=float)
    if points.shape != (21, 2) or not np.isfinite(points).all():
        return 'unknown'
    if np.linalg.norm(points[5] - points[17]) < 8:
        return 'unknown'
    states = []
    for mcp, pip, tip in ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20)):
        a, b = points[mcp] - points[pip], points[tip] - points[pip]
        norm = np.linalg.norm(a) * np.linalg.norm(b)
        wrist_root = np.linalg.norm(points[mcp] - points[0])
        if norm < 1e-6 or wrist_root < 1e-6:
            return 'unknown'
        angle = math.degrees(math.acos(float(np.clip(np.dot(a, b) / norm, -1, 1))))
        ratio = np.linalg.norm(points[tip] - points[0]) / wrist_root
        if angle >= 160 and ratio > 1.2:
            states.append('open')
        elif angle <= 100 and ratio <= 1.15:
            states.append('closed')
        else:
            states.append('unknown')
    return states[0] if len(set(states)) == 1 else 'unknown'


class MultiViewFusion:
    def __init__(self, views, max_skew_s=.5, target_hand='Any'):
        self.views = list(views)
        self.max_skew_s = max_skew_s
        self.target_hand = target_hand
        self.observations = {}

    def update(self, view, data, captured_at, valid_until):
        self.observations[view] = dict(data=data, captured_at=captured_at, valid_until=valid_until)

    def evaluate(self, now):
        cameras, usable = {}, {}
        for view in self.views:
            observation = self.observations.get(view)
            if observation is None:
                cameras[view] = dict(view_id=view, status='waiting', found=None, hands=None)
                continue
            data = dict(observation['data'])
            if data['status'] == 'ok' and now > observation['valid_until']:
                data.update(status='stale', reason='결과 유효 시간 초과', found=None, hands=None, hand_count=None)
            cameras[view] = data
            if data['status'] == 'ok':
                usable[view] = observation
        newest = max((o['captured_at'] for o in usable.values()), default=now)
        for view in list(usable):
            if newest - usable[view]['captured_at'] > self.max_skew_s:
                cameras[view] = dict(cameras[view], status='unsynced', reason='다른 카메라와 프레임 시각 차이',
                                     found=None, hands=None, hand_count=None)
                del usable[view]
        summaries = []
        for side in ('Left', 'Right'):
            if self.target_hand not in ('Any', side):
                continue
            samples = [(view, h) for view in usable for h in cameras[view]['hands']
                       if h['handedness'] == side]
            if not samples:
                continue
            known = {h['gesture'] for _, h in samples if h['gesture'] != 'unknown'}
            # 다른 카메라의 unknown 은 유효 판정을 취소하지 않지만 open/closed 충돌은 unknown.
            gesture = next(iter(known)) if len(known) == 1 else 'unknown'
            summaries.append(dict(handedness=side, gesture=gesture,
                                  reason='카메라 간 판정 충돌' if len(known) > 1 else '',
                                  views=[view for view, _ in samples]))
        recognized = any(h['gesture'] != 'unknown' for h in summaries)
        return dict(status='ok' if recognized else 'unknown', decision='recognized' if recognized else 'unknown',
                    reason='' if recognized else '모든 카메라에서 대상 손 자세를 판단할 수 없음',
                    hands=summaries, hand_count=len(summaries), cameras=cameras)


class UnknownAlert:
    def __init__(self, started_at, delay_s=2., cooldown_s=10., startup_grace_s=5.):
        self.started_at = started_at
        self.delay_s, self.cooldown_s, self.startup_grace_s = delay_s, cooldown_s, startup_grace_s
        self.unknown_since = None
        self.last_alert = None

    def due(self, recognized, now):
        if recognized:
            self.unknown_since = None
            return False
        if self.unknown_since is None:
            self.unknown_since = now
        if now - self.started_at < self.startup_grace_s or now - self.unknown_since < self.delay_s:
            return False
        if self.last_alert is not None and now - self.last_alert < self.cooldown_s:
            return False
        self.last_alert = now
        return True
