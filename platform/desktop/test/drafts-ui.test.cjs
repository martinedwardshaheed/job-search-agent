// The Desk window: write, review the exact message, approve, one Gmail draft; nothing sent.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {_electron}=require('../../p0/node_modules/playwright');
const executablePath=require('electron');
const {fakeGoogle}=require('./fake-google.cjs');
const LONG={timeout:60000};

test('Drafts UI: exact payload shown, approval creates one verified draft, Today asks first, nothing sent',{timeout:120000},async()=>{
 const g=await fakeGoogle(),dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-drafts-ui-'));
 const env={...process.env,DESK_DATA_DIR:dir,DESK_GOOGLE_CLIENT_ID:'desk-test.apps.example',DESK_GOOGLE_ENDPOINTS:JSON.stringify(g.endpoints),DESK_TEST_MEMORY_VAULT:'1'};
 delete env.ELECTRON_RUN_AS_NODE;
 let app;
 try{
  app=await _electron.launch({executablePath,args:[path.resolve(__dirname,'..')],env});
  await app.evaluate(({shell})=>{shell.openExternal=async url=>{const r=await fetch(url,{redirect:'manual'});const to=r.headers.get('location');if(to)await fetch(to)}});
  const page=await app.firstWindow();await page.waitForFunction(()=>window.desk);
  const nav=name=>page.getByRole('navigation',{name:'Desk'}).getByRole('button',{name});
  await nav('Inbox').click();
  const card=page.locator('section.drafts');
  await card.getByRole('button',{name:'Connect Gmail drafts'}).click();
  await card.getByRole('status').filter({hasText:'Connected · drafts only'}).waitFor(LONG);
  const form=card.getByRole('form',{name:'Write a draft'});
  await form.getByLabel('To').fill('hiring@fabrikam.example, coordinator@fabrikam.example');
  await form.getByLabel('Subject').fill('Following up on the PMO Analyst role');
  await form.getByLabel('Message').fill('Hello,\n\nThank you for your time.\n\nBest regards');
  await form.getByRole('button',{name:'Review the exact message'}).click();
  const review=card.getByRole('region',{name:'Draft awaiting approval'});await review.waitFor(LONG);
  assert.match(await review.innerText(),/hiring@fabrikam\.example, coordinator@fabrikam\.example[\s\S]*Following up on the PMO Analyst role[\s\S]*Thank you for your time/);
  assert.match(await review.innerText(),/valid until \d{2}:\d{2} \S+/);
  assert.equal(g.state.drafts.size,0,'review created a draft');
  await nav(/^Today/).click();
  assert.match(await page.getByRole('list',{name:'Open items'}).innerText(),/A Gmail draft is waiting for your approval/);
  await nav('Inbox').click();
  await review.getByRole('button',{name:'Approve and create Gmail draft'}).click();
  await card.getByRole('status').filter({hasText:'Draft created in Gmail and checked'}).waitFor(LONG);
  assert.equal(g.state.drafts.size,1);
  const log=card.getByRole('list',{name:'Drafts created'});
  assert.match(await log.innerText(),/\d{1,2} [A-Z][a-z]{2} \d{4}, \d{2}:\d{2} \S+ · 2 recipients[\s\S]*Checked in Gmail/);
  assert.equal((await log.innerText()).includes('fabrikam'),false,'the log holds no addresses');
  assert.ok(!g.calls.some(x=>x.kind==='drafts'&&/send|messages/.test(x.path)),'something was sent');
  // The journal holds no message text.
  const db=fs.readFileSync(path.join(dir,'desk.sqlite3'));
  for(const leak of ['fabrikam','Thank you for your time','PMO Analyst'])assert.equal(db.includes(Buffer.from(leak)),false,leak);
 }finally{if(app)await app.close();await g.close();fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200})}
});
