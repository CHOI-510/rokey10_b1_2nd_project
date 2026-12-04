# STATUS: DONE | 관제 | 관제 모니터 (관리자·디버그용, 작업자 화면은 work_ui 웹)
"""관리자·디버그용 GUI. 카메라 3개(top/robot/side) 미리보기 + 상태/큐/공구 위치/로그 + 명령 버튼.
규칙: 카메라·/work/control_status·/work/event_log 구독 + JobCommand · EmergencyStop 호출만 (문장도 JobCommand TEXT 로).
실행: ros2 run work_control admin_gui   (launch 에서 gui:=true, 카메라 끄기: -p preview:=false)"""
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import numpy as np
import rclpy
from work_common import names
from work_common.camera_topics import camera_topics
from work_common.node_base import WorkNode, spin_in_thread
from sensor_msgs.msg import CompressedImage, Image
from work_common.qos import CAMERA_QOS, EVENT_QOS, STATUS_QOS
from work_common.ui_contract import DISCONNECTED, STALE_S, STOP_FAILED, STOP_REPLY_S
from work_interfaces.msg import ControlStatus, LogEvent
from work_interfaces.srv import EmergencyStop, JobCommand

STATE_COLOR = {'CHECKING': '#7F77DD', 'READY': '#1D9E75', 'BUSY': '#378ADD', 'WAIT_WORKER': '#BA7517',
               'STOPPED': '#E24B4A'}
CHECK_MARK = {'OK': '✓', 'WARN': '!', 'FAIL': '✗'}
LEVEL_COLOR = {'INFO': '#444441', 'WARN': '#BA7517', 'ERROR': '#E24B4A'}
VIEWS = [('top_view', '작업대 (top)'), ('robot_view', '손목 (robot)'), ('side_view', '타공판 (side)')]
PREVIEW_W = 320                 # 미리보기 폭 (640 -> 320, 2배 축소)
BUTTONS = [('조립 시작', 'START_ASSEMBLY'), ('조립 그만', 'END_ASSEMBLY'), ('다 했어', 'DONE'), ('다음 안내', 'NEXT_GUIDE'),
           ('정리', 'TIDY'), ('대기 취소', 'CANCEL'), ('재개', 'RESUME'), ('홈 이동', 'HOME'), ('그리퍼 열기', 'RELEASE_GRIPPER'),
           ('네', 'YES'), ('아니요', 'NO'), ('점검', 'PREFLIGHT'), ('직접 확인 후 통과', 'CONFIRM_STEP')]


