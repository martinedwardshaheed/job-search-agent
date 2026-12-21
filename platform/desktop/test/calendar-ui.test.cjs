// The Desk window with read-only Calendar against the loopback fake of Google.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {_electron}=require('../../p0/node_modules/playwright');
const executablePath=require('electron');
const {fakeGoogle}=require('./fake-google.cjs');

test('Calendar UI: separate consent, job events on Today, nothing private shown, revoke leaves Gmail alone',{timeout:120000},async()=>{
 const g=await fakeGoogle(),dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-calendar-ui-'));
 const env={...process.env,DESK_DATA_DIR:dir,DESK_GOOGLE_CLIENT_ID:'desk-test.apps.example',DESK_GOOGLE_ENDPOINTS:JSON.stringify(g.endpoints),DESK_TEST_MEMORY_VAULT:'1'};
 delete env.ELECTRON_RUN_AS_NODE;
 let app;
 try{
  app=await _electron.launch({executablePath,args:[path.resolve(__dirname,'..')],env});
  await app.evaluate(({shell})=>{shell.openExternal=async url=>{const r=await fetch(url,{redirect:'manual'});const to=r.headers.get('location');if(to)await fetch(to)}});
  const page=await app.firstWindow();await page.waitForFunction(()=>window.desk);
  const nav=name=>page.getByRole('navigation',{name:'Desk'}).getByRole('button',{name});
  await nav('Inbox').click();
  const gmail=page.locator('section.gmail'),cal=page.locator('section.calendar');
  await gmail.getByRole('button',{name:'Connect Gmail'}).click();
  await gmail.getByRole('status').filter({hasText:'Connected · read only'}).waitFor({timeout:30000});
  await cal.getByRole('button',{name:'Connect Calendar'}).click();
  await cal.getByRole('status').filter({hasText:'Connected · read only'}).waitFor({timeout:30000});
  assert.deepEqual(g.calls.filter(x=>x.kind==='auth').map(x=>x.params.scope),
   ['https://www.googleapis.com/auth/gmail.readonly','https://www.googleapis.com/auth/calendar.events.readonly'],'one scope per consent');
  await cal.getByRole('button',{name:'Read upcoming events'}).click();
  const list=cal.getByRole('list',{name:'Upcoming job events'});await list.waitFor({timeout:30000});
  assert.equal(await list.locator('li').count(),2);
  assert.match(await cal.innerText(),/2 other events are not shown/);
  const text=await page.locator('main').innerText();
  for(const leak of ['Dentist','passport','meet.example','hm@fabrikam'])assert.equal(text.includes(leak),false,leak);
  await nav(/^Today/).click();
  const queue=page.getByRole('list',{name:'Open items'}).locator('li.event');
  assert.equal(await queue.count(),2);const first=await queue.first().innerText();assert.match(first,/Interview: Fabrikam PMO Analyst[\s\S]*\d{1,2} [A-Z][a-z]{2} \d{4}, \d{2}:\d{2} \S+ · online/);assert.doesNotMatch(first,/Interview: Interview/i);
  await nav('Inbox').click();
  await cal.getByRole('button',{name:'Disconnect and revoke access'}).click();
  await cal.getByRole('status').filter({hasText:'Not connected'}).waitFor({timeout:30000});
  assert.equal(g.state.revoked.length,1);
  assert.equal((await page.evaluate(()=>window.desk.gmail())).status,'connected','revoking Calendar touched Gmail');
  assert.ok(g.calls.filter(x=>x.kind==='calendar').every(x=>x.method==='GET'));
 }finally{if(app)await app.close();await g.close();fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200})}
});
