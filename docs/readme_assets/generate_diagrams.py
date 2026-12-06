"""ToolMate README 다이어그램 (좌표를 직접 지정한 SVG). 실행: python3 docs/readme_assets/generate_diagrams.py"""
import sys, os, html

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
NAMES = {'0_overview.svg': 'arch_overview.svg', '8_hw_sw.svg': 'arch_hw_sw.svg', '7_nodes.svg': 'arch_nodes.svg',
         '1_state.svg': 'flow_state.svg', 'fetch.svg': 'flow_fetch.svg', 'tidy.svg': 'flow_tidy.svg', 'assembly.svg': 'flow_assembly.svg'}
FONT = "Pretendard, 'Noto Sans KR', 'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif"
C = dict(navy='#102239', blue='#266FB0', teal='#20B0BA', orange='#E29830', green='#218B70', red='#C0392B',
         ink='#232F3E', mute='#5B6F83', panel='#F1F5F9', border='#CDD8E4', line='#8A99AB')
ST = {
    'hub':    ('#102239', '#102239', '#FFFFFF', '#CADCFC'),
    'part':   ('#FFFFFF', '#266FB0', '#102239', '#5B6F83'),
    'input':  ('#E7F6F7', '#20B0BA', '#102239', '#5B6F83'),
    'device': ('#F1F5F9', '#B9C6D3', '#232F3E', '#5B6F83'),
    'stop':   ('#FCEDEC', '#C0392B', '#C0392B', '#232F3E'),
    'warn':   ('#FFF6E8', '#E29830', '#8A5A12', '#5B6F83'),
    'ok':     ('#E8F5F0', '#218B70', '#155E4B', '#5B6F83'),
    'chip':   ('#FFFFFF', '#CDD8E4', '#232F3E', '#5B6F83'),
}
KIND = {'action': ('#266FB0', 3.2, None), 'service': ('#266FB0', 1.6, None), 'topic': ('#8A99AB', 1.6, '6 4'),
        'hw': ('#5B6F83', 1.6, None), 'stop': ('#C0392B', 1.8, None), 'flow': ('#5B6F83', 1.6, None),
        'retry': ('#E29830', 1.6, '6 4')}


class Svg:
    def __init__(self, w, h, title):
        self.w, self.h, self.title, self.el = w, h, title, []

    def box(self, x, y, w, h, title, sub=None, style='part', ts=15, ss=12, r=10, align='middle', bold=True):
        f, s, tc, sc = ST[style]
        lw = 2 if style in ('part', 'input', 'stop', 'warn', 'ok') else 1.2
        self.el.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{f}" stroke="{s}" stroke-width="{lw}"/>')
        lines = [(title, ts, 700 if bold else 500, tc)] + [(t, ss, 400, sc) for t in (sub.split('\n') if sub else [])]
        lh = [l[1] * 1.3 for l in lines]
        cy = y + h / 2 - sum(lh) / 2
        tx = x + w / 2 if align == 'middle' else x + 14
        for (t, size, wt, col), l in zip(lines, lh):
            cy += l
            self.el.append(f'<text x="{tx}" y="{cy - l * 0.28:.1f}" font-size="{size}" font-weight="{wt}" fill="{col}" text-anchor="{"middle" if align == "middle" else "start"}">{html.escape(t)}</text>')

    def text(self, x, y, t, size=12, col=C['mute'], anchor='middle', wt=400, halo=True):
        for i, line in enumerate(t.split('\n')):
            h = ' class="halo"' if halo else ''
            self.el.append(f'<text{h} x="{x}" y="{y + i * size * 1.3:.1f}" font-size="{size}" font-weight="{wt}" fill="{col}" text-anchor="{anchor}">{html.escape(line)}</text>')

    def path(self, pts, kind='service', head=True, tail=False):
        col, w, dash = KIND[kind]
        d = 'M ' + ' L '.join(f'{x:.1f} {y:.1f}' for x, y in pts)
        mk = col.strip('#')
        extra = (f' marker-end="url(#a{mk})"' if head else '') + (f' marker-start="url(#s{mk})"' if tail else '')
        da = f' stroke-dasharray="{dash}"' if dash else ''
        self.el.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{w}"{da}{extra} stroke-linejoin="round"/>')

    def line(self, x1, y1, x2, y2, kind='service', head=True, tail=False):
        self.path([(x1, y1), (x2, y2)], kind, head, tail)

    def panel(self, x, y, w, h, label=None, fill='#F7F9FB', stroke='#CDD8E4', dash=None):
        da = f' stroke-dasharray="{dash}"' if dash else ''
        self.el.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{fill}" stroke="{stroke}" stroke-width="1.2"{da}/>')
        if label:
            self.el.append(f'<text x="{x + 16}" y="{y + 24}" font-size="13" font-weight="700" fill="{C["mute"]}">{html.escape(label)}</text>')

    def legend(self, x, y, items):
        for k, lab in items:
            col, w, dash = KIND[k]
            da = f' stroke-dasharray="{dash}"' if dash else ''
            self.el.append(f'<line x1="{x}" y1="{y}" x2="{x + 34}" y2="{y}" stroke="{col}" stroke-width="{w}"{da} marker-end="url(#a{col.strip("#")})"/>')
            self.el.append(f'<text x="{x + 44}" y="{y + 4}" font-size="12" fill="{C["mute"]}">{html.escape(lab)}</text>')
            x += 44 + len(lab) * 9 + 36

    def save(self, name):
        cols = sorted({v[0].strip('#') for v in KIND.values()})
        defs = ''.join(
            f'<marker id="a{c}" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="11" markerHeight="11" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="#{c}"/></marker>'
            f'<marker id="s{c}" viewBox="0 0 10 10" refX="1" refY="5" markerUnits="userSpaceOnUse" markerWidth="11" markerHeight="11" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="#{c}"/></marker>'
            for c in cols)
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" height="{self.h}" role="img" aria-label="{html.escape(self.title)}" font-family="{FONT}">'
               f'<title>{html.escape(self.title)}</title><defs>{defs}<style>.halo{{paint-order:stroke;stroke:#fff;stroke-width:5px;stroke-linejoin:round}}</style></defs>'
               f'<rect width="100%" height="100%" fill="#FFFFFF"/>' + ''.join(self.el) + '</svg>')
        with open(os.path.join(OUT, NAMES.get(name, name)), 'w', encoding='utf-8') as f:
            f.write(svg)


