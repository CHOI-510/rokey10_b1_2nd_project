// 실행: node tests/chat-history.test.mjs. 실제 DB에 접속하지 않고 조회 계약을 확인한다.
import assert from 'node:assert/strict';
import ts from 'typescript';
import { readFile } from 'node:fs/promises';

const rows = Array.from({ length: 12 }, (_, index) => ({
  _id: `record-${index}`, title: '작업 로봇 llm의 채팅기록',
  createdAt: new Date(Date.UTC(2026, 11, 4, index)), status: 'completed',
  messages: [{ role: 'user', content: `질문 ${index}` }, { role: 'assistant', content: `응답 ${index}` }],
  fingerprint: 'private-value', attemptId: 'internal-value',
}));
let fail = false;
let selected = rows;
globalThis.__historyDatabase = async () => {
  if (fail) throw new Error('mock database error');
  return { collection(name) {
    assert.equal(name, 'chat');
    return { find(filter, options) {
      assert.deepEqual(filter, {});
      assert.deepEqual(Object.keys(options.projection).sort(), ['_id', 'createdAt', 'messages', 'status', 'title']);
      let limit = 0;
      const cursor = {
        sort(order) { assert.deepEqual(order, { createdAt: -1, _id: -1 }); return cursor; },
        limit(count) { assert.equal(count, 10); limit = count; return cursor; },
        maxTimeMS(ms) { assert.equal(ms, 5000); return cursor; },
        async toArray() { return [...selected].sort((a, b) => b.createdAt - a.createdAt).slice(0, limit); },
      };
      return cursor;
    } };
  } };
};
try {
  const source = (await readFile(new URL('../app/lib/chat/chat-history.ts', import.meta.url), 'utf8'))
    .replace('import { getChatDatabase } from "../db/mongodb";', 'const getChatDatabase = globalThis.__historyDatabase;');
  const js = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText;
  const { getRecentChatHistory } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`);
  const records = await getRecentChatHistory();
  assert.equal(records.length, 10);
  assert.equal(records[0].id, 'record-11');
  assert.equal(records[9].id, 'record-2');
  assert.equal(records[0].messages[1].content, '응답 11');
  assert.equal(records[0].createdAt, rows[11].createdAt.toISOString());
  assert.equal('fingerprint' in records[0], false);
  assert.equal('attemptId' in records[0], false);
  selected = [];
  assert.deepEqual(await getRecentChatHistory(), []);
  fail = true;
  await assert.rejects(getRecentChatHistory(), /mock database error/);
  console.log('PASS: 최신 10건·날짜 내림차순·질문/답변·표시 필드 제한·빈 기록·조회 실패');
} finally { delete globalThis.__historyDatabase; }
