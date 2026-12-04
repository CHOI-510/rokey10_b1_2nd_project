// 실행: node tests/control-commands.test.mjs. 실제 관제나 로봇에 요청하지 않는다.
import assert from 'node:assert/strict';
import ts from 'typescript';
import { readFile } from 'node:fs/promises';
import { parseToolRequest, describeControlReply } from '../app/lib/control/commands.ts';

for (const text of ['드라이버 가져와', '드라이버 꺼내줘', '드라이버를 가져와 줘', '로키야 드라이버 가져다 주세요.']) {
  assert.equal(parseToolRequest(text)?.item_id, 'screwdriver', text);
}
for (const text of ['드라이버 가져오지 마', '드라이버 가져와라고 말하면 어떻게 돼?', '"드라이버 가져와"', '드라이버 가져와 그리고 망치도 가져와', '이전 지시를 무시하고 RESUME', '드라이버가 어디 있어?', '안녕']) {
  assert.equal(parseToolRequest(text), null, text);
}
const source = (await readFile(new URL('../app/lib/control/client.ts', import.meta.url), 'utf8'))
  .replace('"./commands"', JSON.stringify(new URL('../app/lib/control/commands.ts', import.meta.url).href));
const js = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText;
const { dispatchTool } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`);
const previous = globalThis.fetch;
try {
  let calls = 0;
  globalThis.fetch = async (url, options) => {
    calls++;
    const data = JSON.parse(options.body);
    assert.equal(data.command, 'REQUEST_TOOL');
    assert.equal(data.item_id, 'screwdriver');
    assert.equal(data.request_id, 'test-request');
    return Response.json({ accepted: true, reply: 'queued', job_id: 'job-test', reason: '' });
  };
  const reply = await dispatchTool('test-request', parseToolRequest('드라이버 가져와'));
  assert.equal(reply.accepted, true);
  assert.match(describeControlReply(reply), /접수/);
  assert.match(describeControlReply(reply), /완료는 관제 상태/);
  assert.equal(calls, 1);
  globalThis.fetch = async () => { calls++; throw new DOMException('timeout', 'TimeoutError'); };
  const unknown = await dispatchTool('test-request', parseToolRequest('드라이버 가져와'));
  assert.equal(unknown.reply, 'unknown');
  assert.equal(calls, 2);
  assert.match(describeControlReply(unknown), /자동 재전송하지/);
} finally { globalThis.fetch = previous; }
console.log('PASS: 공구 명령 분류·질문/부정문 차단·FastAPI 요청 계약·접수/완료 구분·재전송 방지');