# ============ 1. 전체 시스템 구성 ============
s = Svg(1200, 700, 'ToolMate 전체 시스템 구성: 입력 → 관제 → 기능 파트 → 장비')
xs3 = [40, 430, 820]; w3 = 340
ins = [('작업자 음성', 'work_voice · 문장 → 명령 해석'), ('작업자 웹 화면', 'work_ui · Next.js → FastAPI → rosbridge'), ('관리자 모니터', 'admin_gui · cli (work_control)')]
for x, (t, d) in zip(xs3, ins):
    s.box(x, 30, w3, 72, t, d, 'input', 16, 12.5)
for x in xs3[:2] + [xs3[2]]:
    s.line(x + w3 / 2 - 30, 102, x + w3 / 2 - 30, 168, 'service')
    s.line(x + w3 / 2 + 30, 168, x + w3 / 2 + 30, 102, 'topic')
s.text(xs3[1] + w3 / 2 - 40, 140, '작업 명령 · 정지', 12, C['blue'], 'end')
s.text(xs3[1] + w3 / 2 + 40, 140, '관제 상태 · 안내', 12, C['mute'], 'start')
s.box(40, 168, 1120, 92, 'work_control  관제 — 유일한 허브', '명령 접수 · 작업 큐(우선순위) · 시작 점검 · 조립 단계 진행 · STOP / RESUME · heartbeat 10 Hz', 'hub', 19, 13.5)
parts = [('work_vision', '비전', '후크 점유 · 공구 잡을 점\n걸기 고리·걸쇠 · 손 depth', 'service', 'Service'),
         ('work_robot', '로봇', 'MoveTo · PickPlace · HandOff\nMoveIt 계획 · 외력 감시', 'action', 'Action'),
         ('work_hand', '손 인식', 'MediaPipe 손바닥\n탑뷰 XY · 손목 마스크', 'service', 'Service'),
         ('work_assembly', '조립 판정', '손목 사진 → 단계 번호\nSmolVLM2 (YOLO · GPT-4o 선택)', 'service', 'Service'),
         ('work_database', '기록', '작업 결과 · 이벤트 로그\nJSONL · MongoDB', 'topic', 'Topic')]
pw, pg = 208, 20
for i, (pkg, ko, d, kind, lab) in enumerate(parts):
    x = 40 + i * (pw + pg); cx = x + pw / 2
    s.line(cx, 260, cx, 340, kind)
    s.text(cx + 8, 304, lab, 12, C['blue'] if kind != 'topic' else C['mute'], 'start', 700)
    s.box(x, 340, pw, 112, f'{ko}  {pkg}', d, 'part', 14, 12)
