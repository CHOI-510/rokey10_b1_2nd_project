import pytest

pytest.importorskip('rclpy')
from types import SimpleNamespace as NS  # noqa: E402

from work_voice.parser import LLM_COMMANDS  # noqa: E402
from work_voice.tts_node import Speaker, TtsNode  # noqa: E402
from work_voice.voice_node import VoiceNode, listen  # noqa: E402


def test_connected_mic_and_speaker_follow_contract():
    assert callable(listen) and callable(Speaker.say)


def test_llm_cannot_choose_control_only_commands():
    assert not {'TEXT', 'YES', 'NO', 'CONFIRM_STEP'} & set(LLM_COMMANDS)


def test_errors_in_part_code_do_not_stop_nodes(monkeypatch):
    def broken(*_):
        raise RuntimeError('boom')
    events = []
    node = NS(event=lambda *a, **k: events.append(a), speaker=NS(say=broken))
    TtsNode.on_announce(node, NS(data='안녕'))
    monkeypatch.setattr('work_voice.voice_node.listen', broken)
    VoiceNode._mic(node)
    assert len(events) == 2
