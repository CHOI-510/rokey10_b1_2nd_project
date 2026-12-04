// Run: node tests/chat-store.test.mjs. No real DB, API key, or network needed.
import assert from 'node:assert/strict';
import ts from 'typescript';
import { readFile } from 'node:fs/promises';

let document;
let failConnection = false;
let failUpdate = false;
const collection = {
  async findOneAndUpdate(filter, update) {
    document ??= { _id: filter._id, ...update.$setOnInsert };
    return structuredClone(document);
  },
  async findOne() { return structuredClone(document); },
  async updateOne(filter, update) {
    if (failUpdate) throw Error('mock database failure');
    if (filter.robotCommand && document.robotCommand) return { modifiedCount: 0 };
    if (filter.$or) {
      if (!['queued', 'failed'].includes(document.status) && !(document.leaseUntil <= new Date())) return { modifiedCount: 0 };
    } else if (document.attemptId !== filter.attemptId || (filter.status !== undefined && document.status !== filter.status)) return { matchedCount: 0 };
    Object.assign(document, update.$set);
    for (const key of Object.keys(update.$unset ?? {})) delete document[key];
    return { modifiedCount: 1, matchedCount: 1 };
  },
};
globalThis.__chatTestDatabase = async () => {
  if (failConnection) throw Error('mock connection failure');
  return { collection(name) { assert.equal(name, 'chat'); return collection; } };
};
const source = (await readFile(new URL('../app/lib/chat/chat-store.ts', import.meta.url), 'utf8'))
  .replace('"../control/commands"', JSON.stringify(new URL('../app/lib/control/commands.ts', import.meta.url).href))
  .replace('import { getChatDatabase, MongoConfigurationError } from "../db/mongodb";', 'const getChatDatabase = globalThis.__chatTestDatabase; class MongoConfigurationError extends Error {}');
const js = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText;
const { beginChatRecord } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`);
const previousUri = process.env.MONGODB_URI;
const previousName = process.env.MONGODB_DB_NAME;
const input = { messages: [{ role: 'user', content: '드라이버 줘' }], context: { step: 2, title: '볼트 체결', stopped: false, completed: false } };
try {
  delete process.env.MONGODB_URI;
  delete process.env.MONGODB_DB_NAME;
  await assert.rejects(beginChatRecord('request', 'session', input), e => e.status === 503);
  process.env.MONGODB_URI = 'mock-only';
  process.env.MONGODB_DB_NAME = 'mock-only';
  let operation = await beginChatRecord('request', 'session', input);
  assert.equal(document.status, 'pending');
  assert.equal(document.title, '작업 로봇 llm의 채팅기록');
  assert.equal(document.context.step, '볼트 체결');
  assert.equal(document.context.stepNumber, 2);
  assert.equal('title' in document.context, false);
  assert.deepEqual(document.messages, input.messages);
  await assert.rejects(beginChatRecord('request', 'session', input), e => e.status === 409);
  await operation.complete('드라이버를 요청하셨군요.');
  assert.equal(document.status, 'completed');
  assert.equal(document.messages.length, 2);
  assert.equal((await beginChatRecord('request', 'session', input)).text, '드라이버를 요청하셨군요.');
  await assert.rejects(beginChatRecord('request', 'session', { ...input, messages: [{ role: 'user', content: '다른 질문' }] }), e => e.status === 409);
  document = undefined;
  operation = await beginChatRecord('failed-request', 'session', input);
  await operation.fail(502);
  assert.equal(document.status, 'failed');
  assert.equal(document.errorStatus, 502);
  operation = await beginChatRecord('failed-request', 'session', input);
  await operation.complete('재시도 응답');
  assert.equal(document.messages.length, 2);
  assert.equal(document.errorStatus, undefined);
  document = undefined;
  operation = await beginChatRecord('control-request', 'session', input);
  let sends = 0;
  const command = { command: 'REQUEST_TOOL', item_id: 'screwdriver', text: '드라이버 가져와' };
  const dispatch = async () => { sends++; return { accepted: true, reply: 'queued', job_id: 'job-1', reason: '' }; };
  assert.equal((await operation.dispatch(command, dispatch)).accepted, true);
  await operation.dispatch(command, dispatch);
  assert.equal(sends, 1);
  assert.equal(document.model, 'control');
  assert.equal(document.robotCommand.state, 'resolved');
  // 응답 기록 전 비정상 종료 상태에서도 같은 동작을 재전송하지 않는다.
  document.robotCommand = { command, state: 'dispatching' };
  assert.equal((await operation.dispatch(command, dispatch)).reply, 'unknown');
  assert.equal(sends, 1);
  document = undefined;
  operation = await beginChatRecord('write-failure', 'session', input);
  failUpdate = true;
  await assert.rejects(operation.complete('응답'), e => e.status === 503);
  failUpdate = false;
  failConnection = true;
  await assert.rejects(beginChatRecord('offline', 'session', input), e => e.status === 503);
  console.log('PASS: 미설정·질문 선저장·처리중 중복·응답 저장·재전송 캐시·요청충돌·실패 기록·재시도·DB 장애');
} finally {
  if (previousUri === undefined) delete process.env.MONGODB_URI; else process.env.MONGODB_URI = previousUri;
  if (previousName === undefined) delete process.env.MONGODB_DB_NAME; else process.env.MONGODB_DB_NAME = previousName;
  delete globalThis.__chatTestDatabase;
}