devs = {0: ('카메라 3대', 'cobot_camera\n탑뷰 · 사이드뷰 · 손목 D435i'), 1: ('M0609 + RG2', 'DSR 드라이버 · MoveIt\nRG2 Modbus TCP'),
        3: ('OpenAI API', '판정 선택지\n(gpt-4o)'), 4: ('MongoDB', 'task_results\nevent_logs')}
for i, (t, d) in devs.items():
    x = 40 + i * (pw + pg); cx = x + pw / 2
    s.line(cx, 452, cx, 512, 'hw', head=False)
    s.box(x, 512, pw, 80, t, d, 'device', 14, 11.5)
s.panel(40, 612, 1120, 60, None, '#FFFFFF', '#E3E8EE')
s.legend(64, 642, [('action', 'Action (진행·취소가 필요한 로봇 동작)'), ('service', 'Service (요청·응답)'), ('topic', 'Topic (상태·기록 방송)')])
s.text(1136, 647, 'mode:=fake 이면 work_fake 가 같은 이름으로 비전·로봇·판정·손을 대신함', 12, C['orange'], 'end')
s.save('0_overview.svg')

# ============ 2. HW / SW 아키텍처 ============
s = Svg(1200, 786, 'ToolMate HW/SW 아키텍처: 관제 PC 계층과 장비 연결')
tops = [('작업자 브라우저', '태블릿 · PC', 'HTTP'), ('관리자 모니터', 'admin_gui', 'HDMI'), ('마이크 · 스피커', '음성 입력 · 안내', 'USB · 오디오')]
for i, (t, d, lab) in enumerate(tops):
    x = 40 + i * 270
    s.box(x, 24, 240, 60, t, d, 'input', 15, 12)
    s.line(x + 120, 84, x + 120, 128, 'hw', head=False)
    s.text(x + 130, 112, lab, 12, C['mute'], 'start')
s.box(880, 24, 280, 60, 'OpenAI API (인터넷)', 'whisper-1 · gpt-4o · HTTPS', 'device', 15, 12)
s.line(1020, 84, 1020, 128, 'hw', head=False)
s.text(1030, 112, 'HTTPS', 12, C['mute'], 'start')
s.panel(30, 128, 1140, 422, '관제 PC — Ubuntu 24.04 · ROS 2 Jazzy · Python 3.12 · GPU', '#F4F7FA', '#B9C6D3')
bands = [('웹 계층', [('Next.js', '작업자 화면 :3000'), ('FastAPI', '명령 · 영상 :8000'), ('rosbridge', 'WebSocket :9090'), ('MongoDB', '결과 · 로그 · 채팅')], 'chip'),
         ('관제 계층', [('work_control', '작업 큐 · 시작 점검 · 조립 단계 · STOP/RESUME · heartbeat')], 'hub'),
         ('파트 계층', [('work_vision', 'YOLO seg · PCA'), ('work_robot', 'DsrMotion · RG2'), ('work_hand', 'MediaPipe'), ('work_assembly', 'SmolVLM2'), ('work_voice', '해석 · TTS'), ('work_database', 'JSONL · Mongo')], 'part'),
         ('드라이버', [('dsr_controller2', '/dsr01 · DSR_ROBOT2'), ('MoveIt move_group', '계획 전용 · m0609_gz'), ('cobot_camera', 'RealSense SDK · V4L2 · UDP')], 'chip')]
by = 166
for name, chips, st in bands:
    s.text(52, by + 34, name, 13, C['mute'], 'start', 700, halo=False)
    n = len(chips); gap = 12; w = (1020 - gap * (n - 1)) / n
    for i, (t, d) in enumerate(chips):
        s.box(136 + i * (w + gap), by, w, 64, t, d, st, 14, 11.5)
    by += 98
for y in (230, 328, 426):
    s.line(600, y, 600, y + 34, 'flow', head=True, tail=True)
s.text(612, 252, 'rosbridge ⇄ 관제', 11.5, C['mute'], 'start')
s.text(612, 350, 'ROS 2 DDS (Service · Action · Topic)', 11.5, C['mute'], 'start')
s.text(612, 448, 'DSR 서비스 · 카메라 토픽', 11.5, C['mute'], 'start')
hws = [('Doosan M0609', '+ 컨트롤러 192.168.1.100', 'Ethernet', 'device'), ('OnRobot RG2', 'Compute Box 192.168.1.1:502', 'Modbus TCP', 'device'),
       ('RealSense D435i', '손목 · color + aligned depth', 'USB 3', 'device'), ('웹캠 1  top_view', '작업대 위 · /dev/top_view', 'USB', 'device'),
       ('웹캠 2  side_view', '타공판 옆 · /dev/side_view', 'USB', 'device')]
