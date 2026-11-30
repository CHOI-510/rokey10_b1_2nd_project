from work_common.openai_client import LlmClient


def test_photos_are_sent_in_order():
    c, sent = LlmClient.__new__(LlmClient), {}
    c.cfg = {'model': 'text', 'vision_model': 'vision', 'image_detail': 'high'}
    c._chat = lambda system, content, **kw: (sent.update(content=content, **kw), '{"a": 1}')[1]
    assert c.json('s', 'u', [('참고', b'1'), ('검사', b'2')]) == {'a': 1}
    assert sent['model'] == 'vision' and [x['type'] for x in sent['content']] == ['text', 'text', 'image_url'] + ['text', 'image_url']
    assert sent['content'][3]['text'] == '검사' and sent['content'][4]['image_url']['detail'] == 'high'
    c.json('s', 'u')
    assert sent['content'] == 'u' and sent['model'] == 'text'
