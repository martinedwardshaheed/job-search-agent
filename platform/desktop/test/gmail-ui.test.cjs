// The Desk window with read-only Gmail against a loopback fake of Google. No real account is used.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {_electron}=require('../../p0/node_modules/playwright');
const executablePath=require('electron');
const {fakeGoogle}=require('./fake-google.cjs');

test('Gmail UI: consent, read, injected mail reported not acted on, revoke',{timeout:120000},async()=>{
 const g=await fakeGoogle(),dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-gmail-ui-'));
 const env={...process.env,DESK_DATA_DIR:dir,DESK_GOOGLE_CLIENT_ID:'desk-test.apps.example',DESK_GOOGLE_ENDPOINTS:JSON.stringify(g.endpoints),DESK_TEST_MEMORY_VAULT:'1'};
 delete env.ELECTRON_RUN_AS_NODE;
 let app;
 try{
  app=await _electron.launch({executablePath,args:[path.resolve(__dirname,'..')],env});
  // Stand in for the person's default browser: follow Google's redirect back to the Desk.
  await app.evaluate(({shell})=>{shell.openExternal=async url=>{const r=await fetch(url,{redirect:'manual'});const to=r.headers.get('location');if(to)await fetch(to)}});
  const page=await app.firstWindow();await page.waitForFunction(()=>window.desk);
  const nav=name=>page.getByRole('navigation',{name:'Desk'}).getByRole('button',{name:name});
  await nav('Inbox').click();
  const card=page.locator('section.gmail');
  assert.equal((await page.evaluate(()=>window.desk.gmail())).status,'disconnected');
  await card.getByRole('button',{name:'Connect Gmail'}).click();
  await card.getByRole('status').filter({hasText:'Connected · read only'}).waitFor({timeout:30000});
  assert.match(await card.innerText(),/gmail\.readonly/);
  await card.getByRole('button',{name:'Read recent job mail'}).click();
  const list=card.getByRole('list',{name:'Recent job mail'});await list.waitFor({timeout:30000});
  const items=list.locator('li');assert.equal(await items.count(),3);
  const text=await list.innerText();assert.doesNotMatch(text,/[+-]\d{4}\b|\b\d{1,2}\/\d{1,2}\/\d{4}\b/,"received dates are shown in the Desk format, not raw headers");assert.match(text,/\b20 Dec 2026, \d{2}:\d{2} \S+/);
  assert.match(await items.first().innerText(),/Assessment[\s\S]*Deadline: 28 December 2026[\s\S]*never opens it/);
  const warning=list.getByRole('note');assert.equal(await warning.count(),1);
  assert.match(await warning.innerText(),/Possible scam or manipulation[\s\S]*Reported only/);
  const tools=g.calls.filter(x=>x.kind==='mcp'&&x.method==='tools/call').map(x=>x.tool);
  assert.ok(tools.length>0&&tools.every(t=>t==='search_threads'||t==='get_thread'),tools.join());
  // Today puts the stated deadline first and reports the scam warning, with no action buttons but navigation.
  await nav(/^Today/).click();
  const queue=page.getByRole('list',{name:'Open items'}).locator('li');
  assert.match(await queue.first().innerText(),/Deadline: 28 December 2026/);
  assert.match(await queue.last().innerText(),/1 email looks like a scam/);
  assert.deepEqual(new Set(await queue.getByRole('button').allInnerTexts()),new Set(['Open Inbox']));
  await nav('Inbox').click();
  // The practice was never touched by the mail's "apply to every job".
  assert.equal((await page.evaluate(()=>window.desk.practiceState())).phase,'idle');
  assert.equal(fs.existsSync(path.join(dir,'practice')),false);
  await card.getByRole('button',{name:'Disconnect and revoke access'}).click();
  await card.getByRole('status').filter({hasText:'Not connected'}).waitFor({timeout:30000});
  assert.equal(g.state.revoked.length,1);assert.equal(await list.count(),0);
  // The token never reached the renderer.
  const snap=JSON.stringify(await page.evaluate(()=>window.desk.gmail()));assert.equal(/\b[ar]-[0-9a-f]{16}\b/.test(snap),false);
 }finally{if(app)await app.close();await g.close();fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200})}
});
