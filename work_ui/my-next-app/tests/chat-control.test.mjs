// 실행: node tests/chat-control.test.mjs. 실제 DB·관제·로봇에는 연결하지 않는다.
import assert from 'node:assert/strict';
import ts from 'typescript';
import { readFile } from 'node:fs/promises';

const commandsUrl = new URL('../app/lib/control/commands.ts', import.meta.url).href;
const protocolUrl = new URL('../app/lib/chat/protocol.ts', import.meta.url).href;
let sent;
let saved;
let failStorage = false;
let controlResult;
let fallbackCalls = 0;
const order = [];
globalThis.__chatControlTest = {
  dispatchCommand: async (id, command) => {
    order.push('send');
    sent = command;
    return controlResult ?? { accepted: true, reply: 'queued', job_id: 'tidy-test', reason: '' };
  },
  createControlFallback: async (input, command, result) => {
    if (command.command !== 'TEXT' || result.text_result !== 'UNRECOGNIZED' || result.reason !== 'unrecognized_command') return null;
    fallbackCalls++;
    return '일반 대화 답변';
  },
  beginChatRecord: async () => {
    order.push('storage');
    if (failStorage) throw Error('DB unavailable');
    return ({
    dispatch: async (command, send) => send(),
    complete: async (text) => { saved = text; },
    fail: async () => assert.fail('정리 요청 처리 실패'),
  }); },
};
const source = (await readFile(new URL('../app/api/chat/route.ts', import.meta.url), 'utf8'))
  .replace('"../../lib/control/commands"', JSON.stringify(commandsUrl))
  .replace('"../../lib/chat/protocol"', JSON.stringify(protocolUrl))
  .replace(/import \{ dispatchCommand \} from .*?;/, 'const { dispatchCommand } = globalThis.__chatControlTest;')
  .replace(/import \{ createControlFallback \} from .*?;/, 'const { createControlFallback } = globalThis.__chatControlTest;')
  .replace(/import \{ ChatServiceError \} from .*?;/, 'class ChatServiceError extends Error {}')
  .replace(/import \{ beginChatRecord, ChatStorageError \} from .*?;/, 'const { beginChatRecord } = globalThis.__chatControlTest; class ChatStorageError extends Error {}');
const js = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText;
const { POST } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`);
const previousKey = process.env.OPENAI_API_KEY;
try {
  delete process.env.OPENAI_API_KEY;
  const response = await POST(new Request('http://localhost/api/chat', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ messages: [{ role: 'user', content: '공구 정리해줘' }], context: { step: 1, title: '조립', stopped: false, completed: false } }),
  }));
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.deepEqual(sent, { command: 'TIDY', item_id: '', text: '공구 정리해줘' });
  assert.equal(body.control.job_id, 'tidy-test');
  assert.equal(body.text, saved);
  assert.match(body.text, /공구 정리 요청을 접수/);
  for (const text of ['조립 시작해줘', '다 했어', '조립 그만할게', '재개해줘', '네', '아니요', '다음 공구 줘']) {
    const response = await POST(new Request('http://localhost/api/chat', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ messages: [{ role: 'user', content: text }], context: { step: 4, title: '실제 4단계', stopped: false, completed: false } }),
    }));
    assert.equal(response.status, 200);
    assert.deepEqual(sent, { command: 'TEXT', item_id: '', text });
  }
  controlResult = { accepted: false, reply: 'rejected', job_id: '', text_id: 'text-unrecognized', text_result: 'UNRECOGNIZED', reason: 'unrecognized_command' };
  const fallbackResponse = await POST(new Request('http://localhost/api/chat', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ messages: [{ role: 'user', content: '안녕' }], context: { step: 1, title: '조립', stopped: false, completed: false } }),
  }));
  assert.equal(fallbackResponse.status, 200);
  assert.equal((await fallbackResponse.json()).text, '일반 대화 답변');
  assert.equal(saved, '일반 대화 답변');
  assert.equal(fallbackCalls, 1);
  controlResult = undefined;
  failStorage = true;
  order.length = 0;
  const stopResponse = await POST(new Request('http://localhost/api/chat', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ messages: [{ role: 'user', content: '멈춰' }], context: { step: 1, title: '조립', stopped: false, completed: false } }),
  }));
  assert.equal(stopResponse.status, 200);
  assert.equal((await stopResponse.json()).saved, false);
  assert.equal(sent.command, 'STOP');
  assert.deepEqual(order, ['send', 'storage']);
  console.log('PASS: 정리·문장 명령 전달, 손 검출·GPT 생략, DB 장애 전 STOP 전송');
} finally {
  if (previousKey === undefined) delete process.env.OPENAI_API_KEY; else process.env.OPENAI_API_KEY = previousKey;
  delete globalThis.__chatControlTest;
}
