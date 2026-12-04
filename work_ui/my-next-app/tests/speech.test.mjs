// 실행: node tests/speech.test.mjs. 브라우저 음성 엔진을 대체해 검증한다.
import assert from 'node:assert/strict';
import ts from 'typescript';
import { readFile } from 'node:fs/promises';

const states = [];
let cleanup;
globalThis.__speechHooks = {
  useRef: (current) => ({ current }),
  useState: (initial) => {
    const index = states.length;
    states.push(initial);
    return [initial, (value) => { states[index] = typeof value === 'function' ? value(states[index]) : value; }];
  },
  useCallback: (fn) => fn,
  useEffect: (fn) => { cleanup = fn(); },
};
const source = (await readFile(new URL('../app/lib/voice/use-response-speech.ts', import.meta.url), 'utf8'))
  .replace(/import .*? from "react";/, 'const { useRef, useState, useCallback, useEffect } = globalThis.__speechHooks;');
const js = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText;
const { useResponseSpeech: createSpeechHarness } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`);
const saved = { window: globalThis.window, utterance: globalThis.SpeechSynthesisUtterance, fetch: globalThis.fetch, setTimeout: globalThis.setTimeout, clearTimeout: globalThis.clearTimeout };
const english = { lang: 'en-US', name: 'English', default: true };
const korean = { lang: 'ko-KR', name: '한국어', default: false };
let voices = [english, korean];
const utterances = [];
const listeners = new Set();
const timers = new Map();
let timerId = 0;
let cancellations = 0;
let outputPlaying = false;
const synthesis = {
  getVoices: () => voices,
  speak: (utterance) => utterances.push(utterance),
  cancel: () => { cancellations++; },
  addEventListener: (_, callback) => listeners.add(callback),
  removeEventListener: (_, callback) => listeners.delete(callback),
};
try {
  globalThis.window = { speechSynthesis: synthesis };
  globalThis.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
  globalThis.fetch = () => assert.fail('브라우저 TTS는 서버 API를 호출하면 안 된다.');
  globalThis.setTimeout = (callback) => { const id = ++timerId; timers.set(id, callback); return id; };
  globalThis.clearTimeout = (id) => timers.delete(id);
  const speech = createSpeechHarness((value) => { outputPlaying = value; });
  speech.speak('드라이버를 가져다드릴게요.');
  assert.equal(utterances.length, 1);
  assert.equal(utterances[0].text, '드라이버를 가져다드릴게요.');
  assert.equal(utterances[0].voice, korean);
  assert.equal(utterances[0].lang, 'ko-KR');
  utterances[0].onstart();
  assert.equal(outputPlaying, true);
  assert.equal(states[1], true);
  assert.equal(timers.size, 0);
  utterances[0].onend();
  assert.equal(outputPlaying, false);
  assert.equal(states[1], false);

  speech.speak('이전 답변');
  const stale = utterances.at(-1).onend;
  speech.speak('새 답변');
  const count = utterances.length;
  stale();
  assert.equal(utterances.length, count);
  assert.ok(cancellations > 0);
  utterances.at(-1).onerror({ error: 'not-allowed' });
  assert.match(states[2], /자동 음성 출력을 차단/);
  assert.equal(outputPlaying, false);
  assert.equal(timers.size, 0);

  speech.speak('한국어 안내 '.repeat(100));
  let chunks = 0;
  while (states[0] || states[1]) {
    const utterance = utterances.at(-1);
    assert.ok(utterance.text.length <= 160);
    utterance.onstart();
    utterance.onend();
    chunks++;
    assert.ok(chunks < 20);
  }
  assert.ok(chunks > 1);

  voices = [];
  speech.speak('목록 로딩 후 재생');
  assert.equal(listeners.size, 1);
  voices = [korean];
  for (const callback of [...listeners]) callback();
  assert.equal(listeners.size, 0);
  assert.equal(utterances.at(-1).text, '목록 로딩 후 재생');
  speech.stop();
  assert.equal(timers.size, 0);

  voices = [];
  speech.speak('취소할 대기 요청');
  speech.stop();
  assert.equal(listeners.size, 0);
  assert.equal(timers.size, 0);
  speech.speak('목록 로딩 시간 초과');
  [...timers.values()][0]();
  assert.match(states[2], /한국어 음성을 찾지/);
  assert.equal(timers.size, 0);

  voices = [english];
  const beforeMissing = utterances.length;
  speech.speak('한국어 엔진 없음');
  assert.equal(utterances.length, beforeMissing);
  assert.match(states[2], /한국어 음성을 찾지/);

  voices = [korean];
  speech.speak('재생 시작 시간 초과');
  [...timers.values()][0]();
  assert.match(states[2], /시작하지 못/);
  assert.equal(outputPlaying, false);
  speech.speak('화면을 떠날 때 취소');
  utterances.at(-1).onstart();
  cleanup();
  assert.equal(outputPlaying, false);
  assert.equal(utterances.at(-1).onend, null);
  assert.equal(timers.size, 0);

  globalThis.window = {};
  speech.speak('지원하지 않는 브라우저');
  assert.match(states[2], /지원하지/);
  console.log('PASS: 한국어 선택, 서버 호출 없음, 긴 답변 분할, 마이크 차단·해제, 취소, 음성 목록 지연·누락, 재생 오류·시간 초과, 화면 종료');
} finally {
  if (saved.window === undefined) delete globalThis.window;
  else globalThis.window = saved.window;
  if (saved.utterance === undefined) delete globalThis.SpeechSynthesisUtterance;
  else globalThis.SpeechSynthesisUtterance = saved.utterance;
  globalThis.fetch = saved.fetch;
  globalThis.setTimeout = saved.setTimeout;
  globalThis.clearTimeout = saved.clearTimeout;
  delete globalThis.__speechHooks;
}
