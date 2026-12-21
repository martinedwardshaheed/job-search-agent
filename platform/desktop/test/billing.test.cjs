// P11 API billing against a loopback fake of the Claude API: opt-in key, free check, capped paid diagnostic, metering.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const esbuild=require('esbuild');
const {fakeAnthropic,KEY}=require('./fake-anthropic.cjs');
const build=fs.mkdtempSync(path.join(os.tmpdir(),'desk-billing-build-'));
for(const name of ['billing','prices','gmail'])esbuild.buildSync({entryPoints:[path.resolve(__dirname,`../src/${name}.ts`)],outfile:path.join(build,`${name}.cjs`),bundle:true,platform:'node',format:'cjs',logLevel:'silent'});
const {ApiBilling}=require(path.join(build,'billing.cjs'));
const {estimate,PRICES,PRICE_SOURCE,PRICES_RETRIEVED}=require(path.join(build,'prices.cjs'));
const {MemoryVault}=require(path.join(build,'gmail.cjs'));
process.on('exit',()=>fs.rmSync(build,{recursive:true,force:true}));

async function setup(mode){
 const f=await fakeAnthropic(mode),vault=new MemoryVault(),rows=[];let spent=0;
 const b=new ApiBilling({vault,baseURL:f.base,record:e=>{rows.push(e);spent+=e.usd??0},month:()=>({usd:spent,unpriced:rows.filter(r=>r.usd===null).length}),recent:()=>rows,});
 return {f,b,vault,rows,spend:v=>{spent=v}};
}
const messages=f=>f.calls.filter(c=>c.path==='/v1/messages');

test('the key is kept in the vault and never returned; check is free; no paid call without a cap',async()=>{
 const t=await setup();
 try{
  assert.equal(t.b.snapshot().status,'none');
  for(const bad of ['sk-live-123','sk-ant-short','sk-ant-'+'x'.repeat(20)+' rm',''])await assert.rejects(t.b.act('save',bad),/API_KEY_FORMAT/);
  const s=await t.b.act('save',KEY);
  assert.equal(s.status,'saved');assert.equal(s.keyHint,'…WXYZ');
  assert.equal(JSON.stringify(s).includes(KEY),false,'the key came back');
  assert.equal(JSON.parse(t.vault.get()).key,KEY);
  const c=await t.b.act('check');
  assert.equal(c.status,'checked');assert.deepEqual(c.models,['claude-haiku-5-5','claude-opus-5-5','claude-sonnet-5-5']);
  assert.equal(t.f.calls[0].key,KEY);assert.ok(t.f.calls[0].version);
  await assert.rejects(t.b.act('diagnostic','claude-opus-5-5'),/API_CAP_REQUIRED/);
  await assert.rejects(t.b.act('diagnostic','claude-opus-9'),/API_MODEL_UNPRICED/);
  assert.equal(messages(t.f).length,0);assert.equal(t.rows.length,0);
  await t.b.act('forget');assert.equal(t.vault.get(),null);assert.equal(t.b.snapshot().status,'none');
 }finally{await t.f.close()}
});

test('a paid diagnostic: one request within the cap, usage metered and priced from the table; the cap refuses before the network',async()=>{
 const t=await setup();
 try{
  await t.b.act('save',KEY);
  for(const bad of [-1,1001,Number.NaN,'5'])await assert.rejects(t.b.act('cap',bad),/API_CAP_INVALID/);
  await t.b.act('cap',0);
  await assert.rejects(t.b.act('diagnostic','claude-opus-5-5'),/API_CAP_REACHED/);
  await t.b.act('cap',1);
  const s=await t.b.act('diagnostic','claude-opus-5-5');
  const [req]=messages(t.f);
  assert.equal(messages(t.f).length,1);
  assert.deepEqual({model:req.body.model,max_tokens:req.body.max_tokens,effort:req.body.output_config.effort},{model:'claude-opus-5-5',max_tokens:1024,effort:'low'});
  assert.equal(t.rows.length,1);
  const r=t.rows[0];
  assert.deepEqual([r.model,r.input,r.output,r.write5m,r.write1h,r.cacheRead,r.outcome,r.prices],['claude-opus-5-5',20,12,0,0,0,'end_turn',PRICES_RETRIEVED]);
  assert.equal(r.usd,(20*4+12*20)/1e6,'Opus 5.5: $4 input, $20 output per MTok');
  assert.equal(s.cap,1);
  // Worst case of the next call (200 input + 1024 output, US 1.1x) must fit under the cap.
  t.spend(1-0.02);
  await assert.rejects(t.b.act('diagnostic','claude-opus-5-5'),/API_CAP_REACHED/);
  assert.equal(messages(t.f).length,1,'refused without a request');
 }finally{await t.f.close()}
});