hw_w = (1140 - 4 * 14) / 5
for i, (t, d, lab, st) in enumerate(hws):
    x = 30 + i * (hw_w + 14); cx = x + hw_w / 2
    s.line(cx, 550, cx, 620, 'hw', head=False)
    s.text(cx + 8, 592, lab, 12, C['mute'], 'start')
    s.box(x, 620, hw_w, 70, t, d, st, 14, 11)
s.box(30, 712, 555, 54, '티치 펜던트 비상정지', '컨트롤러가 먼저 정지 → RobotState.safety 로 관제에 전달', 'stop', 14, 11.5)
s.box(615, 712, 555, 54, '물리 비상정지', '소프트웨어 STOP · 카메라 · MediaPipe 로 대체하지 않음', 'stop', 14, 11.5)
s.save('8_hw_sw.svg')

# ============ 3. ROS 2 노드 구성 ============
s = Svg(1200, 690, 'ToolMate ROS 2 노드 구성: 실행 노드와 통신 이름 (system.launch.py mode:=real)')
ins = [('voice_node', '음성 문장 → 명령 해석'), ('rosbridge_websocket', '작업자 웹 (FastAPI)'), ('admin_gui', '관리자 모니터'), ('tts_node', '안내 음성 출력')]
iy = [40, 182, 324, 466]
for y, (t, d) in zip(iy, ins):
    s.box(30, y, 220, 86, t, d, 'input', 15, 12)
s.box(430, 40, 200, 600, 'control_node', '관제 노드\n\n작업 큐\n시작 점검\n조립 단계\nSTOP · RESUME\nheartbeat', 'hub', 18, 13.5)
in_l = [('job_command (TEXT)\n⇄ parse_command', 'service', True), ('job_command · emergency_stop\n← control_status', 'service', True),
        ('job_command · emergency_stop\n← control_status · event_log', 'service', True), ('/work/announce', 'topic', False)]
for y, (lab, kind, two) in zip(iy, in_l):
    cy = y + 43
    if kind == 'topic':
        s.line(430, cy, 250, cy, 'topic')
    else:
        s.line(250, cy, 430, cy, kind, tail=two)
    s.text(340, cy - 26 if '\n' in lab else cy - 10, lab, 11.5, C['mute'])
parts = [('vision_node', '공구 · 후크 · 걸기 · 손 depth', 'inspect_board · locate_tools\nlocate_hang · capture_image', 'service'),
         ('robot_node', 'MoveTo · PickPlace · HandOff', 'Action  move_to · pick_place\nhandoff  (+ heartbeat ⇄ state)', 'action'),
         ('work_hand', '손바닥 XY · 손바닥 마스크', 'hand/locate\nlocate_palm_mask', 'service'),
         ('assembly_node', '조립 단계 판정', 'assembly/judge', 'service'),
         ('db_node', '결과 · 로그 저장', '/work/task_result\n/work/event_log', 'topic')]
py = [40, 166, 292, 418, 544]
for y, (t, d, lab, kind) in zip(py, parts):
    cy = y + 48
    s.line(630, cy, 830, cy, kind)
    s.text(730, cy - 28 if '\n' in lab else cy - 10, lab, 11.5, C['blue'] if kind != 'topic' else C['mute'])
    s.box(830, y, 190, 96, t, d, 'part', 15, 11.5)
drv = {0: ('카메라 3대', '/camera/*_view\n+ 손목 depth'), 1: ('두산 드라이버', '/dsr01 + MoveIt\nmove_group'), 4: ('MongoDB', 'task_results\nevent_logs')}
for i, (t, d) in drv.items():
    y = py[i]; cy = y + 48
    if i == 0:
        s.line(1060, cy, 1020, cy, 'topic')
    else:
        s.line(1020, cy, 1060, cy, 'hw', head=False)
    s.box(1060, y + 6, 130, 84, t, d, 'device', 13, 10.5)
s.legend(30, 668, [('action', 'Action'), ('service', 'Service'), ('topic', 'Topic')])
s.text(1180, 672, '모든 서비스 · Action 의 호출자는 control_node 하나 · 이름은 work_common/names.py', 12, C['mute'], 'end')
s.save('7_nodes.svg')

# ============ 4. 관제 상태 머신 ============
s = Svg(1200, 470, 'ToolMate 관제 상태 머신 (ControlStatus.state)')
BX = [40, 345, 650, 955]; BW = 205
st = [('CHECKING', '시작 점검 · 움직이지 않음', 'part'), ('READY', '명령 대기', 'part'), ('BUSY', '작업 실행', 'hub'), ('WAIT_WORKER', '작업자 조립 차례', 'warn')]
for (t, d, sty), x in zip(st, BX):
    s.box(x, 70, BW, 90, t, d, sty, 18, 12.5)
