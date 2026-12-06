# STATUS: DONE | 관제 | 관제 모니터 (관리자·디버그용, 작업자 화면은 work_ui 웹)
"""카메라 및 관제 상태를 표시하고 JobCommand와 EmergencyStop을 호출하는 관리자 GUI.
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

from .admin_theme import INK, LINE, MUTED, NAVY, OFFLINE, PAGE, RED, STATE, VIDEO, WHITE, Card, install_theme

CHECK_MARK = {'OK': '✓', 'WARN': '!', 'FAIL': '✗'}
LEVEL_COLOR = {'INFO': '#444441', 'WARN': '#BA7517', 'ERROR': '#E24B4A'}
VIEWS = [('robot_view', '손목'), ('top_view', '작업대'), ('side_view', '타공판')]
VIEW_TITLE = dict(VIEWS)
JOB_LABELS = {'FETCH': '공구 요청', 'STOW': '공구 걸기', 'TIDY': '작업대 정리',
              'INSPECT': '조립 확인', 'HOME': '홈 이동', 'FASTEN': '로봇 체결'}
BUTTONS = [('조립 시작', 'START_ASSEMBLY'), ('조립 그만', 'END_ASSEMBLY'), ('다 했어', 'DONE'), ('다음 안내', 'NEXT_GUIDE'),
           ('정리', 'TIDY'), ('대기 취소', 'CANCEL'), ('재개', 'RESUME'), ('홈 이동', 'HOME'), ('그리퍼 열기', 'RELEASE_GRIPPER'),
           ('네', 'YES'), ('아니요', 'NO'), ('점검', 'PREFLIGHT'), ('직접 통과', 'CONFIRM_STEP')]


class CameraTile:
    def __init__(self, parent, family, empty_text, height=None):
        self.frame = tk.Frame(parent, background=VIDEO, height=height or 1)
        self.frame.pack_propagate(False)
        self.label = tk.Label(self.frame, text=empty_text, background=VIDEO, foreground='#CCD6E4',
                              font=family)
        self.label.pack(fill='both', expand=True)
        self.empty_text = empty_text
        self.photo = self.render_key = None

    def draw(self, view, frame):
        if frame is None:
            key = (view, None)
            if self.render_key != key:
                self.label.configure(image='', text=self.empty_text)
                self.photo = None
                self.render_key = key
            return
        msg, received_at = frame
        size = (self.frame.winfo_width(), self.frame.winfo_height())
        key = (view, received_at, size)
        if min(size) <= 1 or self.render_key == key:
            return
        self.photo = _to_photo(msg, *size)
        self.label.configure(image=self.photo or '', text='' if self.photo else '영상 변환 실패')
        self.render_key = key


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
                self.create_subscription(typ, topic, lambda m, v=view: self._on_frame((v, 'raw'), m), CAMERA_QOS)
                self.create_subscription(CompressedImage, names.vision_preview_topic(view),
                                         lambda m, v=view: self._on_frame((v, 'detection'), m), STATUS_QOS)
                self.get_logger().info(f'preview {view}: {topic} ({typ.__name__})')
        self.job_cli = self.create_client(JobCommand, names.JOB_COMMAND)
        self.stop_cli = self.create_client(EmergencyStop, names.EMERGENCY_STOP)

    def _on_frame(self, key, msg):
        if key not in self.got_first:
            self.got_first.add(key)
            self.get_logger().info(f'preview {key[0]} {key[1]}: 첫 프레임 수신')
        with self.frame_lock:                     # 최신 프레임만 보관 (GUI 가 꺼내 감)
            self.frames[key] = (msg, time.monotonic())

    def take_frame(self, key):
        with self.frame_lock:
            return self.frames.pop(key, None)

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
        root.title('ToolMate 관리자 모니터')
        root.geometry(f'{min(root.winfo_screenwidth() - 32, 1200)}x{min(root.winfo_screenheight() - 96, 760)}')
        root.minsize(720, 520)
        root.configure(background=PAGE)
        self.family = install_theme(root)
        self.buttons = {}
        self.step_id = ''
        self.last_status, self.connected, self.stop_deadline = 0.0, False, 0.0

        self._build_header(root)
        self._build_command_bar(root)

        content = ttk.Panedwindow(root, orient='horizontal')
        content.pack(fill='both', expand=True, padx=14)
        if node.preview:
            video = Card(content)
            content.add(video, weight=3)
            self._build_video(video.body)

        sidebar = tk.Frame(content, background=PAGE)
        content.add(sidebar, weight=2)
        if node.preview:
            def size_panes(event):
                # Keep the camera large while preserving room for four command buttons.
                position = min(round(event.width * 0.6), max(1, event.width - 340))
                content.after_idle(content.sashpos, 0, position)

            content.bind('<Configure>', size_panes)
        self.task_card = Card(sidebar, padding=10)
        self.task_card.pack(fill='x', pady=(0, 8))
        task = self.task_card.body
        self.job_title = tk.Label(task, text='현재 작업', background=WHITE, foreground=MUTED, anchor='w')
        self.job_title.pack(fill='x')
        self.job = tk.Label(task, text='연결 대기', background=WHITE, foreground=INK,
                            font=(self.family, -23, 'bold'), anchor='w')
        self.job.pack(fill='x', pady=(2, 0))
        self.job_detail = tk.Label(task, background=WHITE, foreground=MUTED, anchor='w')
        self.job_detail.pack(fill='x')

        tools_card = Card(sidebar, padding=8)
        tools_card.pack(fill='both', expand=True)
        tabs = ttk.Notebook(tools_card.body, width=350 if node.preview else 640)
        tabs.pack(fill='both', expand=True)
        operations = ttk.Frame(tabs, padding=12)
        overview = ttk.Frame(tabs, padding=12)
        preflight = ttk.Frame(tabs, padding=12)
        events = ttk.Frame(tabs, padding=12)
        responses = ttk.Frame(tabs, padding=12)
        for panel, title in ((operations, '조작'), (overview, '작업·공구'), (preflight, '점검'),
                             (events, '로그'), (responses, '응답')):
            tabs.add(panel, text=title)

        tool = ttk.Frame(operations)
        tool.pack(fill='x', pady=(0, 7))
        self.tool = ttk.Combobox(tool, width=12, state='readonly', values=list(node.cfg.tools))
        self.tool.pack(side='left', fill='x', expand=True)
        if node.cfg.tools:
            self.tool.current(0)
        self.buttons['REQUEST_TOOL'] = ttk.Button(tool, text='공구 요청', command=self._request, style='Primary.TButton')
        self.buttons['REQUEST_TOOL'].pack(side='right', padx=(6, 0))

        ctl = ttk.Frame(operations)
        ctl.pack(fill='x', pady=(0, 6))
        for column in range(4):
            ctl.columnconfigure(column, weight=1, uniform='command')
        for index, (label, cmd) in enumerate(BUTTONS):
            b = ttk.Button(ctl, text=label, command=lambda c=cmd: self._send(c))
            b.grid(row=index // 4, column=index % 4, sticky='ew', padx=2, pady=2)
            self.buttons[cmd] = b

        for button in self.buttons.values():
            button.state(['disabled'])
        self.reply_summary = ttk.Label(operations, style='Muted.TLabel')
        self.reply_summary.pack(fill='x')
        operations.bind('<Configure>', lambda event: self.reply_summary.configure(
            wraplength=max(1, event.width - 24)))
        self.replies = self._scroll_panel(responses, tk.Listbox, height=5)

        self.info = ttk.Label(overview, text='-')
        self.info.pack(anchor='w')
        self.robot = ttk.Label(overview, text='-')
        self.robot.pack(anchor='w', pady=(0, 8))

        def wrap_overview(event):
            for label in (self.info, self.robot):
                label.configure(wraplength=max(1, event.width - 24))

        overview.bind('<Configure>', wrap_overview)
        ttk.Label(overview, text='대기 큐').pack(anchor='w')
        self.queue = self._scroll_panel(overview, tk.Listbox, height=5)
        ttk.Label(overview, text='공구 위치 및 후크').pack(anchor='w', pady=(8, 0))
        self.tools = self._scroll_panel(overview, ttk.Treeview, columns=('loc', 'hook'), height=8)
        self.tools.heading('#0', text='공구')
        self.tools.heading('loc', text='위치')
        self.tools.heading('hook', text='후크')
        for c, w in (('#0', 110), ('loc', 80), ('hook', 60)):
            self.tools.column(c, width=w)
        self.checks = self._scroll_panel(preflight, ttk.Treeview, columns=('detail',), height=7)
        self.checks.heading('#0', text='항목')
        self.checks.heading('detail', text='결과')
        self.checks.column('#0', width=110)
        self.checks.column('detail', width=240)
        self.log = self._scroll_panel(events, tk.Listbox, font=('Monospace', -13))
        self.root.after(100, self._poll)

    def _build_header(self, root):
        header = Card(root, color=NAVY, border=NAVY)
        header.pack(fill='x', padx=14, pady=(12, 10))
        top = header.body
        brand = tk.Frame(top, background=NAVY)
        brand.pack(side='left', padx=(2, 16))
        tk.Label(brand, text='ToolMate', font=(self.family, -24, 'bold'),
                 background=NAVY, foreground=WHITE).pack(anchor='w')
        tk.Label(brand, text='관리자 모니터', background=NAVY, foreground='#C8D2DF').pack(anchor='w')
        label, background, foreground = OFFLINE
        self.state = tk.Label(top, text=label, font=(self.family, -16, 'bold'),
                              bg=background, fg=foreground, padx=11, pady=5)
        self.state.pack(side='left')
        self.stop_button = tk.Button(top, text='STOP', font=(self.family, -26, 'bold'),
                                     background=RED, foreground=WHITE, activebackground='#A81D27',
                                     activeforeground=WHITE, relief='flat', borderwidth=0,
                                     padx=16, pady=5, highlightthickness=2, highlightcolor='#FFA8AE',
                                     highlightbackground='#FF9AA3', command=self._stop)
        self.stop_button.pack(side='right', padx=(10, 2))
        self.mode_label = tk.Label(top, background=NAVY, foreground='#C8D2DF')
        self.mode_label.pack(side='right', padx=6)
        self.alert = tk.Label(root, text='', font=(self.family, -16, 'bold'),
                              fg='#8A1D29', bg='#FDE2E4', pady=5)
        self.alert_at = header

    def _build_command_bar(self, root):
        footer = Card(root, padding=10)
        footer.pack(fill='x', side='bottom', padx=14, pady=(10, 12))
        row = footer.body
        row.columnconfigure(0, weight=1, uniform='footer')
        row.columnconfigure(1, weight=1, uniform='footer')
        notice = tk.Frame(row, background=WHITE)
        notice.grid(row=0, column=0, sticky='ew', padx=(0, 14))
        ttk.Label(notice, text='관제 안내', style='Muted.TLabel').pack(anchor='w')
        self.say = tk.Label(notice, text='관제 안내 대기 중', background=WHITE,
                            foreground=INK, justify='left', anchor='nw', height=2)
        self.say.pack(fill='x')
        notice.bind('<Configure>', lambda event: self.say.configure(wraplength=max(1, event.width - 2)))
        sent = ttk.Frame(row)
        sent.grid(row=0, column=1, sticky='ew')
        ttk.Label(sent, text='문장 명령', style='Muted.TLabel').pack(anchor='w', pady=(0, 3))
        self.buttons['TEXT'] = ttk.Button(sent, text='보내기', command=self._sentence, style='Primary.TButton')
        self.buttons['TEXT'].pack(side='right', padx=(6, 0))
        self.text = ttk.Entry(sent)
        self.text.pack(side='left', fill='x', expand=True, ipady=4)
        self.text.bind('<Return>', lambda _e: self._sentence())

    @staticmethod
    def _scroll_panel(parent, widget, **options):
        frame = ttk.Frame(parent)
        frame.pack(fill='both', expand=True)
        panel = widget(frame, **options)
        vertical = ttk.Scrollbar(frame, orient='vertical', command=panel.yview)
        horizontal = ttk.Scrollbar(frame, orient='horizontal', command=panel.xview)
        panel.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        panel.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        return panel

    def _build_video(self, parent):
        self.view = tk.StringVar(value='robot_view')
        self.detection_title = tk.Label(parent, font=(self.family, -22, 'bold'),
                                        foreground=INK, background=WHITE)
        self.detection_title.pack(anchor='w', pady=(0, 7))
        self.detection_tile = CameraTile(parent, (self.family, -16), '검출 결과 대기')
        self.detection_tile.frame.pack(fill='both', expand=True)
        self.video_info = ttk.Label(parent, text='', style='Muted.TLabel')
        self.video_info.pack(anchor='w', pady=(5, 3))
        self.motion_info = ttk.Label(parent, text='이동 요청 대기', style='Muted.TLabel', wraplength=450)
        self.motion_info.pack(anchor='w', pady=(0, 9))
        self.motion_job_id = ''

        ttk.Label(parent, text='실시간 원본', style='Muted.TLabel').pack(anchor='w')
        row = ttk.Frame(parent)
        row.pack(fill='x', pady=(3, 0))
        self.raw_tiles = {}
        for column, (view, label) in enumerate(VIEWS):
            row.columnconfigure(column, weight=1, uniform='camera')
            box = ttk.Frame(row)
            box.grid(row=0, column=column, sticky='ew', padx=(0, 6) if column < len(VIEWS) - 1 else 0)
            ttk.Radiobutton(box, text=label, value=view, variable=self.view,
                            style='Camera.Toolbutton').pack(fill='x', pady=(0, 3))
            tile = CameraTile(box, (self.family, -13), '신호 없음', height=78)
            tile.frame.pack(fill='x')
            tile.label.configure(cursor='hand2')
            tile.label.bind('<Button-1>', lambda _event, selected=view: self.view.set(selected))
            self.raw_tiles[view] = tile

        def size_thumbnails(event):
            height = max(38, min(88, event.height // 6))
            for tile in self.raw_tiles.values():
                tile.frame.configure(height=height)

        parent.bind('<Configure>', size_thumbnails)
        self.preview_frames = {}
        self.view.trace_add('write', lambda *_: self._safe(self._update_selected_view))
        self._update_selected_view()
        self.root.after(150, self._update_video)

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
            _, background, foreground = OFFLINE
            self.state.config(text='연결 끊김', bg=background, fg=foreground)
            self.info.config(text=DISCONNECTED)
            self.mode_label.config(text='')
            self._show_task('상태 확인 불가', '관제 연결이 끊겼어요.')
            self.say.config(text=DISCONNECTED)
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
        if self.buttons['TEXT'].instate(['disabled']):
            return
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
        for view, tile in self.raw_tiles.items():
            frame = self._camera_frame(view, 'raw')
            self._safe(tile.draw, view, frame if frame and now - frame[1] <= 2.0 else None)
        self._update_selected_view()

    def _camera_frame(self, view, source):
        key = (view, source)
        latest = self.node.take_frame(key)
        if latest is not None:
            self.preview_frames[key] = latest
        return self.preview_frames.get(key)

    def _update_selected_view(self):
        view = self.view.get()
        frame = self._camera_frame(view, 'detection')
        self.detection_title.configure(text=f'{VIEW_TITLE[view]} · 마지막 비전 판정')
        self.detection_tile.draw(view, frame)
        if frame is None:
            self.video_info.configure(text='이 카메라에서 비전 작업이 실행되면 결과가 표시돼요.')
            return
        captured = time.strftime('%H:%M:%S', time.localtime(frame[0].header.stamp.sec))
        self.video_info.configure(text=f'촬영 {captured}  ·  초록: 비전 후보  ·  주황: 기타 검출')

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

    def _show_task(self, title, detail, color=WHITE, border=LINE):
        self.task_card.surface(color, border)
        for label in (self.job_title, self.job, self.job_detail):
            label.configure(background=color)
        self.job.configure(text=title)
        self.job_detail.configure(text=detail)

    def _on_status(self, s):
        self.last_status, self.connected = time.monotonic(), True
        self.step_id = s.step_id
        if hasattr(self, 'motion_info'):
            job_id = s.current_job.job_id if s.has_current_job else ''
            if job_id != self.motion_job_id:
                self.motion_job_id = job_id
                self.motion_info.configure(text='이동 요청 대기')
        label, background, foreground = STATE.get(s.state, OFFLINE)
        self.state.config(text=f'{label} · {s.state}' if s.state in STATE else label,
                          bg=background, fg=foreground)
        self.mode_label.config(text=s.mode.upper())
        self.info.config(text=f'mode={s.mode}   session={s.session}   step {s.step}/{s.total_steps}   '
                              f'{s.step_id or "-"}   판단 {s.last_verdict or "-"} (실패 {s.attempts}회)   last: {s.last_reason}')
        detail = f'대기 {len(s.queue)}건'
        title = '대기 중' if s.state == 'READY' else label
        if s.has_current_job:
            job = s.current_job
            title = JOB_LABELS.get(job.kind, job.kind)
            tool = self.node.cfg.tools.get(job.item_id)
            if tool:
                title += f' · {(tool.get("names_ko") or [job.item_id])[0]}'
            detail = f'{job.kind}  ·  {job.job_id}  ·  {detail}'
        if s.state == 'STOPPED':
            self._show_task('작업 정지', detail, '#FFF1F1', '#F4B2B6')
        elif s.state == 'BUSY':
            self._show_task(title, detail, '#FFFBEC', '#F3CE5A')
        else:
            self._show_task(title, detail)
        hold = f'   멈춘 이유: {s.hold_reason}' if s.hold_reason else ''
        missing = f'   응답 없음: {", ".join(s.parts_missing)}' if s.parts_missing else ''
        halted = s.robot_safety not in ('', 'NORMAL', 'UNKNOWN')      # 펜던트 비상정지 등
        safety = f' / 안전 {s.robot_safety}' if s.robot_safety else ''
        robot = f'로봇: {s.robot_origin or "없음"} / {s.robot_motion} / 그리퍼 {s.robot_grip}{safety}'
        self.robot.config(text=robot + hold + missing, foreground=RED if halted else INK)
        self.say.config(text=s.last_announce or '관제 안내 대기 중')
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
        if (hasattr(self, 'motion_info') and e.job_id and e.job_id == self.motion_job_id
                and (e.stage == 'MOTION_GOAL' or e.msg.startswith(f'{e.stage} '))
                and e.stage):
            self.motion_info.configure(text=e.msg)
        self.log.insert('end', f'{e.node:<16} {e.stage:<10} {e.msg}')
        self.log.itemconfig('end', fg=LEVEL_COLOR.get(e.level, '#444441'))
        if self.log.size() > 500:
            self.log.delete(0, 100)
        self.log.see('end')

    def _on_reply(self, text):
        self.reply_summary.config(text=text)
        self.replies.insert(0, text)
        if self.replies.size() > 100:
            self.replies.delete(100, 'end')


def _to_photo(msg, max_width, max_height):
    """sensor_msgs/CompressedImage(jpeg) 또는 Image(bgr8/rgb8) -> Tk PhotoImage. PIL 없이 PPM 으로 변환."""
    import cv2

    if isinstance(msg, CompressedImage):
        img = cv2.imdecode(np.frombuffer(bytes(msg.data), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return None
        rgb = img[:, :, ::-1]
    elif msg.encoding in ('bgr8', 'rgb8'):
        img = np.frombuffer(bytes(msg.data), np.uint8).reshape(msg.height, msg.width, 3)
        rgb = img[:, :, ::-1] if msg.encoding == 'bgr8' else img
    else:
        return None
    height, width = rgb.shape[:2]
    scale = min(max_width / width, max_height / height)
    img = cv2.resize(rgb, (max(1, int(width * scale)), max(1, int(height * scale))),
                     interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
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
