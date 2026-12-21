// P3 practice controller against the real policy/tracker bridge, mock portal and a headless browser.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawnSync}=require('node:child_process');
const esbuild=require('esbuild');
const repo=path.resolve(__dirname,'../../..'),python=process.env.DESK_PYTHON||'python';
const build=fs.mkdtempSync(path.join(os.tmpdir(),'desk-practice-build-'));
esbuild.buildSync({entryPoints:[path.resolve(__dirname,'../src/practice.ts')],outfile:path.join(build,'practice.cjs'),bundle:true,platform:'node',format:'cjs',logLevel:'silent'});
esbuild.buildSync({entryPoints:[path.resolve(__dirname,'../src/gate.ts')],outfile:path.join(build,'gate.cjs'),bundle:true,platform:'node',format:'cjs',logLevel:'silent'});
const {PracticeController}=require(path.join(build,'practice.cjs'));
const {InputGate}=require(path.join(build,'gate.cjs'));
process.on('exit',()=>fs.rmSync(build,{recursive:true,force:true}));

function fixture(){
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-practice-test-')),db=path.join(dir,'desk.sqlite3');
 const store=req=>{const r=spawnSync(python,[path.join(repo,'platform/persistence/journal.py'),db],{input:JSON.stringify(req),encoding:'utf8'});const d=JSON.parse(r.stdout);if(!d.ok)throw Error(d.error);return d.result};
 return {dir,store,make:(o={})=>new PracticeController({repo,python,dataDir:dir,store,...o}),cleanup:()=>fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200})};
}
const worker=(root,op,body={})=>{const r=spawnSync(python,[path.join(repo,'platform/persistence/practice_worker.py'),root],{input:JSON.stringify({op,...body}),encoding:'utf8'});return JSON.parse(r.stdout)};
const status=c=>worker(path.join(c.workspace,'candidate'),'status').result;
const portal=c=>fs.readFileSync(path.join(c.workspace,'ats.jsonl'),'utf8').trim().split('\n').filter(Boolean).map(JSON.parse);
const count=(c,event)=>portal(c).filter(e=>e.event===event).length;
const ledger=c=>{const f=path.join(c.workspace,'candidate/state/approvals.jsonl');return fs.existsSync(f)?fs.readFileSync(f,'utf8').trim().split('\n').map(JSON.parse):[]};
async function approve(c,fp){const s=c.snapshot();assert.ok(s.pending,`no pending approval in ${s.phase} ${s.error}`);return c.act('approve',s.revision,fp??s.pending.fingerprint)}
async function start(c){const s=await c.act('start',c.snapshot().revision);assert.equal(s.phase,'awaiting-approval',s.error);return s}
async function toFinal(c){
 await start(c);
 let s=await approve(c);assert.equal(s.error,'SITE_UPLOAD_NOT_COMPLETED');assert.match(s.pending.summary,/did not complete/);
 s=await approve(c);assert.equal(s.pending.payload.kind,'field_write');
 return approve(c);
}

test('gate: immutable ownership, stale revisions, pause after active input, queued input refused',async()=>{
 const g=new InputGate();const order=[];let release;const lock=new Promise(r=>release=r);
 const active=g.run('agent',0,async()=>{order.push('start');await lock;order.push('done')});
 await new Promise(r=>setImmediate(r));
 const queued=g.run('agent',0,()=>order.push('queued agent write'));
 const queuedCheck=assert.rejects(queued,/STALE_CONTROL/);
 let acknowledged=false;const pause=g.take('human').then(r=>{acknowledged=true;return r});
 await new Promise(r=>setImmediate(r));assert.equal(acknowledged,false,'acknowledged before the active input finished');
 release();await active;assert.equal(await pause,1);await queuedCheck;
 assert.deepEqual(order,['start','done']);assert.equal(g.owner,'human');
 await assert.rejects(g.run('agent',1,()=>{}),/STALE_CONTROL/);
 await g.run('human',1,()=>order.push('human'));
 await assert.rejects(g.run('human',0,()=>{}),/STALE_CONTROL/);
 await assert.rejects(g.take('robot'),/INVALID_OWNER/);
 await g.stop();await assert.rejects(g.run('human',g.revision,()=>{}),/STALE_CONTROL/);await assert.rejects(g.read(()=>1),/PRACTICE_CLOSED/);
});

