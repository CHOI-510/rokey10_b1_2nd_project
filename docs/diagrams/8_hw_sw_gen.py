"""8_hw_sw.svg 를 만든다 (손으로 배치한 계층도). python3 8_hw_sw_gen.py && rsvg-convert -z 1.5 8_hw_sw.svg -o 8_hw_sw.png"""
W, H = 1600, 820
FONT = "Noto Sans CJK KR, sans-serif"
C = {  # (채움, 선, 글자)
    'person': ('#F1EFE8', '#5F5E5A', '#2C2C2A'), 'ctrl': ('#EEEDFE', '#534AB7', '#26215C'),
    'part': ('#E1F5EE', '#0F6E56', '#04342C'), 'web': ('#E6F1FB', '#185FA5', '#042C53'),
    'drv': ('#F4F3EE', '#888780', '#2C2C2A'), 'hw': ('#FFFFFF', '#5F5E5A', '#2C2C2A'),
    'stop': ('#FCEBEB', '#A32D2D', '#501313'), 'fake': ('#FAEEDA', '#BA7517', '#412402'),
}
out = []


def box(x, y, w, h, kind, title, sub='', bold=True, dash=False, rx=8, width=1.3):
    f, s, t = C[kind]
    d = ' stroke-dasharray="5 4"' if dash else ''
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{f}" stroke="{s}" stroke-width="{width}"{d}/>')
    lines = sub.split('\n') if sub else []
    total = 1 + len(lines)
    y0 = y + h / 2 - (total - 1) * 8.5
    out.append(f'<text x="{x + w / 2}" y="{y0 + 5}" text-anchor="middle" font-size="14" '
               f'font-weight="{"700" if bold else "400"}" fill="{t}">{title}</text>')
    for i, ln in enumerate(lines, 1):
        out.append(f'<text x="{x + w / 2}" y="{y0 + 5 + i * 17}" text-anchor="middle" font-size="11.5" fill="{t}">{ln}</text>')


def frame(x, y, w, h, color, label, dash=False, width=1.2, fs=13):
    d = ' stroke-dasharray="6 4"' if dash else ''
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="none" stroke="{color}" stroke-width="{width}"{d}/>')
    out.append(f'<text x="{x + 12}" y="{y + 18}" font-size="{fs}" font-weight="700" fill="{color}">{label}</text>')


def arrow(x1, y1, x2, y2, label='', color='#5F5E5A', dash=False, lx=None, ly=None, anchor='start', both=False):
    d = ' stroke-dasharray="5 4"' if dash else ''
    ms = ' marker-start="url(#a0)"' if both else ''
    out.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="1.3"{d} marker-end="url(#a1)"{ms}/>')
    if label:
        lx = (x1 + x2) / 2 + 6 if lx is None else lx
        ly = (y1 + y2) / 2 + 4 if ly is None else ly
        out.append(f'<text x="{lx}" y="{ly}" font-size="11" fill="#2C2C2A" text-anchor="{anchor}">{label}</text>')


def note(x, y, text, color='#5F5E5A', size=11, anchor='start', weight='400'):
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" text-anchor="{anchor}" font-weight="{weight}">{text}</text>')


# ---------------- 사람 · 단말
frame(20, 14, 1560, 78, '#888780', '사람 · 단말')
box(60, 40, 200, 44, 'person', '관제 담당', '관제 PC 모니터', rx=22)
box(300, 40, 360, 44, 'person', '작업자 브라우저', '태블릿 · PC (같은 LAN)', rx=22)
box(860, 40, 290, 44, 'person', '작업자', '마이크로 말하기 · 스피커로 듣기', rx=22)
box(1200, 40, 360, 44, 'drv', 'OpenAI API (인터넷)', 'whisper-1 · gpt-4o', dash=True)

