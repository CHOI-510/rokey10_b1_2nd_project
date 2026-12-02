#!/usr/bin/env python3
"""관제 담당 승인 후 저장소 루트에서 실행. 변경 전 구조가 맞지 않으면 중단."""
import argparse
import ast
from pathlib import Path


def replace_once(s, old, new):
    if s.count(old) != 1:
        raise ValueError(f'expected exactly one match: {old[:100]!r}; inspect latest main manually')
    return s.replace(old,new,1)


def patch_camera(s):
    s=replace_once(s,'    header: object = None         # color 의 header (촬영 시각)',
                   '    header: object = None         # color 의 header (촬영 시각)\n    D: list = None\n    distortion_model: str = ""')
    s=replace_once(s,'        self.K = {}','        self.K = {}\n        self.calibration = {}')
    s=replace_once(s,'lambda m, v=view: self.K.__setitem__(v, list(m.k)))','lambda m, v=view: self._store_camera_info(v, m))')
    s=replace_once(s,'    def _subscribe(self, node, msg_type, topic, store):','''    def _store_camera_info(self, view, msg):
        # _subscribe의 condition lock 안에서 호출. K/D는 같은 CameraInfo에서 취득.
        self.K[view] = list(msg.k)
        self.calibration[view] = (list(msg.d), str(msg.distortion_model))

    def _subscribe(self, node, msg_type, topic, store):''')
    s=replace_once(s,'            K = self.K.get(view)','            K = self.K.get(view)\n            D, distortion_model = self.calibration.get(view, (None, ""))')
    s=replace_once(s,'frame = Frame(color=to_numpy(color), K=K, header=color.header,','frame = Frame(color=to_numpy(color), K=K, header=color.header,\n                          D=D, distortion_model=distortion_model,')
    return s


def patch_node(s):
    s=replace_once(s,'from .board import hook_state','from .hang_v5_service import locate_hang_plane\nfrom .hang_v5_detector import HangDetector\nfrom .board import hook_state')
    s=replace_once(s,"        self.hang_det = Detector(self.get_parameter('hang_model').value, conf)   # <- 팀원 검출기로 바꿔도 됨", "        self.hang_det = HangDetector(self.get_parameter('hang_model').value, conf)\n        self.declare_parameter('hang_geometry_validated', False)")
    a=s.index('    def locate_hang(self, req, res):'); b=s.index('    def capture_image(self, req, res):',a)
    return s[:a]+'''    def locate_hang(self, req, res):
        return locate_hang_plane(self, req, res)

'''+s[b:]


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--approved',action='store_true'); p.add_argument('--check',action='store_true'); a=p.parse_args()
    if not (a.approved or a.check): p.error('use --check first; --approved only after team approval')
    root=Path('work_vision/work_vision'); paths=[root/'cameras.py',root/'vision_node.py']; funcs=[patch_camera,patch_node]
    originals=[f.read_text() for f in paths]; updated=[fn(s) for fn,s in zip(funcs,originals)]
    for f,s in zip(paths,updated): ast.parse(s,filename=str(f))
    if a.check: print('Connection patch matches current files; no changes.'); return
    for f,s in zip(paths,updated): f.write_text(s)
    print('Updated cameras.py and vision_node.py. Review git diff before commit.')

if __name__=='__main__': main()