class AdminNode(WorkNode):
    def __init__(self, inbox):
        super().__init__('work_admin_gui')
        self.inbox = inbox
        self.create_subscription(ControlStatus, names.CONTROL_STATUS,
                                 lambda m: inbox.put(('status', m)), STATUS_QOS)
        self.create_subscription(LogEvent, names.EVENT_LOG, lambda m: inbox.put(('event', m)), EVENT_QOS)
        self.preview = self.declare_parameter('preview', True).value
        self.frames, self.frame_lock = {}, threading.Lock()
        self.got_first = set()
        if self.preview:
            # raw(약 0.9MB/장)는 DDS 에서 조각 손실로 통째로 버려지기 쉽다 -> topic_format:=raw 일 때만 raw 로 본다
            cams = camera_topics(self.cfg.cameras, self.declare_parameter('camera_mode', 'topic').value,
                                 self.declare_parameter('topic_format', 'raw').value)
            for view, _ in VIEWS:
                if view not in cams:
                    continue
                topic, kind = cams[view]['preview']
                typ = CompressedImage if kind == 'compressed' else Image
                self.create_subscription(typ, topic, lambda m, v=view: self._on_frame(v, m), CAMERA_QOS)
                self.get_logger().info(f'preview {view}: {topic} ({typ.__name__})')
        self.job_cli = self.create_client(JobCommand, names.JOB_COMMAND)
        self.stop_cli = self.create_client(EmergencyStop, names.EMERGENCY_STOP)

    def _on_frame(self, view, msg):
        if view not in self.got_first:
            self.got_first.add(view)
            self.get_logger().info(f'preview {view}: 첫 프레임 수신')
        with self.frame_lock:                     # 최신 프레임만 보관 (GUI 가 꺼내 감)
            self.frames[view] = msg

    def take_frame(self, view):
        with self.frame_lock:
            return self.frames.pop(view, None)

    def _async(self, cli, req, tag):
        if not cli.service_is_ready():
            self.inbox.put(('reply', f'{tag}: 서비스 없음 ({cli.srv_name})'))
            return None
        fut = cli.call_async(req)
        return fut

    def command(self, cmd, item='', text=''):
        fut = self._async(self.job_cli, JobCommand.Request(command=cmd, item_id=item, source='admin', text=text), cmd)
        if fut:
            fut.add_done_callback(lambda f: self._on_done(f, cmd, item))

    def _on_done(self, future, cmd, item):
        try:
            r = future.result()
            text = f'{cmd} {item}: {r.reply} {r.reason}'.strip()
        except Exception as e:
            text = f'{cmd} {item}: 응답 오류 {e!r}'
        self.inbox.put(('reply', text))

    def estop(self):
        fut = self._async(self.stop_cli, EmergencyStop.Request(source='admin', reason='admin button'), 'STOP')
        if fut is None:
            self.inbox.put(('stop', False))
        else:
            fut.add_done_callback(self._on_estop)

    def _on_estop(self, future):
        try:
            accepted = bool(future.result().accepted)
        except Exception:
            accepted = False
        self.inbox.put(('stop', accepted))