test('full practice: errors seen, CV twice, decisions bound, handoff, fresh final approval, one receipt',{timeout:240000},async()=>{
 const f=fixture(),c=f.make();
 try{
  await assert.rejects(c.act('approve',0,'0'.repeat(64)),/PRACTICE_CLOSED|STALE_DECISION/);
  let s=await start(c);
  const first=s.pending;
  assert.equal(first.payload.kind,'upload');assert.equal(first.payload.answers.full_name,'Alex Sample Rivera');
  assert.match(first.payload.attachments[0][1],/^[0-9a-f]{64}$/);assert.match(s.frame,/^data:image\/jpeg;base64,/);
  await assert.rejects(c.act('approve',s.revision,'f'.repeat(64)),/STALE_DECISION/);
  await assert.rejects(c.act('approve',s.revision-1,first.fingerprint),/STALE_REVISION/);
  assert.equal(ledger(c).length,0,'a refused decision recorded consent');
  // Two clicks at once: exactly one runs.
  const both=await Promise.allSettled([c.act('approve',s.revision,first.fingerprint),c.act('approve',s.revision,first.fingerprint)]);
  assert.equal(both.filter(r=>r.status==='fulfilled').length,1);assert.match(String(both.find(r=>r.status==='rejected').reason),/PRACTICE_BUSY/);
  s=c.snapshot();assert.equal(s.error,'SITE_UPLOAD_NOT_COMPLETED');assert.equal(s.pending.payload.kind,'upload');
  assert.notEqual(s.pending.fingerprint,first.fingerprint);
  await assert.rejects(c.act('approve',s.revision,first.fingerprint),/STALE_DECISION/);   // replay
  s=await approve(c);assert.equal(s.phase,'awaiting-approval');assert.deepEqual(Object.keys(s.pending.payload.answers),['q_notice','q_visa','q_why']);
  // Take control while a decision is pending: it is withdrawn, and hand-back asks afresh.
  const before=s.pending.fingerprint;
  s=await c.act('take',s.revision);assert.equal(s.owner,'human');assert.equal(s.pending,null);
  await assert.rejects(c.act('approve',s.revision,before),/CONTROL_HUMAN|STALE_DECISION/);
  await assert.rejects(c.act('advance',s.revision),/INVALID_TRANSITION/);   // nothing for the human to do here
  s=await c.act('handback',s.revision);assert.equal(s.owner,'agent');assert.notEqual(s.pending.fingerprint,before);
  s=await approve(c);
  assert.equal(s.phase,'checkpoint');assert.equal(s.error,'HUMAN_CHECK_REQUIRED');assert.equal(s.pending,null);
  await assert.rejects(c.act('advance',s.revision),/INVALID_TRANSITION/);   // the agent never solves it
  s=await c.act('take',s.revision);assert.equal(s.phase,'human-check');
  s=await c.act('advance',s.revision);assert.equal(count(c,'checkpoint_passed'),1);
  s=await c.act('handback',s.revision);assert.equal(s.phase,'final-review');
  assert.deepEqual(Object.keys(s.pending.payload.answers).sort(),['email','full_name','phone','q_notice','q_visa','q_why']);
  const used=ledger(c);assert.ok(used.every(e=>e.used),'an earlier approval survived the handoff');
  s=await approve(c);
  assert.equal(s.phase,'complete',s.error);assert.match(s.receipt,/^MOCK-0001 /);
  assert.equal(count(c,'submitted'),1);assert.equal(count(c,'upload'),2);
  assert.deepEqual(status(c),{rows:1,attempts:[],submissions:1});
  const tracker=fs.readFileSync(path.join(c.workspace,'candidate/applications/tracker.csv'),'utf8');assert.equal(tracker.split('MOCK-0001').length-1,1);
  const final=ledger(c).at(-1);assert.equal(final.payload.kind,'submit');assert.equal(final.used,true);assert.equal(final.approved_via,'desk_practice');
  await assert.rejects(c.act('approve',s.revision,final.fingerprint),/STALE_DECISION/);
  // The journal keeps redacted evidence only.
  const runs=f.store({op:'practice.recover'});assert.equal(runs.reconcile.length,0);
  const dir=c.workspace;await c.close();assert.equal(fs.existsSync(dir),false);
  const all=JSON.stringify(spawnSync(python,['-c',"import sqlite3,sys;print([list(r) for t in ('practice_runs','practice_events','practice_receipts') for r in sqlite3.connect(sys.argv[1]).execute('select * from '+t)])",path.join(f.dir,'desk.sqlite3')],{encoding:'utf8'}).stdout);
  for(const secret of ['Alex','alex.sample','+971','coordinating','%PDF'])assert.equal(all.includes(secret),false,secret);
  assert.match(all,/practice\.complete/);assert.match(all,/MOCK-0001/);
 }finally{await c.close();f.cleanup()}
});

