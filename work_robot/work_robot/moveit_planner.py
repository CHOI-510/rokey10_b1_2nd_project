# STATUS: DONE (실물 시험 전) | 로봇 | MoveIt 계획 (실행은 DSR movesj)
"""MoveIt(move_group)으로 큰 이동의 경로를 **계획만** 하고, 경유 관절값은 DsrMotion 이 DSR movesj 로 실행한다.

출처: core_project pegboard/moveit_motion.py (2026-12-01 실물 검증: 드라이버 · 해머 꺼내 놓기).
  - ros2_control 궤적 컨트롤러로 실행하면 실물에서 끊기며 격하게 움직여 외력 감지 → 안전 모드였다(2026-11-30).
  - 계획 순서: Pilz PTP(관절 공간 직선, 가장 적게 도는 경로)를 충돌 검사와 함께 → 막히면 OMPL 우회 경로.
  - 책상 · 타공판 · 매트 · 작업자 구역을 planning scene 상자로, 쥔 공구는 tool0 에 붙인 상자로 둔다.
    로봇 모델(m0609_with_rg2_camera)에 손목 카메라가 들어 있어 카메라와 팔의 충돌도 계획 단계에서 걸러진다.
필요: move_group 이 /<namespace>/move_action, /<namespace>/apply_planning_scene 으로 떠 있어야 한다
  (work_bringup moveit.launch.py: system.launch.py robot:=true 면 같이 뜬다. 모델은 m0609_gz rg2·camera).
쥔 공구 상자는 tool0 기준: +x = 플랜지 정면(TCP 쪽). DsrMotion._attach_held 가 중심을 (tcp_z, 0, 0) 에 둔다.
이 노드는 어떤 실행기에도 넣지 않고, 부르는 스레드가 응답을 기다리는 동안만 직접 돌린다 (DsrMotion 의 상태 · 정지 노드와 같은 방식).
동시에 두 스레드가 부르지 않게 잠근다."""
import math
import threading
import time

from work_common.errors import ErrorCode

from .motion import MotionError

JOINTS = [f'joint_{i}' for i in range(1, 7)]
START_CHECK_DEG = 0.5   # 계획 경로 첫 점이 요청한 출발 관절값과 이 안이어야 함
TOUCH_LINKS = ['tool0', 'link_6', 'bracket_link', 'camera_link', 'rg2_base_link',
               'rg2_left_outer_knuckle', 'rg2_left_inner_knuckle', 'rg2_left_inner_finger',
               'rg2_right_outer_knuckle', 'rg2_right_inner_knuckle', 'rg2_right_inner_finger']
HELD_ID = 'held_tool'
SUCCESS = 1          # moveit_msgs/MoveItErrorCodes.SUCCESS


def _box(oid, frame, size_mm, center_mm, operation):
    from geometry_msgs.msg import Pose
    from moveit_msgs.msg import CollisionObject
    from shape_msgs.msg import SolidPrimitive
    o = CollisionObject()
    o.header.frame_id = frame
    o.id = oid
    o.operation = operation
    if operation == CollisionObject.ADD:
        p = SolidPrimitive()
        p.type = SolidPrimitive.BOX
        p.dimensions = [float(v) / 1000.0 for v in size_mm]
        pose = Pose()
        pose.position.x, pose.position.y, pose.position.z = (float(v) / 1000.0 for v in center_mm)
        pose.orientation.w = 1.0
        o.primitives = [p]
        o.primitive_poses = [pose]
    return o


def scene_boxes(scene, front_x_mm, tray_posx=None):
    """robot.yaml moveit.scene -> [(id, (sx, sy, sz) mm, (cx, cy, cz) mm)] base 기준 상자."""
    desk = float(scene['desk_z_mm'])
    front = float(front_x_mm)
    thick, half = float(scene['board_thick_mm']), float(scene['board_half_width_mm'])
    top = desk + float(scene['board_height_mm'])
    x0, x1 = float(scene['desk_x_mm'][0]), max(float(scene['desk_x_mm'][1]), front + thick)
    dh = float(scene['desk_half_width_mm'])
    boxes = [('desk', (x1 - x0, 2 * dh, 50.0), ((x0 + x1) / 2, 0.0, desk - 25.0)),
             ('pegboard', (thick, 2 * half, top - desk),
              (front + thick / 2, float(scene['board_center_y_mm']), (top + desk) / 2))]
    if scene.get('operator_zone_y_mm') is not None:
        edge, depth, hgt = (float(scene[k]) for k in ('operator_zone_y_mm', 'operator_zone_depth_mm', 'operator_zone_height_mm'))
        boxes.append(('operator_zone', (x1 - x0 + 400.0, depth, hgt), ((x0 + x1) / 2, edge - depth / 2, desk - 50.0 + hgt / 2)))
    mat_center = scene.get('mat_center_xy_mm', tray_posx)
    if mat_center is not None and scene.get('mat_size_mm'):
        sx, sy = (float(v) for v in scene['mat_size_mm'])
        mt = float(scene['mat_thick_mm'])
        boxes.append(('mat', (sx, sy, mt), (float(mat_center[0]), float(mat_center[1]), desk + mt / 2)))
    return boxes