class AdminGui:
    def __init__(self, root, node, inbox):
        self.root, self.node, self.inbox = root, node, inbox
        root.title('work_project 관제 모니터')
        root.geometry('1040x980')
        self.buttons = {}
        self.photos, self.last_frame, self.step_id = {}, {}, ''
        self.last_status, self.connected, self.stop_deadline = 0.0, False, 0.0

        if node.preview:
            cam = ttk.Frame(root, padding=(8, 8, 8, 0))
            cam.pack(fill='x')
            for view, title in VIEWS:
                box = ttk.Frame(cam)
                box.pack(side='left', padx=4)
                ttk.Label(box, text=title).pack(anchor='w')
                frame = tk.Frame(box, width=PREVIEW_W, height=PREVIEW_W * 3 // 4, bg='#2C2C2A')
                frame.pack_propagate(False)           # 영상 유무와 관계없이 칸 크기 고정
                frame.pack()
                lbl = tk.Label(frame, text='신호 없음', bg='#2C2C2A', fg='#B4B2A9')
                lbl.pack(fill='both', expand=True)
                self.photos[view] = [lbl, None]
            self.root.after(150, self._update_video)

        top = ttk.Frame(root, padding=8)
        top.pack(fill='x')
        self.state = tk.Label(top, text='연결 대기', font=('Sans', 22, 'bold'), fg='white', bg='#888780', width=12)
        self.state.pack(side='left', padx=(0, 12))
        info = ttk.Frame(top)
        info.pack(side='left', fill='x', expand=True)
        self.info = ttk.Label(info, text='-', font=('Sans', 11))
        self.info.pack(anchor='w')
        self.job = ttk.Label(info, text='-', font=('Sans', 11))
        self.job.pack(anchor='w')
        self.robot = ttk.Label(info, text='-', font=('Sans', 11))
        self.robot.pack(anchor='w')
        self.say = ttk.Label(info, text='', font=('Sans', 12, 'bold'), foreground='#185FA5')
        self.say.pack(anchor='w')
        tk.Button(top, text='STOP', font=('Sans', 16, 'bold'), bg='#E24B4A', fg='white', width=8,
                  command=self._stop).pack(side='right')
        self.alert = tk.Label(root, text='', font=('Sans', 16, 'bold'), fg='white', bg='#E24B4A')   # 문제가 있을 때만 표시
        self.alert_at = top

        ctl = ttk.Frame(root, padding=(8, 0))
        ctl.pack(fill='x')
        for label, cmd in BUTTONS:
            b = ttk.Button(ctl, text=label, command=lambda c=cmd: self._send(c))
            b.pack(side='left', padx=2)
            self.buttons[cmd] = b
        ttk.Separator(ctl, orient='vertical').pack(side='left', fill='y', padx=8)
        self.tool = ttk.Combobox(ctl, width=14, state='readonly', values=list(node.cfg.tools))
        self.tool.pack(side='left')
        if node.cfg.tools:
            self.tool.current(0)
        self.buttons['REQUEST_TOOL'] = ttk.Button(ctl, text='공구 요청', command=self._request)
        self.buttons['REQUEST_TOOL'].pack(side='left', padx=2)

        sent = ttk.Frame(root, padding=8)
        sent.pack(fill='x')
        ttk.Label(sent, text='문장 명령:').pack(side='left')
        self.text = ttk.Entry(sent)
        self.text.pack(side='left', fill='x', expand=True, padx=4)
        self.text.bind('<Return>', lambda _e: self._sentence())
        ttk.Button(sent, text='보내기', command=self._sentence).pack(side='left')

        mid = ttk.Frame(root, padding=(8, 0))
        mid.pack(fill='both', expand=True)
        left = ttk.Frame(mid)
        left.pack(side='left', fill='y')
        ttk.Label(left, text='대기 큐').pack(anchor='w')
        self.queue = tk.Listbox(left, width=30, height=8)
        self.queue.pack(fill='x')
        ttk.Label(left, text='공구 위치').pack(anchor='w', pady=(8, 0))
        self.tools = ttk.Treeview(left, columns=('loc', 'hook'), height=8)
        self.tools.heading('#0', text='공구')
        self.tools.heading('loc', text='위치')
        self.tools.heading('hook', text='후크')
        for c, w in (('#0', 110), ('loc', 80), ('hook', 60)):
            self.tools.column(c, width=w)
        self.tools.pack(fill='x')
        ttk.Label(left, text='시작 점검 (preflight)').pack(anchor='w', pady=(8, 0))
        self.checks = ttk.Treeview(left, columns=('detail',), height=7)
        self.checks.heading('#0', text='항목')
        self.checks.heading('detail', text='결과')
        self.checks.column('#0', width=110)
        self.checks.column('detail', width=150)
        self.checks.pack(fill='x')
        ttk.Label(left, text='명령 응답').pack(anchor='w', pady=(8, 0))
        self.replies = tk.Listbox(left, width=30, height=8)
        self.replies.pack(fill='both', expand=True)

        right = ttk.Frame(mid)
        right.pack(side='left', fill='both', expand=True, padx=(8, 0))
        ttk.Label(right, text='이벤트 로그 (/work/event_log)').pack(anchor='w')
        self.log = tk.Listbox(right, font=('Monospace', 9))
        self.log.pack(fill='both', expand=True)

        self.root.after(100, self._poll)

    # ------------------------------------------------------------ actions
    def _stop(self):
        self.stop_deadline = time.monotonic() + STOP_REPLY_S
        self.node.estop()

    def _show_alert(self, text):
        if text:
            self.alert.config(text=text)
            self.alert.pack(fill='x', after=self.alert_at)
        else:
            self.alert.pack_forget()

    def _on_stop(self, accepted):
        self.stop_deadline = 0.0
        self._on_reply('STOP 요청됨' if accepted else 'STOP 실패')
        self._show_alert('' if accepted else STOP_FAILED)

    def _check_connection(self):
        now = time.monotonic()
        if self.stop_deadline and now > self.stop_deadline:
            self._on_stop(False)
        if self.connected and now - self.last_status > STALE_S:      # 옛 상태를 지금 상태로 착각하지 않게
            self.connected = False
            self.state.config(text='연결 끊김', bg='#888780')
            self.info.config(text=DISCONNECTED)
            for b in self.buttons.values():
                b.state(['disabled'])                                # STOP 은 항상 누를 수 있다

    def _send(self, cmd):
        step_id = self.step_id                        # 창을 띄운 사이 단계가 바뀌면 관제가 거절한다
        if cmd == 'CONFIRM_STEP':
            if messagebox.askyesno('직접 확인', f'{step_id} 조립 상태를 눈으로 확인했나요?\n통과시키면 다음 단계로 넘어갑니다.'):
                self.node.command(cmd, step_id)
            return
        if cmd == 'HOME' and not messagebox.askyesno('홈 이동', '로봇을 홈 위치로 이동할까요?'):
            return
        if cmd == 'RELEASE_GRIPPER' and not messagebox.askyesno(
                '그리퍼 열기', '그리퍼를 열까요?\n잡고 있는 공구가 있으면 그 자리에서 떨어집니다. 아래를 확인하세요.'):
            return
        if cmd == 'CANCEL' and not messagebox.askyesno('대기 취소', '대기 중인 작업을 모두 취소할까요?\n(지금 하는 동작은 끊지 않습니다)'):
            return
        self.node.command(cmd)

    def _request(self):
        if self.tool.get():
            self.node.command('REQUEST_TOOL', self.tool.get())

    def _sentence(self):
        t = self.text.get().strip()
        if t:
            self.node.command('TEXT', text=t)
            self.text.delete(0, 'end')

    # ------------------------------------------------------------ video
    def _update_video(self):
        try:
            self._draw_video()
        except Exception as e:                        # 화면 오류가 갱신을 멈추지 않게
            self.node.get_logger().error(f'영상 표시 오류: {e!r}')
        self.root.after(150, self._update_video)      # 약 6~7 fps 로 갱신

    def _draw_video(self):
        now = time.monotonic()
        for view, slot in self.photos.items():
            msg = self.node.take_frame(view)
            img = None
            if msg is not None:
                try:
                    img = _to_photo(msg)
                except Exception as e:                # 변환 오류가 화면 갱신 루프를 멈추지 않게
                    self.node.get_logger().error(f'preview {view} 변환 실패: {e!r}')
            if msg is not None:
                if img is not None:
                    slot[0].config(image=img, text='')
                    slot[1] = img                     # 참조 유지 (안 하면 Tk 가 지움)
                    self.last_frame[view] = now
            elif now - self.last_frame.get(view, 0) > 2.0 and slot[1] is not None:
                slot[0].config(image='', text='신호 없음')
                slot[1] = None

    # ------------------------------------------------------------ updates
    def _poll(self):
        for _ in range(200):                          # 로그가 몰려도 화면이 멈추지 않게 나눠서 처리
            try:
                kind, data = self.inbox.get_nowait()
            except queue.Empty:
                break
            self._safe(getattr(self, f'_on_{kind}'), data)
        self._safe(self._check_connection)
        self.root.after(100, self._poll)

    def _safe(self, call, *args):
        try:
            call(*args)
        except Exception as e:                        # 표시 하나가 실패해도 다음 갱신은 계속한다
            self.node.get_logger().error(f'화면 오류: {e!r}')

    def _on_status(self, s):
        self.last_status, self.connected = time.monotonic(), True
        self.step_id = s.step_id
        self.state.config(text=s.state, bg=STATE_COLOR.get(s.state, '#888780'))
        self.info.config(text=f'mode={s.mode}   session={s.session}   step {s.step}/{s.total_steps}   '
                              f'{s.step_id or "-"}   판단 {s.last_verdict or "-"} (실패 {s.attempts}회)   last: {s.last_reason}')
        cur = f'{s.current_job.kind} {s.current_job.item_id} ({s.current_job.job_id})' if s.has_current_job else '없음'
        self.job.config(text=f'실행 중: {cur}')
        hold = f'   멈춘 이유: {s.hold_reason}' if s.hold_reason else ''
        missing = f'   응답 없음: {", ".join(s.parts_missing)}' if s.parts_missing else ''
        halted = s.robot_safety not in ('', 'NORMAL', 'UNKNOWN')      # 펜던트 비상정지 등
        safety = f' / 안전 {s.robot_safety}' if s.robot_safety else ''
        robot = f'로봇: {s.robot_origin or "없음"} / {s.robot_motion} / 그리퍼 {s.robot_grip}{safety}'
        self.robot.config(text=robot + hold + missing, foreground=STATE_COLOR['STOPPED'] if halted else '')
        self.say.config(text=f'🔊 {s.last_announce}' if s.last_announce else '')
        self.queue.delete(0, 'end')
        for j in s.queue:
            self.queue.insert('end', f'[{j.priority}] {j.kind} {j.item_id}  ({j.source})')
        self.tools.delete(*self.tools.get_children())
        for t in s.tools:
            self.tools.insert('', 'end', text=t.tool_id, values=(t.location, t.hook_id))
        for h in s.hooks:                                  # 후크 쪽에서 본 상태 (종류를 모르면 '?')
            self.tools.insert('', 'end', text=f'후크 {h.hook_id}',
                              values=('차 있음' if h.occupied else '빔', h.class_id or ('?' if h.occupied else '')))
        self.checks.delete(*self.checks.get_children())
        self.checks.insert('', 'end', text=f'상태 {s.preflight_state or "-"}', values=('',))
        for c in s.preflight:
            self.checks.insert('', 'end', text=f'{CHECK_MARK.get(c.level, "?")} {c.name}{" *" if c.required else ""}',
                               values=(c.detail,))
        allowed = set(s.allowed_commands)
        for cmd, b in self.buttons.items():
            b.state(['!disabled'] if cmd in allowed else ['disabled'])

    def _on_event(self, e):
        self.log.insert('end', f'{e.node:<16} {e.stage:<10} {e.msg}')
        self.log.itemconfig('end', fg=LEVEL_COLOR.get(e.level, '#444441'))
        if self.log.size() > 500:
            self.log.delete(0, 100)
        self.log.see('end')

    def _on_reply(self, text):
        self.replies.insert(0, text)
        if self.replies.size() > 100:
            self.replies.delete(100, 'end')


def _to_photo(msg):
    """sensor_msgs/CompressedImage(jpeg) 또는 Image(bgr8/rgb8) -> Tk PhotoImage. PIL 없이 PPM 으로 변환."""
    if isinstance(msg, CompressedImage):
        import cv2
        img = cv2.imdecode(np.frombuffer(bytes(msg.data), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return None
        rgb = img[:, :, ::-1]
    elif msg.encoding in ('bgr8', 'rgb8'):
        img = np.frombuffer(bytes(msg.data), np.uint8).reshape(msg.height, msg.width, 3)
        rgb = img[:, :, ::-1] if msg.encoding == 'bgr8' else img
    else:
        return None
    step = max(1, rgb.shape[1] // PREVIEW_W)
    img = rgb[::step, ::step]
    h, w = img.shape[:2]
    ppm = f'P6 {w} {h} 255 '.encode() + np.ascontiguousarray(img).tobytes()
    return tk.PhotoImage(data=ppm, format='PPM')


def main():
    rclpy.init()
    inbox = queue.Queue()
    node = AdminNode(inbox)
    close = spin_in_thread(node)
    try:
        root = tk.Tk()
        AdminGui(root, node, inbox)
        root.mainloop()
    except KeyboardInterrupt:          # launch 를 Ctrl-C 로 끌 때 오류처럼 보이지 않게
        pass
    finally:
        close()