s.text(40, 46, '관제 켜짐 → CHECKING', 12.5, C['mute'], 'start')
def h(i, y, lab, ly, back=False):
    x1, x2 = BX[i] + BW, BX[i + 1]
    s.line(x2 if back else x1, y, x1 if back else x2, y, 'service'); s.text((x1 + x2) / 2, ly, lab, 12.5, C['ink'])
h(0, 104, '점검 통과', 94)
h(1, 104, '작업 시작', 94)
h(1, 132, '큐 비움', 152, True)
h(2, 104, '작업자 차례', 94)
h(2, 132, 'DONE · 요청', 152, True)
s.box(40, 330, 1120, 74, 'STOPPED  정지', '어느 상태에서든 STOP · 펜던트 비상정지 · 동작 실패 → 새 동작 차단 · Action 취소 · 큐는 남김', 'stop', 18, 13)
for x in (80, 385, 752, 1057):
    s.line(x, 160, x, 330, 'stop')
s.text(90, 292, '필수 점검 FAIL', 12.5, C['red'], 'start')
for x, lab in [(210, 'RESUME\n점검 실패 · 안전정지 뒤'), (515, 'RESUME\n정지 · 빈 그리퍼 확인')]:
    s.line(x, 330, x, 160, 'service')
    s.text(x + 10, 214, lab, 12.5, C['blue'], 'start')
s.text(600, 440, '펜던트 비상정지는 컨트롤러가 먼저 멈추고 RobotState.safety 로 전달 · heartbeat 가 1초 끊기면 로봇 노드가 스스로 정지', 12.5, C['mute'])
s.save('1_state.svg')

# ============ 5. 공구 전달 (손 전달) ============
s = Svg(1200, 520, 'FETCH 공구 전달: 찾기 · 파지 → 작업자 손 전달')
s.panel(20, 20, 1160, 200, '① 찾기 · 파지')
s.panel(20, 244, 1160, 196, '② 손 전달  HandOff')
row1 = [('공구 요청', 'REQUEST_TOOL\n음성 · 웹 · GUI', 'input'), ('타공판 확인', 'InspectBoard\n사이드뷰 후크 점유', 'part'),
        ('공구 앞 촬영', 'MoveTo(board)\n없으면 작업대 table_scan', 'part'), ('잡을 점 재측정', 'LocateTools\n손목 RGB-D depth', 'part'),
        ('파지 → HOME', 'HandOff(PICK_HOME)\n접근 · 파지 · 빼기', 'hub')]
row2 = [('손 위치', '탑뷰 → work_hand\n손바닥 XY', 'part'), ('손 위로 접근', 'HandOff(APPROACH)\n공구 쥔 채', 'part'),
        ('손바닥 XYZ', '손목 RGB-D 표본 3개\n마스크 · 안정 확인', 'part'), ('전달', 'HandOff(TRANSFER)\n하강 · 외력 감시 · 열기', 'hub'),
        ('확인 · 기록', '후크 비었는지 재확인\nPASS · 안내', 'ok')]
bw, gap = 196, 34
for r, (row, y) in enumerate([(row1, 64), (row2, 288)]):
    for i, (t, d, sty) in enumerate(row):
        x = 44 + i * (bw + gap)
        s.box(x, y, bw, 100, t, d, sty, 15, 12)
        if i < 4:
            s.line(x + bw, y + 50, x + bw + gap, y + 50, 'flow')
x5 = 44 + 4 * (bw + gap)
s.path([(x5 + bw / 2, 164), (x5 + bw / 2, 196), (44 + bw - 40, 196), (44 + bw - 40, 288)], 'flow')
s.text(600, 190, '"공구 준비됐어요. 손을 펴 주세요."', 12.5, C['mute'])
x4 = 44 + 3 * (bw + gap)
s.path([(x4 + bw / 2, 388), (x4 + bw / 2, 420), (44 + bw / 2, 420), (44 + bw / 2, 388)], 'retry')
s.text((x4 + 44 + bw) / 2, 414, '예상 밖 접촉 · 외력 이상 → 공구 쥔 채 HOME 복귀 → 다시 시도 (최대 3회)', 12.5, C['orange'])
s.box(44, 456, 1112, 46, '3회 실패 · HOME 미확인 · 안전 정지 → 공구를 쥔 채 HOLD (작업 큐 멈춤)', None, 'stop', 13.5)
s.save('fetch.svg')