# ---------------- 관제 PC
frame(20, 110, 1560, 480, '#534AB7', '관제 PC  —  Ubuntu 24.04 · ROS 2 Jazzy · Python 3.12', width=2, fs=15)
note(1568, 128, '로봇 노드 · 카메라는 다른 PC 에 둘 수 있음 (ROS 2 같은 네트워크 · ROS_DOMAIN_ID)', anchor='end')

frame(40, 140, 1300, 100, '#185FA5', '운영 · 화면 계층')
box(60, 166, 200, 62, 'ctrl', '관제 모니터', 'admin_gui (tkinter)\n카메라 미리보기')
box(300, 166, 160, 62, 'web', '작업자 웹', 'Next.js')
box(500, 166, 160, 62, 'web', 'API 서버', 'FastAPI · source=ui 고정\n영상 제공 · 이벤트 저장')
box(700, 166, 190, 62, 'web', 'rosbridge :9090', '+ rosapi\n관제 상태 · 영상 · 명령')
box(1180, 166, 150, 62, 'web', 'MongoDB', 'task_results\nevent_logs')
arrow(460, 197, 498, 197, color='#185FA5')
arrow(660, 197, 698, 197, color='#185FA5', both=True)

frame(40, 252, 1120, 80, '#534AB7', '관제 계층')
box(60, 276, 1080, 48, 'ctrl', 'work_control  —  유일한 허브', '명령 입구 · 스케줄러 · 작업(FETCH / TIDY / STOW / INSPECT) · 조립 단계 · 시작 점검 · 정지·재개 · heartbeat', width=2)

frame(40, 344, 1300, 120, '#0F6E56', '기능 계층 (파트 노드)')
note(230, 362, '— mode:=fake 면 work_fake 가 vision · robot · assembly 를 대신', '#854F0B')
box(60, 372, 200, 84, 'part', 'work_voice', '문장 명령 해석\n키워드 · 선택 LLM\nROS 안내 로그')
box(300, 372, 300, 84, 'part', 'work_vision', 'YOLO (ultralytics) 검출\nPCA 파지점 · 후크 ROI\n호모그래피 · 핸드아이')
box(650, 372, 310, 84, 'part', 'work_robot', 'MoveTo · PickPlace · HandOff\n관제 신호 감시 · 안전 상태\nDsrMotion (로봇 담당 코드)')
box(1000, 372, 150, 84, 'part', 'work_assembly', '조립 사진 판단\n기본 SmolVLM2')
box(1180, 372, 150, 84, 'part', 'work_database', '결과 · 로그 저장\n(→ MongoDB)')

frame(40, 476, 1300, 100, '#888780', '드라이버 계층 (외부 패키지)')
box(60, 502, 200, 62, 'drv', '오디오', '마이크 입력 · 스피커 출력')
box(300, 502, 300, 62, 'drv', 'cobot_camera', 'RealSense SDK · V4L2\n(udp 모드: udp_camera 가 수신)')
box(650, 502, 140, 62, 'drv', 'RG2 제어', 'Modbus TCP\n(DsrMotion 안)')
box(810, 502, 150, 62, 'drv', '두산 드라이버 · MoveIt', 'robot.launch · /dsr01\nmove_group (계획 전용)')
box(1000, 502, 330, 62, 'drv', 'HTTPS 클라이언트', 'OpenAI (웹 음성·대화, 선택 모델)', dash=True)

frame(1360, 140, 200, 436, '#888780', '손 검출 · 공통 계층', dash=True)
box(1375, 170, 170, 120, 'drv', 'work_interfaces', 'msg · srv · action\n모든 노드의 계약')
box(1375, 302, 170, 55, 'part', 'work_hand', '손 XY · 마스크')
box(1375, 364, 170, 58, 'drv', 'work_common', '설정 · 이름 · QoS')
box(1375, 434, 170, 128, 'drv', 'work_bringup', 'launch (fake / real)\nbringup · moveit\nconfig yaml\n(포즈 · 공구 · 레시피)')

