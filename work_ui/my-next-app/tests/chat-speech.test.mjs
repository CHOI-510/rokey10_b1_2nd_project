// 실행: node tests/chat-speech.test.mjs. 응답 표시와 자동 발화의 연결을 확인한다.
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
    return [initial, (value) => { states[index] = value; }];
  },
  useEffect: (fn) => { cleanup = fn(); },
};
const source = (await readFile(new URL('../app/lib/chat/use-assistant-chat.ts', import.meta.url), 'utf8'))
  .replace(/import .*? from "react";/, 'const { useRef, useState, useEffect } = globalThis.__chatSpeechHooks;')
  .replace(/import .*? from "\.\/protocol";/, 'const MAX_MESSAGE_LENGTH = 4000; const buildChatHistory = (messages, text) => [...messages, {role: "user", content: text}];');
const js = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText;
const { useAssistantChat: createChatHarness } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`);
const previousFetch = globalThis.fetch;
const previousConsoleError = console.error;
let stops = 0;
const spoken = [];
const reply = '안녕하세요. 드라이버를 가져다드릴게요.';
try {
  const chat = createChatHarness({ step: 1, title: '대기', stopped: false, completed: false }, {
    stop: () => { stops++; },
    speak: (text) => {
      // 말하기를 시작할 때 화면에 추가한 답변과 한 글자도 다르지 않아야 한다.
      assert.equal(states[0].at(-1).role, 'assistant');
      assert.equal(states[0].at(-1).content, text);
      spoken.push(text);
    },
  });
  let complete;
  globalThis.fetch = async () => new Promise((resolve) => { complete = resolve; });
  const sending = chat.send('안녕');
  assert.equal(stops, 1);
  assert.deepEqual(spoken, []);
  assert.equal(await chat.send('중복 요청'), false);
  complete(Response.json({ text: reply }));
  assert.equal(await sending, true);
  assert.deepEqual(spoken, [reply]);
  globalThis.fetch = async () => Response.json({ text: reply });
  assert.equal(await chat.send('다시 대답해줘'), true);
  assert.deepEqual(spoken, [reply, reply]);
  globalThis.fetch = async () => Response.json({ error: '연결 실패' }, { status: 502 });
  assert.equal(await chat.send('실패하는 요청'), false);
  globalThis.fetch = async () => Response.json({ text: '' });
  assert.equal(await chat.send('빈 응답'), false);
  assert.equal(spoken.length, 2);
  const stopsBeforeClear = stops;
  chat.clear();
  assert.equal(stops, stopsBeforeClear + 1);
  assert.deepEqual(states[0], []);

  // 페이지를 떠난 뒤 도착한 응답은 화면에도 음성에도 출력하지 않는다.
  globalThis.fetch = async () => new Promise((resolve) => { complete = resolve; });
  const cancelled = chat.send('취소될 요청');
  cleanup();
  complete(Response.json({ text: '뒤늦은 답변' }));
  assert.equal(await cancelled, false);
  assert.equal(spoken.length, 2);
  console.log('PASS: 답변 표시 즉시 같은 내용 자동 발화, 같은 답변 재수신, 중복 요청·오류·취소 제외, 대화 삭제 시 발화 중지');
} finally {
  globalThis.fetch = previousFetch;
  console.error = previousConsoleError;
  delete globalThis.__chatSpeechHooks;
}
