"""FastAPI에서 수행하는 비동기 한국어 음성 출력. 관제 통신과는 분리한다."""
from concurrent.futures import ThreadPoolExecutor
import shutil
import subprocess


class LocalSpeaker:
    def __init__(self, logger, enabled=True):
        self.logger = logger
        self.command = None
        self.executor = None
        self.future = None
        if not enabled:
            return
        if shutil.which('espeak-ng'):
            self.command = ['espeak-ng', '-v', 'ko']
        elif shutil.which('spd-say'):
            self.command = ['spd-say', '-l', 'ko', '-w']
        else:
            logger.warning('로컬 음성 엔진 없음: espeak-ng 또는 한국어 음성을 지원하는 speech-dispatcher를 설치하세요. 안내 토픽은 계속 발행합니다.')
        if self.command:
            self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='hands_speech')

    def say(self, text):
        if self.executor is None or (self.future is not None and not self.future.done()):
            return
        self.future = self.executor.submit(self._speak, text)

    def _speak(self, text):
        try:
            result = subprocess.run([*self.command, text], capture_output=True, text=True, timeout=15, check=False)
            if result.returncode:
                self.logger.warning(f'손 인식 음성 재생 실패: {result.stderr.strip()}')
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.logger.warning(f'손 인식 음성 재생 실패: {exc}')

    def close(self):
        if self.executor is not None:
            self.executor.shutdown(wait=False, cancel_futures=True)