# ============ 6. 공구 정리 ============
s = Svg(1200, 420, 'TIDY / STOW 공구 정리: 작업대 공구를 타공판 후크에 걸기')
row1 = [('정리 요청', 'TIDY · 조립 완료 후 자동', 'input'), ('작업대 탐색', 'LocateTools(table_scan)\n탑뷰', 'part'),
        ('STOW 등록', '공구 하나씩 큐에 넣기\n(그 사이 FETCH 가능)', 'part'), ('빈 후크 선택', 'InspectBoard\n사이드뷰', 'part'),
        ('파지', 'MoveTo(table) → table_refine\n손목 depth · 방향', 'part')]
row2 = [('후크 앞 촬영', 'PickPlace → HANG_VIEW\n공구 쥔 채 정지', 'part'), ('고리 · 걸쇠 측정', 'LocateHang\nring · pin (base mm)', 'part'),
        ('위치 검사', '걸쇠 ↔ 후크 자리\n60 mm 이내?', 'warn'), ('걸기', 'PickPlace(HAND → HOOK)\n보정 · 삽입 · 놓기', 'hub'),
        ('재확인', 'InspectBoard\n후크에 걸렸는지', 'ok')]
for r, (row, y) in enumerate([(row1, 30), (row2, 196)]):
    for i, (t, d, sty) in enumerate(row):
        x = 44 + i * (bw + gap)
        s.box(x, y, bw, 100, t, d, sty, 15, 12)
        if i < 4:
            s.line(x + bw, y + 50, x + bw + gap, y + 50, 'flow')
s.path([(x5 + bw / 2, 130), (x5 + bw / 2, 163), (44 + bw / 2, 163), (44 + bw / 2, 196)], 'flow')
x2 = 44 + 2 * (bw + gap)
s.path([(x5 + bw, 246), (1184, 246), (1184, 14), (44 + 1 * (bw + gap) + bw / 2, 14), (44 + 1 * (bw + gap) + bw / 2, 30)], 'retry')
s.text(780, 18, '다음 공구 · 재탐색 (max_rounds)', 12.5, C['orange'])
s.box(x2, 346, bw * 2 + gap, 50, '측정 실패 · 위치 불일치 → 공구를 쥔 채 HOLD', None, 'stop', 13.5)
s.line(x2 + bw / 2, 296, x2 + bw / 2, 346, 'stop')
s.save('tidy.svg')

# ============ 7. 조립 단계 판정 ============
s = Svg(1200, 420, 'INSPECT 조립 단계 판정: 관제가 단계를 넘기고 판정기는 사진 한 장만 판정')
row = [('조립 시작', 'START_ASSEMBLY\n시작 상태 확인', 'input'), ('단계 안내', 'WAIT_WORKER\n작업자 조립', 'warn'),
       ('다 했어', 'DONE\n→ MoveTo(view_assembly)', 'input'), ('손목 사진', 'CaptureImage\n요청 이후 프레임', 'part'),
       ('판정', 'JudgeAssembly\nSmolVLM2 기본', 'hub')]
for i, (t, d, sty) in enumerate(row):
    x = 44 + i * (bw + gap)
    s.box(x, 30, bw, 100, t, d, sty, 15, 12)
    if i < 4:
        s.line(x + bw, 80, x + bw + gap, 80, 'flow')
xp = 44 + 3 * (bw + gap)
s.box(xp, 210, bw, 92, 'PASS', '다음 단계 안내\n마지막이면 조립 종료 → TIDY', 'ok', 15, 11.5)
s.box(x5, 210, bw, 92, 'FAIL · UNSURE', '고칠 점 안내 · 재촬영\n같은 단계 유지', 'warn', 15, 11.5)
s.line(x5 + bw / 2 - 40, 130, xp + bw / 2, 210, 'flow')
s.line(x5 + bw / 2, 130, x5 + bw / 2, 210, 'flow')
xb = 44 + 1 * (bw + gap) + bw / 2
s.path([(xp + bw / 2, 302), (xp + bw / 2, 336), (xb - 24, 336), (xb - 24, 130)], 'flow')
s.path([(x5 + bw / 2, 302), (x5 + bw / 2, 362), (xb + 24, 362), (xb + 24, 130)], 'retry')
s.text(600, 330, 'PASS → 다음 단계', 12.5, C['green'], wt=700)
s.text(600, 356, 'FAIL · UNSURE → 같은 단계 다시', 12.5, C['orange'], wt=700)
s.text(600, 400, '같은 단계에서 연속 3회 통과하지 못하면 관리자 모니터에서만 확인 가능 (MANUAL 기록) · STOP 뒤 도착한 판정은 버림', 12.5, C['mute'])
s.save('assembly.svg')
# Additional README figures; no rasterizer or installed font file required.
from pathlib import Path
import yaml


