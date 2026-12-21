// P9 approved Gmail drafts against the loopback fake: exact payload, fingerprint-bound, never sent.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const esbuild=require('esbuild');
const {fakeGoogle}=require('./fake-google.cjs');
const build=fs.mkdtempSync(path.join(os.tmpdir(),'desk-drafts-build-'));
for(const name of ['drafts','gmail'])esbuild.buildSync({entryPoints:[path.resolve(__dirname,`../src/${name}.ts`)],outfile:path.join(build,`${name}.cjs`),bundle:true,platform:'node',format:'cjs',logLevel:'silent'});
const {DraftsConnector,DRAFTS_SCOPE,checkDraft,mime}=require(path.join(build,'drafts.cjs'));
const {MemoryVault}=require(path.join(build,'gmail.cjs'));
process.on('exit',()=>fs.rmSync(build,{recursive:true,force:true}));
const MSG={to:['hiring@fabrikam.example'],subject:'Thank you – PMO Analyst interview',body:'Hello,\nThank you for today.\nBest regards'};

async function setup(opts={},extra={}){
 const g=await fakeGoogle(opts),records=[];let clock=Date.parse('2026-12-21T09:00:00Z');
 const c=new DraftsConnector({clientId:'desk-test.apps.example',endpoints:g.endpoints,vault:new MemoryVault(),open:g.open,consentTimeout:3000,backoff:20,
  record:e=>records.push(e),now:()=>clock,...extra});
 return {g,c,records,tick:ms=>{clock+=ms}};
}

test('review is local; only the full fingerprint creates one draft, verified in Gmail; nothing is sent',async()=>{
 const {g,c,records}=await setup();
 try{
  const s=await c.act('connect');
  assert.deepEqual(s.scopes,[DRAFTS_SCOPE]);assert.equal(g.calls.find(x=>x.kind==='auth').params.scope,DRAFTS_SCOPE);
  const before=g.calls.length;
  const r=await c.act('review',MSG);
  assert.equal(g.calls.length,before,'review must not contact Google');
  assert.match(r.pending.fingerprint,/^[0-9a-f]{64}$/);assert.deepEqual(r.pending.to,MSG.to);assert.equal(r.pending.body,MSG.body);
  await assert.rejects(c.act('approve',r.pending.fingerprint.slice(0,12)),/STALE_DECISION/);
  await assert.rejects(c.act('approve','0'.repeat(64)),/STALE_DECISION/);
  assert.equal(c.snapshot().pending.fingerprint,r.pending.fingerprint,'a wrong fingerprint must not consume the review');
  const done=await c.act('approve',r.pending.fingerprint);
  assert.equal(done.pending,null);assert.equal(done.created.verified,true);
  assert.equal(g.state.drafts.size,1);
  const raw=[...g.state.drafts.values()][0].raw;
  assert.equal(require('node:crypto').createHash('sha256').update(raw).digest('hex'),r.pending.fingerprint,'Gmail got exactly the approved bytes');
  assert.match(raw.toString(),/^Subject: =\?UTF-8\?B\?/m);
  await assert.rejects(c.act('approve',r.pending.fingerprint),/STALE_DECISION/,'one approval, one draft');
  assert.equal(g.state.drafts.size,1);
  assert.deepEqual(records.map(x=>[x.fp,x.recipients,x.outcome]),[[r.pending.fingerprint.slice(0,12),1,'created']]);
  assert.ok(g.calls.filter(x=>x.kind==='drafts').every(x=>(x.method==='POST'&&x.path==='/drafts')||(x.method==='GET'&&x.path.startsWith('/drafts/'))),'only drafts.create and drafts.get');
  assert.ok(!g.calls.some(x=>/send|messages/.test(x.path||'')));
 }finally{c.cancel();await g.close()}
});

test('a changed or expired review is never approved; a Gmail copy that differs is reported',async()=>{
 let {g,c,tick,records}=await setup();
 try{
  await c.act('connect');
  const first=(await c.act('review',MSG)).pending.fingerprint;
  const second=(await c.act('review',{...MSG,body:MSG.body+' '})).pending.fingerprint;
  assert.notEqual(first,second);
  await assert.rejects(c.act('approve',first),/STALE_DECISION/);
  tick(10*60*1000+1);
  assert.equal(c.snapshot().pending,null);
  await assert.rejects(c.act('approve',second),/STALE_DECISION/);
  assert.equal(g.state.drafts.size,0);
  await c.act('review',MSG);await c.act('discard');assert.equal(c.snapshot().pending,null);
 }finally{c.cancel();await g.close()}
 ({g,c,records}=await setup({draftMismatch:true}));
 try{
  await c.act('connect');const fp=(await c.act('review',MSG)).pending.fingerprint;
  await assert.rejects(c.act('approve',fp),/DRAFTS_UNVERIFIED/);
  assert.equal(c.snapshot().created.verified,false);assert.deepEqual(records.map(x=>x.outcome),['unverified']);
 }finally{c.cancel();await g.close()}
 ({g,c}=await setup({scope:'https://www.googleapis.com/auth/gmail.readonly'}));
 try{await assert.rejects(c.act('connect'),/DRAFTS_SCOPE_DENIED/)}finally{await g.close()}
});

test('header injection and malformed drafts are refused, not repaired; MIME is deterministic',()=>{
 for(const [bad,code] of [
  [{...MSG,to:['a@b.example\r\nBcc: x@evil.example']},'DRAFT_RECIPIENTS_INVALID'],
  [{...MSG,to:['a@b.example','A@B.example']},'DRAFT_RECIPIENTS_INVALID'],
  [{...MSG,to:[]},'DRAFT_RECIPIENTS_INVALID'],
  [{...MSG,to:Array.from({length:11},(_,i)=>`p${i}@x.example`)},'DRAFT_RECIPIENTS_INVALID'],
  [{...MSG,subject:'Hi\nBcc: x@evil.example'},'DRAFT_SUBJECT_INVALID'],
  [{...MSG,subject:'   '},'DRAFT_SUBJECT_INVALID'],
  [{...MSG,body:''},'DRAFT_BODY_INVALID'],
  [{...MSG,body:'x'.repeat(20001)},'DRAFT_BODY_INVALID'],
  [{...MSG,bcc:['x@evil.example']},'DRAFT_INVALID'],
 ])assert.throws(()=>checkDraft(bad),new RegExp(code));
 const a=mime(checkDraft(MSG)),b=mime(checkDraft({...MSG,body:MSG.body.replace(/\n/g,'\r\n')}));
 assert.deepEqual(a,b);
 const text=a.toString();
 assert.equal((text.match(/^To: /mg)||[]).length,1);assert.ok(!/^Bcc:/mi.test(text));
 const encoded=text.split('\r\n\r\n')[1].replace(/\r\n/g,'');
 assert.equal(Buffer.from(encoded,'base64').toString(),MSG.body.replace(/\n/g,'\r\n'));
});
