// The actual Desk window, driven through its buttons, over the whole practice application.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {_electron}=require('../../p0/node_modules/playwright');
const executablePath=require('electron');
const LONG={timeout:120000};

function workspaces(dir){const base=path.join(dir,'practice');return fs.existsSync(base)?fs.readdirSync(base).filter(n=>n.startsWith('desk-practice-')).map(n=>path.join(base,n)):[]}
// waitForFunction does not await an async predicate, so poll the host state from here.
async function phase(page,want){for(let i=0;i<600;i++){const s=await page.evaluate(()=>window.desk.practiceState());if(s.phase===want)return s;await new Promise(r=>setTimeout(r,200))}throw Error('phase '+want+' not reached')}
const lines=f=>fs.readFileSync(f,'utf8').trim().split('\n').filter(Boolean).map(JSON.parse);

test('practice UI: upload error, CV twice, answers reviewed, handoff, fresh final approval, one receipt in the tracker',{timeout:300000},async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-practice-ui-'));
 const env={...process.env,DESK_DATA_DIR:dir};delete env.ELECTRON_RUN_AS_NODE;delete env.DESK_PRACTICE_MODE;
 let app;
 try{
  app=await _electron.launch({executablePath,args:[path.resolve(__dirname,'..')],env});
  const page=await app.firstWindow();await page.waitForFunction(()=>window.desk);
  const nav=name=>page.getByRole('navigation',{name:'Desk'}).getByRole('button',{name:name});
  await nav('Live desk').click();
  const panel=page.locator('section.practice');
  const card=panel.locator('.approval');
  const alert=panel.getByRole('alert');
  const payload=async()=>JSON.parse(await card.locator('pre').innerText());
  const fingerprint=()=>card.locator('code').innerText();

  await panel.getByRole('button',{name:'Start practice'}).click();
  await card.waitFor(LONG);
  // Today and Decisions count the waiting decision; the nav says so in text, not only colour.
  assert.match(await nav(/^Today/).innerText(),/1/);assert.match(await nav(/^Decisions/).innerText(),/1/);
  let p=await payload();
  assert.equal(p.kind,'upload');assert.equal(p.answers.full_name,'Alex Sample Rivera');
  assert.match(p.attachments[0][0],/ALEX_SAMPLE_RIVERA_CV_fabrikam_pmo_analyst\.pdf$/);assert.match(p.attachments[0][1],/^[0-9a-f]{64}$/);
  assert.match(await fingerprint(),/^[0-9a-f]{64}$/);
  assert.equal(await panel.locator('.frame img').count(),1);
  const ws=workspaces(dir);assert.equal(ws.length,1);
  const log=path.join(ws[0],'ats.jsonl'),candidate=path.join(ws[0],'candidate');

  // 1. Details and CV: the portal loses the first upload; the error is shown, a new request appears.
  let fp=await fingerprint();
  await card.getByRole('button',{name:'Approve application'}).click();
  await alert.filter({hasText:'SITE_UPLOAD_NOT_COMPLETED'}).waitFor(LONG);
  assert.match(await alert.innerText(),/did not complete/);
  await page.waitForFunction(old=>document.querySelector('.approval code')?.textContent!==old,fp);
  p=await payload();assert.equal(p.kind,'upload');assert.equal(p.attachments.length,1);
  fp=await fingerprint();
  await card.getByRole('button',{name:'Approve application'}).click();

  // 2. Screening answers: reviewed, then a handoff withdraws the request and hand-back asks afresh.
  await page.waitForFunction(old=>{const c=document.querySelector('.approval code');return c&&c.textContent!==old},fp,LONG);
  p=await payload();
  assert.deepEqual(p.answers,{q_notice:'1 month',q_visa:'No',q_why:'I am interested in coordinating PMO reporting and project governance.'});
  const beforeHandoff=await fingerprint();
  await panel.getByRole('button',{name:'Take control'}).click();
  await panel.getByText('You (execution paused)').waitFor(LONG);
  assert.equal(await card.count(),0,'a request stayed approvable while the person had control');
  await panel.getByRole('button',{name:'Hand back'}).click();
  await card.waitFor(LONG);
  const afterHandoff=await fingerprint();
  assert.notEqual(afterHandoff,beforeHandoff);assert.deepEqual((await payload()).answers,p.answers);
  await card.getByRole('button',{name:'Approve application'}).click();

  // 3. The portal's human check: the agent stops; the person takes control and completes it.
  await alert.filter({hasText:'HUMAN_CHECK_REQUIRED'}).waitFor(LONG);
  assert.equal(await card.count(),0);
  assert.equal(await panel.getByRole('button',{name:'Continue practice'}).isDisabled(),true);
  await panel.getByRole('button',{name:'Take control'}).click();
  await panel.getByRole('button',{name:'Complete security check (you)'}).click();
  await phase(page,'human-control');
  await panel.getByRole('button',{name:'Hand back'}).click();

  // 4. Final submission: every answer and the CV bytes, approved after the handoff.
  await panel.getByRole('heading',{name:'Approve final submission'}).waitFor(LONG);
  p=await payload();
  assert.equal(p.kind,'submit');
  assert.deepEqual(Object.keys(p.answers).sort(),['email','full_name','phone','q_notice','q_visa','q_why']);
  assert.equal(p.answers.email,'alex.sample@example.com');
  const handedBack=Date.now();
  await card.getByRole('button',{name:'Approve final submission'}).click();
  const receipt=panel.locator('.receipt');
  await receipt.waitFor(LONG);
  assert.match(await receipt.innerText(),/MOCK-0001/);
  // The receipt in Jobs, and a decision history with no live Approve button.
  await nav('Jobs').click();
  const job=page.getByRole('list',{name:'Practice applications'}).locator('li').first();
  await job.getByText('Submitted · MOCK-0001').waitFor(LONG);
  assert.match(await job.locator('.receipt-detail').innerText(),/MOCK-0001[\s\S]*Submitted[\s\S]*confirmation page and portal log/);
  await nav('Decisions').click();
  const decisions=page.locator('section.screen:not([hidden])');
  await decisions.getByText('No decision is waiting.').waitFor(LONG);
  assert.ok((await decisions.getByText('Approved by you').count())>=4);
  assert.equal(await decisions.getByRole('button',{name:/Approve/}).count(),0);
  await nav('Live desk').click();

  // 5. The authoritative records: one submission, two uploads, one tracker row with the receipt.
  const events=lines(log);
  assert.equal(events.filter(e=>e.event==='submitted').length,1);
  assert.equal(events.filter(e=>e.event==='upload').length,2);
  assert.equal(events.filter(e=>e.event==='checkpoint_passed').length,1);
  assert.equal(events.filter(e=>e.event==='validation_error').length,1);
  const submitted=events.find(e=>e.event==='submitted');
  assert.equal(submitted.answers.full_name,'Alex Sample Rivera');assert.equal(submitted.answers.q_notice,'1 month');
  assert.equal(submitted.file.sha256,p.attachments[0][1]);
  const tracker=fs.readFileSync(path.join(candidate,'applications/tracker.csv'),'utf8').trim().split('\n');
  assert.equal(tracker.length,2);assert.match(tracker[1],/MOCK-0001/);assert.match(tracker[1],/Fabrikam,PMO Analyst/);
  assert.equal(fs.existsSync(path.join(candidate,'applications/attempts'))?fs.readdirSync(path.join(candidate,'applications/attempts')).filter(f=>f.endsWith('.json')).length:0,0);
  const ledger=lines(path.join(candidate,'state/approvals.jsonl'));
  const finals=ledger.filter(e=>e.payload.kind==='submit');
  assert.equal(finals.length,1);assert.equal(finals[0].used,true);assert.equal(finals[0].revoked,undefined);
  assert.ok(new Date(finals[0].approved_at).getTime()>=Math.floor(handedBack/1000)*1000-1000,'final approval predates the hand-back');
  assert.ok(ledger.every(e=>e.used&&e.approved_via==='desk_practice'));
  assert.equal(ledger.length,4);

  // 6. Close stops the browser and portal and deletes only the verified disposable workspace.
  await panel.getByRole('button',{name:'Close practice'}).click();
  await phase(page,'closed');
  assert.equal(fs.existsSync(ws[0]),false);
  if(process.env.DESK_SCREENSHOT)await page.screenshot({path:process.env.DESK_SCREENSHOT,fullPage:true});

  // 6b. A run that stopped (the CV changed after review) offers only Close: no takeover, no Continue.
  await panel.getByRole('button',{name:'Start practice'}).click();
  await card.waitFor(LONG);
  fs.appendFileSync(path.join(workspaces(dir)[0],'candidate/cv/out/ALEX_SAMPLE_RIVERA_CV_fabrikam_pmo_analyst.pdf'),'\n% changed after review');
  await card.getByRole('button',{name:'Approve application'}).click();
  let stopped;for(let i=0;i<600&&!stopped;i++){const st=await page.evaluate(()=>window.desk.practiceState());if(/^(stopped|blocked)$/.test(st.phase))stopped=st;else await new Promise(r=>setTimeout(r,200))}
  assert.ok(stopped,'the run stopped');assert.match(stopped.error,/STALE_PAYLOAD|POLICY_BLOCK/);
  await alert.filter({hasText:stopped.error}).first().waitFor(LONG);
  assert.equal(await panel.getByRole('button',{name:'Take control'}).isDisabled(),true,'Take control after the run stopped');
  assert.equal(await panel.getByRole('button',{name:'Continue practice'}).isDisabled(),true);
  assert.equal(await panel.getByRole('button',{name:'Close practice'}).isDisabled(),false);
  await panel.getByRole('button',{name:'Close practice'}).click();
  await phase(page,'closed');

  // 7. Closing the shell mid-practice stops everything it owns.
  await panel.getByRole('button',{name:'Start practice'}).click();
  await card.waitFor(LONG);
  assert.equal(workspaces(dir).length,1);
  await app.close();app=null;
  assert.deepEqual(workspaces(dir),[]);
 }finally{if(app)await app.close();fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200})}
});