def sequence_svg(name, title, rows):
    w = 1200
    h = 90 + len(rows) * 125
    s = Svg(w, h, title)
    s.text(w/2, 32, title, 22, C['navy'], wt=700, halo=False)
    for ri, row in enumerate(rows):
        bw = 208 if len(row) == 5 else (w - 88 - 26*(len(row)-1))/len(row)
        gap = (w - 88 - len(row)*bw)/(len(row)-1) if len(row)>1 else 0
        y = 60 + ri*125
        for i,(label,detail,style) in enumerate(row):
            x=44+i*(bw+gap)
            s.box(x,y,bw,88,label,detail,style,16,12)
            if i: s.line(x-gap,y+44,x,y+44,'flow')
        if ri:
            old=rows[ri-1]; oldbw=208 if len(old)==5 else (w-88-26*(len(old)-1))/len(old)
            s.path([(w-44-oldbw/2,y-37),(w-44-oldbw/2,y-23),(44+bw/2,y-23),(44+bw/2,y)],'flow')
    s.save(name)


sequence_svg('scenario.svg','ToolMate | 사람 중심 조립 보조 시나리오',[
    [('01  준비','작업대·후크 상태 확인','input'),('02  공구 요청','음성 · 웹 · GUI','input'),('03  직접 손 전달','탐색 · 파지 · 손 XYZ','hub')],
    [('04  조립 보조','작업자 조립 · 단계 판정','warn'),('05  자동 정리','공구 탐색 · 빈 후크 거치','part'),('06  결과 기록','관제 · 웹 · DB','ok')]])

s=Svg(1200,415,'운영 인터페이스와 기록 | 기능 구성도 (실제 화면 아님)')
s.text(600,30,'운영 인터페이스와 기록 | 기능 구성도',22,C['navy'],wt=700,halo=False)
s.box(35,75,240,90,'작업자 웹','Next.js · 음성 · 버튼','input')
s.box(320,75,240,90,'FastAPI','Whisper · API · 영상','part')
s.box(605,75,240,90,'rosbridge','WebSocket :9090','part')
s.box(890,75,275,90,'work_control','명령 · FSM · 큐','hub')
for a,b in [(275,320),(560,605),(845,890)]:s.line(a,120,b,120,'service',tail=True)
s.box(35,250,330,100,'관리자 GUI','상태 · 후크 · 로그 · 영상\nSTOP / RESUME','input')
s.path([(365,300),(580,300),(580,200),(1027,200),(1027,165)],'service',tail=True)
s.box(825,250,340,100,'work_database','작업 결과 · 이벤트\nJSONL / MongoDB','ok')
s.line(1027,165,1027,250,'topic')
s.text(600,395,'화면은 관제 상태를 표시하며 실제 작업 순서는 관제에서 결정합니다.',13,C['mute'],halo=False)
s.save('ui.svg')

s=Svg(1200,460,'3대 카메라 공유 | 개발 모드와 최종 실행 모드')
s.text(600,30,'3대 카메라 공유 | 개발 및 실물 통합',22,C['navy'],wt=700,halo=False)
for i,(label,detail) in enumerate([('탑뷰 웹캠','공구·손 XY'),('사이드뷰 웹캠','후크 점유'),('D435i 손목','RGB + 정렬 Depth')]):
    x=40+390*i;s.box(x,65,340,75,label,detail,'device');s.path([(x+170,140),(x+170,164),(600,164),(600,190)],'hw')
s.box(440,190,320,70,'cobot_camera','USB 장치 수집','hub')
for i,(label,detail,sty) in enumerate([('ROS Topic','raw / compressed · RGB-D','part'),('H.264 UDP Unicast','RGB 전용 · 5000~5002','part'),('실물 통합','공용 PC USB · camera_mode:=real','ok')]):
    x=40+390*i;s.path([(600,260),(600,282),(x+170,282),(x+170,310)],'service');s.box(x,310,340,85,label,detail,sty)
s.text(600,430,'UDP는 RGB 개발 공유용이며 직접 손 전달의 정밀 Depth 측정을 대신하지 않습니다.',13,C['mute'],halo=False)
s.save('camera.svg')

# Draw the actual configured BASE geometry, not a taught delivery TCP.
config=Path(__file__).resolve().parents[2]/'work_bringup'/'config'
def load_yaml(name):
    return yaml.safe_load((config/name).read_text(encoding='utf-8'))
