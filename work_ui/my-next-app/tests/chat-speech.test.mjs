// 실행: node tests/chat-speech.test.mjs. 실제 API 없이 동시 전송과 응답 음성을 검증한다.
import assert from 'node:assert/strict';
import ts from 'typescript';
import { readFile } from 'node:fs/promises';

const states = [];
let cleanup;
globalThis.__chatSpeechHooks = {
  useRef: (current) => ({ current }),
  useState: (initial) => {
    const index = states.length;
    states.push(initial);
    return [initial, (value) => { states[index] = typeof value === 'function' ? value(states[index]) : value; }];
  },
  useEffect: (fn) => { cleanup = fn(); },
};
const source = (await readFile(new URL('../app/lib/chat/use-assistant-chat.ts', import.meta.url), 'utf8'))
  .replace(/import .*? from "react";/, 'const { useRef, useState, useEffect } = globalThis.__chatSpeechHooks;')
  .replace(/import .*? from "\.\/protocol";/, 'const MAX_MESSAGE_LENGTH = 4000; const buildChatHistory = (messages, text) => [...messages, {role: "user", content: text}];');
const js = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText;
const { useAssistantChat } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`);
const previousFetch = globalThis.fetch;
const spoken = [];
let stops = 0;
const pending = [];
try {
  const chat = useAssistantChat({ step: 1, title: '대기', stopped: false, completed: false }, {
    stop: () => { stops++; },
    speak: (text) => { assert(states[0].some(message => message.role === 'assistant' && message.content === text)); spoken.push(text); },
  });
  globalThis.fetch = async (_, options) => new Promise(resolve => pending.push({ resolve, body: JSON.parse(options.body) }));
  const first = chat.send('드라이버 가져와');
  const second = chat.send('공구 정리해줘');
  assert.equal(pending.length, 2);
  assert.equal(states[1].length, 2);
  assert.equal(await chat.send('공구 정리해줘'), false);
  assert.equal(pending.length, 2);
  assert.notEqual(pending[0].body.requestId, pending[1].body.requestId);
  assert.equal(pending[0].body.sessionId, pending[1].body.sessionId);
  pending[1].resolve(Response.json({ text: '정리 접수', saved: true }));
  assert.equal(await second, true);
  assert.equal(states[1].length, 1);
  pending[0].resolve(Response.json({ text: '공구 접수', saved: true }));
  assert.equal(await first, true);
  assert.deepEqual(states[0].map(message => message.content), ['드라이버 가져와', '공구 접수', '공구 정리해줘', '정리 접수']);
  assert.deepEqual(spoken, ['정리 접수', '공구 접수']);
  assert.equal(states[1].length, 0);

  const failed = chat.send('실패하는 요청');
  const failedBody = pending.at(-1).body;
  pending.at(-1).resolve(Response.json({ error: '연결 실패' }, { status: 502 }));
  assert.equal(await failed, false);
  const intervening = chat.send('다른 요청');
  pending.at(-1).resolve(Response.json({ text: '다른 응답' }));
  await intervening;
  const retry = chat.send('실패하는 요청');
  assert.equal(pending.at(-1).body.requestId, failedBody.requestId);
  assert.deepEqual(pending.at(-1).body.messages, failedBody.messages);
  pending.at(-1).resolve(Response.json({ text: '재시도 성공' }));
  assert.equal(await retry, true);
  assert.equal(states[0].filter(message => message.content === '실패하는 요청').length, 1);

  const beforeClear = stops;
  chat.clear();
  assert.equal(stops, beforeClear + 1);
  assert.deepEqual(states[0], []);
  const cancelling = chat.send('나중에 오는 응답');
  const beforeCancelSpeech = spoken.length;
  cleanup();
  pending.at(-1).resolve(Response.json({ text: '늦은 응답' }));
  assert.equal(await cancelling, false);
  assert.equal(spoken.length, beforeCancelSpeech);
  console.log('PASS: 동시 전송·역순 응답·대기 목록·동일 요청 차단·실패 재시도 ID 유지·음성 출력·종료 취소');
} finally {
  globalThis.fetch = previousFetch;
  delete globalThis.__chatSpeechHooks;
}
