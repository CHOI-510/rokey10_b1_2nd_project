# STATUS: COMMON | 관제 | yaml 로더
"""config yaml 로더. 기본 위치는 work_bringup/share/config, 노드 파라미터 config_dir 로 덮어쓴다."""
import os
import re

import yaml

FILES = ('tools', 'board', 'poses', 'cameras', 'recipe', 'control', 'voice', 'llm', 'robot')


def compact(text):
    """비교용: 띄어쓰기·문장부호를 뺀 소문자."""
    return re.sub(r'\W', '', text or '').lower()


def default_config_dir():
    try:
        from ament_index_python.packages import get_package_share_directory
        return os.path.join(get_package_share_directory('work_bringup'), 'config')
    except Exception:  # 빌드 전 단독 테스트
        here = os.path.dirname(os.path.abspath(__file__))
        return os.path.normpath(os.path.join(here, '..', '..', 'work_bringup', 'config'))


def load_env(config_dir=''):
    """.env 를 찾아 환경변수로 등록 (이미 있는 값은 덮어쓰지 않음). 찾은 경로 반환.
    찾는 순서: $WORK_ENV_FILE -> 설정 파일의 실제 위치 기준 repo 루트 -> 설정 폴더 기준 -> ~/cobot2_ws/src/work_project/.env
    colcon --symlink-install 은 파일마다 링크를 만들므로, 폴더가 아니라 파일(llm.yaml)의 실제 위치를 따라가야 src 가 나온다."""
    cdir = config_dir or default_config_dir()
    real = os.path.dirname(os.path.realpath(os.path.join(cdir, 'llm.yaml')))
    candidates = [os.environ.get('WORK_ENV_FILE', ''),
                  os.path.join(real, '..', '..', '.env'),
                  os.path.join(os.path.realpath(cdir), '..', '..', '.env'),
                  os.path.expanduser('~/cobot2_ws/src/work_project/.env')]
    for path in candidates:
        if path and os.path.isfile(path):
            with open(path, encoding='utf-8') as f:
                for line in f:
                    line = line.strip().replace('\r', '')
                    if not line or line.startswith('#') or '=' not in line:
                        continue
                    key, val = line.split('=', 1)
                    key = key.replace('export ', '').strip()
                    os.environ.setdefault(key, val.strip().strip('"').strip("'"))
            return os.path.normpath(path)
    return ''


class Config:
    def __init__(self, config_dir=''):
        self.dir = config_dir if config_dir not in ('', 'default', None) else default_config_dir()
        self._cache = {}

    def load(self, name):
        if name not in self._cache:
            path = os.path.join(self.dir, f'{name}.yaml')
            with open(path, encoding='utf-8') as f:
                self._cache[name] = yaml.safe_load(f) or {}
        return self._cache[name]

    # 자주 쓰는 단축
    @property
    def tools(self):
        return self.load('tools')['tools']

    @property
    def hooks(self):
        """후크 이름 목록 (H01~, board.yaml 순서)."""
        return list(self.load('board')['hooks'] or [])

    def hook_pos(self, hook_id):
        """board.yaml 후크 고정 위치 [x, y, z] (base, mm). 없으면 None."""
        hooks = self.load('board')['hooks'] or {}
        pos = hooks.get(hook_id) if isinstance(hooks, dict) else None
        return [float(v) for v in pos] if pos else None

    @property
    def poses(self):
        return self.load('poses')['poses']

    @property
    def cameras(self):
        return self.load('cameras')['cameras']

    @property
    def recipe(self):
        return self.load('recipe')

    @property
    def control(self):
        return self.load('control')

    def grip(self, tool_id):
        """robot.yaml grip.<공구> -> {command_mm, width_mm, force_n} (없으면 빈 dict)"""
        return dict((self.load('robot').get('grip') or {}).get(tool_id) or {})

    def vision_tool(self, tool_id):
        """tools.yaml 공용 값 + cameras.yaml tools.<공구> (비전 전용 값)"""
        own = (self.load('cameras').get('tools') or {}).get(tool_id) or {}
        return {**self.tools.get(tool_id, {}), **own}

    def tray_areas(self):
        """트레이 칸 영역 (base, mm) = poses.yaml 놓는 자세 x, y +- cameras.yaml tray_half_mm.
        위치를 한 곳(poses.yaml)에만 적기 위해 계산한다. tray_half_mm 이 없으면 None, 자세가 없는 칸은 뺀다."""
        half = self.load('cameras').get('tray_half_mm')
        if half is None:
            return None
        out = []
        for t in self.control['fetch'].get('trays') or []:
            p = self.poses.get(t)
            if p:
                out.append({'id': t, 'x': [p[0] - half, p[0] + half], 'y': [p[1] - half, p[1] + half]})
        return out

    def is_wrist(self, view):
        """손목 카메라는 좌표 계산에 촬영 자세가 필요하다."""
        return self.cameras[view].get('mount') == 'wrist'

    def is_stop(self, text):
        """정지 말은 해석(LLM)을 기다리지 않고 바로 처리한다. 헷갈리면 멈추는 쪽이 안전하다.
        '조립 그만' 처럼 조립 종료 말 안의 '그만' 은 빼고 본다. 다른 정지 말이 같이 있으면 정지다 ("잠깐, 조립 그만")."""
        keywords, t = self.load('voice')['keywords'], compact(text)
        for k in keywords.get('END_ASSEMBLY') or []:
            t = t.replace(compact(k), '|')
        return any(compact(k) in t for k in keywords['STOP'])

    def tool_name(self, tool_id):
        t = self.tools.get(tool_id, {})
        names = t.get('names_ko') or [tool_id]
        return names[0]

    def tool_by_word(self, word):
        """'드라이버', '십자 드라이버' -> 'screwdriver'. 띄어쓰기·대소문자는 무시한다 (kw_parse 와 같은 비교)."""
        word = compact(word)
        if not word:
            return ''
        for tid, t in self.tools.items():
            if word == compact(tid) or word in [compact(n) for n in t.get('names_ko', [])]:
                return tid
        return ''
