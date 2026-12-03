// 실제 OpenAI 호출 없이 서버 관측이 프롬프트에 들어가는지 검증한다.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import ts from 'typescript';

function moduleUrl(path, replacements={}) {
  const source=readFileSync(new URL(path,import.meta.url),'utf8');
  let code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText;
  for(const [name,url] of Object.entries(replacements)) code=code.replaceAll(JSON.stringify(name),JSON.stringify(url));
  return 'data:text/javascript;base64,'+Buffer.from(code).toString('base64');
}
const handsModule=await import(moduleUrl('../app/lib/chat/hands-context.ts'));
const protocolUrl=moduleUrl('../app/lib/chat/protocol.ts');
const openaiModule=await import(moduleUrl('../app/lib/chat/openai.ts',{'./protocol':protocolUrl}));
const sample={available:true,age_s:.2,observation:{decision:'recognized',recognition_state:'recognized',detector_ready:true,
  hands:[{handedness:'Right',gesture:'closed',views:['robot_view']}],cameras:{robot_view:{status:'ok',found:true,hand_count:1}}}};

test('최신 관측과 오래된 관측을 구분한다',()=>{
  assert.equal(handsModule.parseHandsContext(sample).observation.hands[0].gesture,'closed');
  const direct={...sample,observation:{...sample.observation,cameras:{robot_view:{status:'ok',found:true,hand_count:1,transport:'direct_udp'}}}};
  assert.equal(handsModule.parseHandsContext(direct).observation.cameras.robot_view.transport,'direct_udp');
  assert.equal(handsModule.parseHandsContext({...sample,age_s:10}).available,false);
  assert.equal(handsModule.parseHandsContext({available:false,observation:sample.observation}).available,false);
});

test('FastAPI에서 캐시 없이 서버가 직접 관측을 조회한다',async()=>{
  const original=globalThis.fetch;
  try {
    globalThis.fetch=async(url,options)=>{
      assert.match(url,/\/api\/hands$/);
      assert.equal(options.cache,'no-store');
      return Response.json(sample);
    };
    assert.equal((await handsModule.fetchHandsContext(new AbortController().signal)).available,true);
    globalThis.fetch=async()=>{throw new Error('offline');};
    assert.equal((await handsModule.fetchHandsContext(new AbortController().signal)).available,false);
  } finally {globalThis.fetch=original;}
});

test('기존 UI LLM에 손 관측을 별도 데이터로 전달한다',async()=>{
  const original=globalThis.fetch;
  try {
    globalThis.fetch=async(url,options)=>{
      assert.equal(url,'https://api.openai.com/v1/responses');
      const body=JSON.parse(options.body);
      assert.ok(body.instructions.includes('"gesture":"closed"'));
      assert.match(body.instructions,/정지나 그리퍼 개방을 실행했다는 의미는 아닙니다/);
      return Response.json({output:[{type:'message',role:'assistant',content:[{type:'output_text',text:'오른손 주먹이 관측되었습니다.'}]}]});
    };
    const reply=await openaiModule.createChatReply({messages:[{role:'user',content:'손 상태는?'}],context:{step:1,title:'작업',stopped:false,completed:false}},
      'test-key',new AbortController().signal,handsModule.parseHandsContext(sample));
    assert.match(reply,/오른손/);
  } finally {globalThis.fetch=original;}
});