robot=load_yaml('robot.yaml'); scene=robot['moveit']['scene']; poses=load_yaml('poses.yaml')['poses']; hooks=load_yaml('board.yaml')['hooks']
x0,x1=scene['desk_x_mm']; half=scene['desk_half_width_mm']; mx,my=scene['mat_center_xy_mm']; mw,mh=scene['mat_size_mm']; wx=robot['workspace_mm']['x']; wy=robot['workspace_mm']['y']; desk=scene['desk_z_mm']; front=robot['board']['front_x_mm']; bh=scene['board_height_mm']; bw=2*scene['board_half_width_mm']; cy=scene['board_center_y_mm']; vz=scene['operator_zone_y_mm']; vx,vy,*_=poses['view_assembly']
s=Svg(1200,585,'작업공간 설정 좌표 | BASE XY 및 YZ')
s.text(600,30,'작업공간 설정 좌표 | BASE XY 및 YZ (mm)',22,C['navy'],wt=700,halo=False)
s.text(365,62,'BASE XY 평면도',17,C['navy'],wt=700,halo=False);s.text(965,62,'후크 정면도 (BASE YZ)',17,C['navy'],wt=700,halo=False)
scale=min(630/(x1-x0),340/(2*half)); X=lambda x:55+(x-x0)*scale; Y=lambda y:100+(half-y)*scale

def rect(x,y,w,h,fill,stroke,extra=''):
    s.el.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{fill}" stroke="{stroke}" stroke-width="1.5" {extra}/>')
def dot(x,y,r,fill):s.el.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r}" fill="{fill}"/>')
rect(X(x0),Y(half),(x1-x0)*scale,2*half*scale,'#EDF4F8','#55798D')
rect(X(wx[0]),Y(wy[1]),(wx[1]-wx[0])*scale,(wy[1]-wy[0])*scale,'none','#18877C','stroke-dasharray="7 5"')
rect(X(mx-mw/2),Y(my+mh/2),mw*scale,mh*scale,'#D9F2EC','#18877C')
rect(X(x0),Y(vz),(x1-x0)*scale,52,'#FFF0D9','#E29830')
s.text(X((x0+x1)/2),Y(vz)+31,'작업자 구역 모델',13,C['mute'],halo=False)
dot(X(0),Y(0),18,'#102239');s.text(X(0),Y(0)-26,'BASE (0, 0)',13,C['navy'])
s.line(X(front),Y(half),X(front),Y(-half),'flow',head=False)
s.text(X(front)-4,Y(half)-13,f'판 X={front:g}',13,C['orange'],'end')
s.text(X(mx),Y(my+mh/2)+22,f'매트 {mw:g} × {mh:g}',13,C['green'])
dot(X(vx),Y(vy),5,'#E29830');s.text(X(vx)-7,Y(vy)+19,'조립 촬영 TCP',12,C['navy'],'end')
for key,(x,y,z) in hooks.items():dot(X(x),Y(y),5,'#266FB0');s.text(X(x)-8,Y(y)+4,key,11,C['blue'],'end')
s.text(X(x0),Y(-half)+78,f'X={x0:g}',12,C['mute'],'start',halo=False);s.text(X(x1),Y(-half)+78,f'X={x1:g}',12,C['mute'],'end',halo=False)
s.text(52,Y(half)-9,f'+Y {half:g}',11,C['mute'],'start',halo=False);s.text(52,Y(-half)-7,f'−Y {-half:g}',11,C['mute'],'start',halo=False)
bs=min(365/bw,365/bh); U=lambda y:965-(y-cy)*bs; V=lambda z:105+(desk+bh-z)*bs
rect(U(cy+bw/2),V(desk+bh),bw*bs,bh*bs,'#EDF4F8','#55798D')
for key,(x,y,z) in hooks.items():dot(U(y),V(z),7,'#266FB0');s.text(U(y),V(z)+23,key,12,C['navy']);s.text(U(y),V(z)+41,f'Y {y:g}',11,C['mute'])
s.text(965,V(desk)+23,f'폭 {bw:g} × 높이 {bh:g} / 후크 Z {next(iter(hooks.values()))[2]:g}',13,C['mute'],halo=False)
s.text(965,V(desk)+42,f'판 앞면 X {front:g} / 후크 X {next(iter(hooks.values()))[0]:g}',13,C['mute'],halo=False)
s.text(600,550,'출처: work_bringup/config/robot.yaml · board.yaml · poses.yaml | 실제 도달성 및 안전 영역은 현장 검증 필요',13,C['mute'],halo=False)
s.save('workspace.svg')

print('ok')