class MoveItPlanner:
    def __init__(self, ns, log, group='manipulator', vel_scale=0.2, acc_scale=0.2, planning_time=5.0, attempts=3):
        import rclpy
        from moveit_msgs.action import MoveGroup
        from moveit_msgs.srv import ApplyPlanningScene
        from rclpy.action import ActionClient
        self.log, self.group = log, group
        self.vel_scale, self.acc_scale = vel_scale, acc_scale
        self.planning_time, self.attempts = planning_time, attempts
        ns = '/' + ns.strip('/')
        self.node = rclpy.create_node('work_robot_moveit')
        self.action = ActionClient(self.node, MoveGroup, f'{ns}/move_action')
        self.scene = self.node.create_client(ApplyPlanningScene, f'{ns}/apply_planning_scene')
        self.ns, self.planning_frame = ns, 'world'
        self.lock = threading.RLock()
        from rclpy.executors import SingleThreadedExecutor
        self._exec = SingleThreadedExecutor()
        self._exec.add_node(self.node)

    def _wait(self, future, timeout):
        """이 노드 전용 실행기로 기다린다 (전역 실행기는 DSR_ROBOT2 가 동작 중에 쓴다)."""
        self._exec.spin_until_future_complete(future, timeout_sec=timeout)
        return future.result() if future.done() else None

    def ready(self, timeout=0.0):
        return self.action.wait_for_server(timeout_sec=timeout) and self.scene.wait_for_service(timeout_sec=timeout)

    # ------------------------------------------------------------ 계획
    def plan_joints(self, q_deg, label='move', max_points=12, kinds=('ptp', 'ompl'), start_deg=None):
        """관절 목표(deg)까지 충돌 없는 경로 -> (경유 관절값 목록, 'ptp' | 'ompl'). kinds 순서로 시도, 다 안 되면 MotionError.
        ptp = Pilz PTP (관절 공간 직선 = DSR movej 와 같은 경로), ompl = 우회 경로 (경유점을 솎아 movesj 로 보냄).
        start_deg: 계획 출발 관절값 (DSR 에서 읽은 값). 주면 /joint_states 대신 이 값에서 계획한다 -> 실행 직전에 같은지 비교."""
        last = None
        for kind in kinds:
            try:
                if kind == 'ptp':
                    return self._plan(q_deg, label, max_points, 'pilz_industrial_motion_planner', 'PTP', start_deg), 'ptp'
                return self._plan(q_deg, label, max_points, start_deg=start_deg), 'ompl'
            except MotionError as e:
                last = e
                if self.log and kind == 'ptp' and 'ompl' in kinds:
                    self.log.warn(f'{label}: 직선(PTP) 경로 불가 -> OMPL 로 우회 경로 계획 ({e.message})')
        raise last or MotionError('', f'MoveIt {label}: 계획 방식이 지정되지 않음')

    def _plan(self, q_deg, label, max_points, pipeline='', planner='', start_deg=None):
        from moveit_msgs.action import MoveGroup
        from moveit_msgs.msg import Constraints, JointConstraint
        goal = MoveGroup.Goal()
        r = goal.request
        r.group_name, r.pipeline_id, r.planner_id = self.group, pipeline, planner
        r.num_planning_attempts = int(self.attempts)
        r.allowed_planning_time = float(self.planning_time)
        r.max_velocity_scaling_factor = float(self.vel_scale)
        r.max_acceleration_scaling_factor = float(self.acc_scale)
        r.start_state.is_diff = True
        if start_deg is not None:                      # 늦게 오는 /joint_states 대신 DSR 에서 방금 읽은 관절값에서 계획
            r.start_state.joint_state.name = list(JOINTS)
            r.start_state.joint_state.position = [math.radians(float(v)) for v in start_deg]
        c = Constraints()
        for name, v in zip(JOINTS, q_deg):
            jc = JointConstraint()
            jc.joint_name, jc.position = name, math.radians(float(v))
            jc.tolerance_above = jc.tolerance_below = math.radians(0.1)
            jc.weight = 1.0
            c.joint_constraints.append(jc)
        r.goal_constraints = [c]
        goal.planning_options.plan_only = True
        goal.planning_options.look_around = False
        goal.planning_options.replan = False
        t0 = time.monotonic()
        with self.lock:
            handle = self._wait(self.action.send_goal_async(goal), 5.0)
            if handle is None or not handle.accepted:
                raise MotionError('', f'MoveIt {label}: 목표가 거절됨')
            res = self._wait(handle.get_result_async(), self.planning_time * self.attempts + 10.0)
            if res is None:
                handle.cancel_goal_async()
                raise MotionError('', f'MoveIt {label}: 계획 시간 초과', ErrorCode.TIMEOUT)
        code = res.result.error_code.val
        if code != SUCCESS:
            raise MotionError('', f'MoveIt {label}: 계획 실패 (MoveItErrorCodes {code}) - 충돌 · 관절 한계 · 도달 불가 중 하나',
                              ErrorCode.MOTION_FAILED)
        traj = res.result.planned_trajectory.joint_trajectory
        idx = [traj.joint_names.index(j) for j in JOINTS]
        pts = [[math.degrees(p.positions[i]) for i in idx] for p in traj.points]
        if len(pts) == 1 and max(abs(a - float(b)) for a, b in zip(pts[0], q_deg)) <= START_CHECK_DEG:
            return [list(pts[0])]                      # 이미 목표 (MoveIt 'Goal already reached') -> 실행할 게 없음
        if len(pts) < 2:
            raise MotionError('', f'MoveIt {label}: 계획 경로가 비어 있음')
        if start_deg is not None and max(abs(a - float(b)) for a, b in zip(pts[0], start_deg)) > START_CHECK_DEG:
            raise MotionError('', f'MoveIt {label}: 계획 출발점이 요청한 출발 관절값과 다름 '
                              f'({[round(v, 1) for v in pts[0]]} != {[round(float(v), 1) for v in start_deg]})')
        pts = pts[1:]                                  # 시작점(현재 자세) 제외
        if len(pts) > max_points:                      # 고르게 솎되 마지막(목표)은 남긴다
            step = (len(pts) - 1) / (max_points - 1)
            pts = [pts[round(i * step)] for i in range(max_points)]
        if self.log:
            self.log.info(f'MoveIt {label}: 계획 {pipeline or "ompl"} {time.monotonic() - t0:.1f} s, 경유점 {len(pts)} 개')
        return pts

    # ------------------------------------------------------------ planning scene
    def _apply(self, scene, what, quiet=False):
        from moveit_msgs.srv import ApplyPlanningScene
        req = ApplyPlanningScene.Request()
        req.scene = scene
        with self.lock:
            res = self._wait(self.scene.call_async(req), 5.0)
        if res is None or not res.success:
            if quiet:
                return False
            raise MotionError('', f'MoveIt scene: {what} 실패')
        return True

    def set_world(self, boxes):
        from moveit_msgs.msg import CollisionObject, PlanningScene
        s = PlanningScene()
        s.is_diff = True
        s.world.collision_objects = [_box(i, self.planning_frame, size, center, CollisionObject.ADD) for i, size, center in boxes]
        self._apply(s, '책상 · 판 · 매트 등록')
        if self.log:
            parts = [f'{i} {tuple(round(v) for v in size)} @ {tuple(round(v) for v in c)}' for i, size, c in boxes]
            self.log.info('MoveIt scene: ' + ', '.join(parts))

    def attach_tool(self, size_mm, center_tool0_mm):
        from moveit_msgs.msg import AttachedCollisionObject, CollisionObject, PlanningScene
        a = AttachedCollisionObject()
        a.link_name = 'tool0'
        a.object = _box(HELD_ID, 'tool0', size_mm, center_tool0_mm, CollisionObject.ADD)
        a.touch_links = list(TOUCH_LINKS)
        s = PlanningScene()
        s.is_diff = True
        s.robot_state.is_diff = True
        s.robot_state.attached_collision_objects = [a]
        self._apply(s, '공구 붙이기')

    def detach_tool(self, quiet=False):
        from moveit_msgs.msg import AttachedCollisionObject, CollisionObject, PlanningScene
        a = AttachedCollisionObject()
        a.link_name = 'tool0'
        a.object.id = HELD_ID
        a.object.operation = CollisionObject.REMOVE
        s = PlanningScene()
        s.is_diff = True
        s.robot_state.is_diff = True
        s.robot_state.attached_collision_objects = [a]
        rm = CollisionObject()
        rm.id = HELD_ID
        rm.header.frame_id = self.planning_frame
        rm.operation = CollisionObject.REMOVE
        s.world.collision_objects = [rm]
        return self._apply(s, '공구 떼기', quiet)
