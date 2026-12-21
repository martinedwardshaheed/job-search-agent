// Recovery after a crash during submit: a real practice workspace whose attempt is "submitting" and whose
// portal log shows the submission. The Desk restarts into reconciliation, never retries, and settles it
// from the portal record into exactly one tracker row and one receipt.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawnSync}=require('node:child_process');
const {_electron}=require('../../p0/node_modules/playwright');
const executablePath=require('electron');
const REPO=path.resolve(__dirname,'../../..'),PY=process.env.DESK_PYTHON||'python';
const LONG={timeout:60000};
function call(script,arg,request){
 const p=spawnSync(PY,[path.join(REPO,'platform/persistence',script),arg],{input:JSON.stringify(request),encoding:'utf8',cwd:REPO,timeout:120000});
 const out=JSON.parse(p.stdout);if(!out.ok)throw Error(`${script} ${request.op}: ${out.error}`);return out.result;
}

test('recovery UI: an uncertain submit is shown everywhere, never retried, and settled from the portal record',{timeout:240000},async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-recovery-ui-'));
 const ws=path.join(dir,'practice','desk-practice-Rcv001'),root=path.join(ws,'candidate'),secret='ab'.repeat(32);
 fs.mkdirSync(ws,{recursive:true});
 call('practice_worker.py',root,{op:'setup',secret,mode:'approve_each_phase'});
 const {token}=call('practice_worker.py',root,{op:'reserve',secret,run:'recovery-ui'});
 call('practice_worker.py',root,{op:'submitting',secret,token});
 fs.writeFileSync(path.join(ws,'ats.jsonl'),JSON.stringify({event:'submitted',answers:{}})+'\n');  // the employer side saw it
 const db=path.join(dir,'desk.sqlite3');
 call('journal.py',db,{op:'practice.open',runId:'run-recover-1',workspace:ws});
 call('journal.py',db,{op:'practice.update',runId:'run-recover-1',phase:'submitting'});
 const env={...process.env,DESK_DATA_DIR:dir};delete env.ELECTRON_RUN_AS_NODE;
 let app;
 try{
  app=await _electron.launch({executablePath,args:[path.resolve(__dirname,'..')],env});
  const page=await app.firstWindow();await page.waitForFunction(()=>window.desk);
  const nav=name=>page.getByRole('navigation',{name:'Desk'}).getByRole('button',{name});
  const visible=page.locator('section.screen:not([hidden])');
  // Today and the banner name it; Jobs shows no receipt yet.
  const item=page.getByRole('list',{name:'Open items'}).locator('li.recovery');
  await item.waitFor(LONG);
  assert.match(await item.innerText(),/Recovery[\s\S]*Submission outcome unknown[\s\S]*will not be retried/i);
  assert.match(await page.getByRole('status').filter({hasText:'unknown outcome'}).innerText(),/will not be retried/);
  await nav('Jobs').click();
  await visible.getByText('Outcome unknown: needs reconciliation').waitFor(LONG);
  assert.match(await visible.locator('.lead').innerText(),/1 practice run: 0 submitted with a receipt, 0 not submitted, 1 with an unknown outcome/);
  // The live desk offers only the record check; starting again is refused while it is unsettled.
  await nav('Live desk').click();
  const panel=page.locator('section.practice');
  await panel.getByRole('alert').filter({hasText:'PRACTICE_UNRESOLVED'}).waitFor(LONG);
  assert.equal(await panel.getByRole('button',{name:'Start practice'}).isDisabled(),true);
  await panel.getByRole('button',{name:'Check the portal record'}).click();
  await panel.locator('.receipt').filter({hasText:'Found in the practice portal record'}).waitFor(LONG);
  assert.equal((await page.evaluate(()=>window.desk.practiceState())).phase,'reconciled');
  // Exactly one submission, one tracker row, no attempt left; the portal was never asked again.
  assert.equal(fs.readFileSync(path.join(ws,'ats.jsonl'),'utf8').trim().split('\n').length,1);
  assert.deepEqual(call('practice_worker.py',root,{op:'status',secret}),{rows:1,attempts:[],submissions:1});
  // Jobs shows the settled receipt; Today has nothing left to recover.
  await nav('Jobs').click();
  await visible.getByText('Submitted').first().waitFor(LONG);
  assert.match(await visible.locator('.receipt-detail').first().innerText(),/None shown by the portal[\s\S]*Submitted[\s\S]*reconciled submitted/);
  assert.match(await visible.locator('.lead').innerText(),/1 practice run: 1 submitted with a receipt, 0 not submitted\./);
  if(process.env.DESK_SCREENSHOT_DIR)for(const [w,h] of [[1440,900],[390,844]]){
   await app.evaluate(({BrowserWindow},[w,h])=>{const b=BrowserWindow.getAllWindows()[0];b.setMinimumSize(320,320);b.setContentSize(w,h)},[w,h]);
   await page.waitForTimeout(300);await page.screenshot({path:path.join(process.env.DESK_SCREENSHOT_DIR,`jobs-${w}.png`),fullPage:true});
  }
  await nav(/^Today/).click();
  assert.equal(await page.locator('li.recovery').count(),0);
  assert.equal(await page.getByRole('status').filter({hasText:'unknown outcome'}).count(),0);
 }finally{if(app)await app.close();fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200})}
});