test('provider errors are coded and never retried; a refusal is still metered; environment variables cannot redirect the key',async()=>{
 const saved={...process.env};
 process.env.ANTHROPIC_BASE_URL='http://127.0.0.1:9';process.env.ANTHROPIC_AUTH_TOKEN='leak-me';process.env.ANTHROPIC_API_KEY='sk-ant-env-key-should-not-be-used';
 try{
  for(const [status,codeRe] of [[401,/API_KEY_INVALID/],[429,/API_RATE_LIMITED/],[400,/API_REJECTED/],[403,/API_FORBIDDEN/]]){
   const t=await setup({status});
   try{
    await t.b.act('save',KEY);await t.b.act('cap',5);
    await assert.rejects(t.b.act('diagnostic','claude-haiku-5-5'),codeRe);
    assert.equal(messages(t.f).length,1,`${status} was retried`);assert.equal(t.rows.length,0);
   }finally{await t.f.close()}
  }
  const t=await setup({refuse:true,geo:'us'});
  try{
   await t.b.act('save',KEY);await t.b.act('cap',5);
   await assert.rejects(t.b.act('diagnostic','claude-sonnet-5-5'),/API_REFUSED/);
   assert.equal(t.rows[0].outcome,'refusal');
   assert.ok(Math.abs(t.rows[0].usd-(20*2+12*10)/1e6*1.1)<1e-12,'US inference is 1.1x');
   assert.ok(t.f.calls.every(c=>c.key===KEY),'the env key or token was used');
  }finally{await t.f.close()}
 }finally{for(const k of ['ANTHROPIC_BASE_URL','ANTHROPIC_AUTH_TOKEN','ANTHROPIC_API_KEY'])if(saved[k]===undefined)delete process.env[k];else process.env[k]=saved[k]}
});

test('the price table is the documented one and estimates follow the pricing page rules',()=>{
 assert.equal(PRICE_SOURCE,'https://platform.claude.com/docs/en/about-claude/pricing');
 assert.match(PRICES_RETRIEVED,/^\d{4}-\d{2}-\d{2}$/);
 assert.deepEqual(PRICES['claude-opus-5-5'].standard,{input:4,write5m:5,write1h:8,cacheRead:0.2,output:20});
 const u=(o)=>({input:0,write5m:0,write1h:0,cacheRead:0,output:0,geo:null,...o});
 assert.equal(estimate('claude-opus-5-5',u({write5m:1e6})),5);
 assert.equal(estimate('claude-opus-5-5',u({write1h:1e6})),8);
 assert.equal(estimate('claude-opus-5-5',u({cacheRead:1e6})),0.2);
 assert.equal(estimate('claude-haiku-5-5',u({input:100_000,output:1e6})),0.01+0.5,'at the threshold: standard');
 assert.ok(Math.abs(estimate('claude-haiku-5-5',u({input:60_000,cacheRead:40_001,output:1e6}))-((60_000*0.5+40_001*0.05)/1e6+2.5))<1e-12,'over 100k counting cache reads: long-prompt prices');
 assert.equal(estimate('claude-opus-4-1',u({input:1})),null,'not in the table: no estimate, never a guess');
});
