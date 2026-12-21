// The Desk window: save a key, set a cap, free check, one confirmed paid diagnostic, metered and estimated.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {_electron}=require('../../p0/node_modules/playwright');
const executablePath=require('electron');
const {fakeAnthropic,KEY}=require('./fake-anthropic.cjs');
const LONG={timeout:60000};

test('API billing UI: the key goes in once, nothing is paid without a cap and a confirmation, usage is metered',{timeout:120000},async()=>{
 const f=await fakeAnthropic(),dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-billing-ui-'));
 const env={...process.env,DESK_DATA_DIR:dir,DESK_ANTHROPIC_BASE_URL:f.base,DESK_TEST_MEMORY_VAULT:'1'};
 delete env.ELECTRON_RUN_AS_NODE;
 let app;
 try{
  app=await _electron.launch({executablePath,args:[path.resolve(__dirname,'..')],env});
  const page=await app.firstWindow();await page.waitForFunction(()=>window.desk);
  await page.getByRole('navigation',{name:'Desk'}).getByRole('button',{name:'Connections'}).click();
  const card=page.locator('section.api');
  await card.getByLabel('API key',{exact:true}).fill(KEY);
  await card.getByRole('button',{name:'Save key'}).click();
  await card.getByRole('status').filter({hasText:'Key …WXYZ · saved'}).waitFor(LONG);
  assert.equal(JSON.stringify(await page.evaluate(()=>window.desk.api())).includes(KEY),false,'the window got the key back');
  assert.equal(await card.getByRole('button',{name:'Run paid diagnostic…'}).isDisabled(),true,'no cap, no paid call');
  await card.getByRole('button',{name:'Check key (free)'}).click();
  await card.getByRole('status').filter({hasText:'checked'}).waitFor(LONG);
  await card.getByLabel('Cap in USD').fill('2');
  await card.getByRole('button',{name:'Set cap'}).click();
  await card.getByText('$2.00').waitFor(LONG);
  assert.match(await card.innerText(),/input \$4, output \$20[\s\S]*copied \d{4}-\d{2}-\d{2}/);
  await card.getByRole('button',{name:'Run paid diagnostic…'}).click();
  assert.equal(f.calls.filter(c=>c.path==='/v1/messages').length,0,'paid before confirmation');
  await card.getByRole('button',{name:'Yes, make one paid call'}).click();
  const table=card.getByRole('table',{name:'Metered calls'});await table.waitFor(LONG);
  assert.match(await table.locator('tbody td').first().innerText(),/^\d{1,2} [A-Z][a-z]{2} \d{4}, \d{2}:\d{2} \S+$/);
  assert.match(await table.innerText(),/claude-opus-5-5\s+20\s+0\s+0\s+12\s+\$0\.000320/);
  assert.equal(f.calls.filter(c=>c.path==='/v1/messages').length,1);
  const db=fs.readFileSync(path.join(dir,'desk.sqlite3'));
  assert.equal(db.includes(Buffer.from(KEY)),false,'the key reached the journal');
  await card.getByRole('button',{name:'Forget key'}).click();
  await card.getByRole('status').filter({hasText:'No key'}).waitFor(LONG);
 }finally{if(app)await app.close();await f.close();fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200})}
});