# 관제 PC 안 화살표
arrow(160, 228, 160, 274, 'ROS 2 (DDS)', lx=168)
arrow(795, 228, 795, 274, 'ROS 2', lx=803)
for cx in (160, 450, 805, 1075):
    arrow(cx, 324, cx, 370)
arrow(1140, 304, 1200, 370)
arrow(1255, 372, 1255, 230, 'insert', lx=1262, ly=300)
for cx in (160, 450, 870):
    arrow(cx, 456, cx, 500)
arrow(720, 456, 720, 500)
arrow(1075, 456, 1075, 500)
out.append('<polyline points="1330,533 1349,533 1349,100 1400,100 1400,86" fill="none" stroke="#888780" stroke-width="1.3" stroke-dasharray="5 4" marker-end="url(#a1)"/>')
note(1343, 300, 'HTTPS', anchor='end')

# 사람 → 화면
arrow(160, 84, 160, 164)
arrow(380, 84, 380, 164, 'HTTP (LAN)', color='#185FA5', lx=388, ly=158)

# ---------------- 하드웨어
frame(20, 610, 1560, 195, '#2C2C2A', '하드웨어', width=2, fs=15)
box(60, 720, 200, 70, 'hw', '마이크 · 스피커', 'USB · 오디오')
box(290, 720, 150, 70, 'hw', 'RealSense D435i', '손목 장착\ncolor + aligned depth')
box(455, 720, 120, 70, 'hw', '웹캠 1', '작업대 위\ntop_view')
box(590, 720, 120, 70, 'hw', '웹캠 2', '타공판 옆\nside_view')
box(740, 720, 170, 70, 'hw', 'OnRobot RG2', '+ Compute Box\n로봇 플랜지 장착')
box(930, 720, 190, 70, 'hw', 'Doosan M0609', '+ 컨트롤러')
box(1150, 720, 170, 70, 'stop', '티치 펜던트', '비상정지 버튼\n→ RobotState.safety')
box(1350, 720, 200, 70, 'stop', '물리 비상정지', '소프트웨어 STOP 으로\n대신하지 않는다')
arrow(1150, 755, 1122, 755, color='#A32D2D')
out.append('<path d="M 1450 720 C 1450 690, 1100 690, 1060 718" fill="none" stroke="#A32D2D" stroke-width="1.3" marker-end="url(#a2)"/>')
out.append('<line x1="910" y1="755" x2="930" y2="755" stroke="#5F5E5A" stroke-width="1.3" stroke-dasharray="3 3"/>')

# 드라이버 → 하드웨어
arrow(160, 564, 160, 718, 'USB · 오디오', lx=168, ly=660)
arrow(360, 564, 360, 718, 'USB 3', lx=352, ly=660, anchor='end')
arrow(450, 564, 515, 718, 'USB', lx=490, ly=660)
arrow(540, 564, 650, 718, 'USB', lx=605, ly=660)
note(110, 628, 'camera_mode: real = 이 PC 에 직접 · udp = 카메라 PC → UDP 5000~5002 · topic = 다른 PC 의 ROS 토픽', '#5F5E5A', size=10.5, anchor='start')
arrow(720, 564, 825, 718, 'Ethernet · Modbus TCP 502', lx=780, ly=690)
arrow(885, 564, 1025, 718, 'Ethernet (LAN)', lx=965, ly=640)

defs = ('<defs>'
        '<marker id="a1" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M0,0 L10,5 L0,10 z" fill="#5F5E5A"/></marker>'
        '<marker id="a0" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M0,0 L10,5 L0,10 z" fill="#185FA5"/></marker>'
        '<marker id="a2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M0,0 L10,5 L0,10 z" fill="#A32D2D"/></marker></defs>')
svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">'
       f'<rect width="100%" height="100%" fill="white"/>{defs}' + ''.join(out) + '</svg>')
open('8_hw_sw.svg', 'w', encoding='utf-8').write(svg)
