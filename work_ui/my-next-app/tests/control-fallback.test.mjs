// 실행: node tests/control-fallback.test.mjs. 실제 LLM이나 관제를 호출하지 않는다.
import assert from 'node:assert/strict';
import ts from 'typescript';
import { readFile } from 'node:fs/promises';

let calls = 0;
globalThis.__fallbackLlm = async (...args) => {
  calls++;
  assert.equal(args.length, 3, '손 검출 정보를 첨부하지 않는다');
  return '일반 질문에 대한 답변';
};
const source = (await readFile(new URL('../app/lib/chat/control-fallback.ts', import.meta.url), 'utf8'))
  .replace('import { ChatServiceError, createChatReply } from "./openai";', 'class ChatServiceError extends Error { constructor(status, message) { super(message); this.status = status; } } const createChatReply = globalThis.__fallbackLlm;');
const js = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText;
const { createControlFallback } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`);
const command = { command: 'TEXT', item_id: '', text: '안녕' };
const input = { messages: [{ role: 'user', content: '안녕' }] };
const signal = new AbortController().signal;
const previousKey = process.env.OPENAI_API_KEY;
try {
  process.env.OPENAI_API_KEY = 'mock-only';
  for (const reason of ['disconnected', 'command_not_allowed', 'robot_not_safe', 'admin_only', 'acknowledgement_unknown', 'parse_failed', 'parse_timeout']) {
    assert.equal(await createControlFallback(input, command, { accepted: false, reason }, signal), null, reason);
  }
  assert.equal(await createControlFallback(input, command, { accepted: true, reason: 'unrecognized_command' }, signal), null);
  assert.equal(await createControlFallback(input, { ...command, command: 'TIDY' }, { accepted: false, reason: 'unrecognized_command' }, signal), null);
  assert.equal(calls, 0);
  assert.equal(await createControlFallback(input, command, { accepted: false, reason: 'unrecognized_command' }, signal), null);
  assert.equal(await createControlFallback(input, command, { accepted: false, text_result: 'REJECTED', reason: 'unrecognized_command' }, signal), null);
  assert.equal(await createControlFallback(input, command, { accepted: false, text_result: 'UNRECOGNIZED', reason: 'unrecognized_command' }, signal), '일반 질문에 대한 답변');
  assert.equal(calls, 1);
  delete process.env.OPENAI_API_KEY;
  await assert.rejects(createControlFallback(input, command, { accepted: false, text_result: 'UNRECOGNIZED', reason: 'unrecognized_command' }, signal), (error) => error.status === 503);
  console.log('PASS: 명령 미인식만 LLM 전환, 거절·오류·접수 미확인은 전환하지 않음');
} finally {
  if (previousKey === undefined) delete process.env.OPENAI_API_KEY; else process.env.OPENAI_API_KEY = previousKey;
  delete globalThis.__fallbackLlm;
}