test('changed attachment bytes, policy BLOCK and a decision from another session never reach the portal',{timeout:180000},async()=>{
 const f=fixture(),c=f.make();
 try{
  let s=await start(c);
  const cv=path.join(c.workspace,'candidate/cv/out/ALEX_SAMPLE_RIVERA_CV_fabrikam_pmo_analyst.pdf');
  fs.appendFileSync(cv,'\n% changed after review');
  // The fit clearance (BLOCK) or the fingerprint (STALE_PAYLOAD) refuses it, whichever sees it first.
  await assert.rejects(approve(c),/STALE_PAYLOAD|POLICY_BLOCK/);
  assert.match(c.snapshot().phase,/^(stopped|blocked)$/);assert.equal(count(c,'upload'),0);assert.equal(ledger(c).length,0);
  const old=s.pending.fingerprint;await c.close();
  s=await start(c);
  await assert.rejects(c.act('approve',s.revision,old),/STALE_DECISION/);   // the previous session's review
  const today=new Date();const day=`${today.getFullYear()}-${String(today.getMonth()+1).padStart(2,'0')}-${String(today.getDate()).padStart(2,'0')}`;
  fs.mkdirSync(path.join(c.workspace,'candidate/state'),{recursive:true});
  fs.writeFileSync(path.join(c.workspace,'candidate/state',`halt-${day}.txt`),'platform warning');
  await assert.rejects(approve(c),/POLICY_BLOCK/);
  assert.equal(c.snapshot().phase,'blocked');assert.equal(count(c,'upload'),0);assert.equal(ledger(c).length,0);
  await assert.rejects(c.act('take',c.snapshot().revision),/INVALID_TRANSITION/);assert.equal(c.snapshot().phase,'blocked');
 }finally{await c.close();f.cleanup()}
});

test('a changed page after the final approval stops before Submit and releases the reservation',{timeout:180000},async()=>{
 const f=fixture(),c=f.make({checkpoint:false});
 try{
  let s=await toFinal(c);assert.equal(s.phase,'final-review');
  const body=new URLSearchParams({q_notice:'Immediately',q_visa:'No',q_why:'Changed by the site'});
  await fetch(c.portal+'/apply/step2',{method:'POST',body,redirect:'manual'});
  await assert.doesNotReject(approve(c));
  s=c.snapshot();assert.equal(s.phase,'stopped');assert.equal(s.error,'FINAL_MISMATCH');
  // A stopped run cannot be taken over and handed back to carry on: only Close remains.
  await assert.rejects(c.act('take',s.revision),/INVALID_TRANSITION/);assert.equal(c.snapshot().owner,'agent');assert.equal(c.snapshot().phase,'stopped');
  assert.equal(count(c,'submitted'),0);assert.deepEqual(status(c),{rows:0,attempts:[],submissions:0});
 }finally{await c.close();f.cleanup()}
});

test('an unconfirmed submit enters reconciliation, survives restart and is never retried',{timeout:180000},async()=>{
 const f=fixture();
 // The portal receives the submit but its answer is lost: the outcome is unknown to the browser.
 const hooks={beforeSubmitClick:page=>page.route('**/apply/submit',async r=>{await r.fetch({maxRedirects:0});await r.abort()})};
 let c=f.make({checkpoint:false,hooks,confirmTimeout:4000});
 try{
  await toFinal(c);
  let s=await approve(c);
  assert.equal(s.phase,'reconciliation');assert.equal(s.error,'SUBMIT_UNCONFIRMED');assert.equal(s.receipt,null);
  assert.deepEqual(status(c),{rows:0,attempts:['submitting'],submissions:1});
  const dir=c.workspace;
  await c.close();
  assert.equal(c.snapshot().phase,'reconciliation');assert.equal(fs.existsSync(dir),true,'evidence deleted');
  // Restart: a new controller over the same data recovers it and refuses a fresh attempt.
  c=f.make({checkpoint:false});c.recover();
  s=c.snapshot();assert.equal(s.phase,'reconciliation');assert.equal(s.error,'PRACTICE_UNRESOLVED');
  await assert.rejects(c.act('start',s.revision),/PRACTICE_UNRESOLVED/);
  assert.equal(worker(path.join(dir,'candidate'),'reserve',{run:'x',secret:'ab'.repeat(32)}).error,'SESSION_DENIED');
  s=await c.act('advance',s.revision);
  assert.equal(s.phase,'reconciled');assert.match(s.receipt,/practice portal record/);
  assert.deepEqual(status(c),{rows:1,attempts:[],submissions:1});
  await c.close();assert.equal(fs.existsSync(dir),false);
  s=await c.act('start',c.snapshot().revision);assert.equal(s.phase,'awaiting-approval');
 }finally{await c.close();f.cleanup()}
});

test('approve_every_action asks; autopilot writes without a ledger entry but still checks policy',{timeout:240000},async()=>{
 const f=fixture();
 let c=f.make({mode:'approve_every_action'});
 try{await start(c)}finally{await c.close()}
 c=f.make({mode:'autopilot',checkpoint:false});
 try{
  let s=await c.act('start',0);assert.equal(s.phase,'ready');assert.equal(s.pending,null);
  await assert.rejects(c.act('approve',s.revision,'a'.repeat(64)),/STALE_DECISION/);
  for(let i=0;i<4&&s.phase==='ready';i++)s=await c.act('advance',s.revision);
  assert.equal(s.phase,'complete',s.error);assert.match(s.receipt,/MOCK-0001/);
  assert.equal(ledger(c).length,0);assert.equal(count(c,'submitted'),1);
 }finally{await c.close();f.cleanup()}
});
