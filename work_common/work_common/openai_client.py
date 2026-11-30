# STATUS: COMMON | 관제 | OpenAI 호출 래퍼
"""OpenAI 호출 래퍼 (work_voice 의 명령 해석, work_assembly 의 사진 판단이 같이 쓴다).
모델·타임아웃은 config/llm.yaml, 키는 환경변수 OPENAI_API_KEY 로만 (.env 는 git 제외).
openai 패키지가 없거나 키가 없으면 ready=False -> 호출하는 쪽이 처리한다 (음성은 키워드, 조립 판단은 통과시키지 않음)."""
import base64
import json
import os

from .config import load_env


class LlmUnavailable(Exception):
    pass


class LlmClient:
    def __init__(self, cfg, enabled=True, timeout_s=None):
        self.cfg = cfg
        self.client = None
        self.env_file = load_env()          # repo 의 .env 자동 로드 (OPENAI_API_KEY)
        if enabled and os.environ.get('OPENAI_API_KEY'):
            try:
                from openai import OpenAI
                # 재시도하면 관제의 대기 시간(control.yaml timeouts_s)을 넘긴다
                self.client = OpenAI(timeout=timeout_s or cfg.get('timeout_s', 5.0), max_retries=0)
            except ImportError:
                self.client = None

    @property
    def ready(self):
        return self.client is not None

    def json(self, system, user, images=(), max_tokens=300):
        """JSON 하나를 돌려받는다. images: [(설명, jpeg bytes)]. 실패하면 LlmUnavailable."""
        content, model = user, self.cfg['model']
        if images:
            model, content = self.cfg.get('vision_model', model), [{'type': 'text', 'text': user}]
            for caption, jpeg in images:
                url = 'data:image/jpeg;base64,' + base64.b64encode(jpeg).decode()
                content += [{'type': 'text', 'text': caption},
                            {'type': 'image_url',
                             'image_url': {'url': url, 'detail': self.cfg.get('image_detail', 'high')}}]
        out = self._chat(system, content, model=model, temperature=0, max_tokens=max_tokens,
                         response_format={'type': 'json_object'})
        try:
            return json.loads(out)
        except ValueError as e:
            raise LlmUnavailable(repr(e)) from e

    def _chat(self, system, content, **options):
        if not self.ready:
            raise LlmUnavailable('OPENAI_API_KEY 없음')
        try:
            r = self.client.chat.completions.create(
                messages=[{'role': 'system', 'content': system}, {'role': 'user', 'content': content}], **options)
            return r.choices[0].message.content.strip()
        except Exception as e:
            raise LlmUnavailable(repr(e)) from e
