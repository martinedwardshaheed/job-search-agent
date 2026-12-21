// A new computer restores The Desk's records from a Drive copy made on the old one.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawnSync}=require('node:child_process');
const {_electron}=require('../../p0/node_modules/playwright');
const executablePath=require('electron');
const {fakeGoogle}=require('./fake-google.cjs');
const JOURNAL=path.resolve(__dirname,'../../persistence/journal.py'),PY=process.env.DESK_PYTHON||'python';
const LONG={timeout:60000};
function store(db,req){const p=spawnSync(PY,[JOURNAL,db],{input:JSON.stringify(req),encoding:'utf8'});const o=JSON.parse(p.stdout);if(!o.ok)throw Error(o.error);return o.result}

async function launch(dir,g){
 const env={...process.env,DESK_DATA_DIR:dir,DESK_GOOGLE_CLIENT_ID:'desk-test.apps.example',DESK_GOOGLE_ENDPOINTS:JSON.stringify(g.endpoints),DESK_TEST_MEMORY_VAULT:'1'};
 delete env.ELECTRON_RUN_AS_NODE;
 const app=await _electron.launch({executablePath,args:[path.resolve(__dirname,'..')],env});
 await app.evaluate(({shell})=>{shell.openExternal=async url=>{const r=await fetch(url,{redirect:'manual'});const to=r.headers.get('location');if(to)await fetch(to)}});
 const page=await app.firstWindow();await page.waitForFunction(()=>window.desk);
 await page.getByRole('navigation',{name:'Desk'}).getByRole('button',{name:'Activity'}).click();
 const drive=page.locator('section.drive');
 await drive.getByRole('button',{name:'Connect Drive'}).click();
 await drive.getByRole('status').filter({hasText:'Connected · Desk files only'}).waitFor(LONG);
 await drive.getByRole('button',{name:'List Drive copies'}).click();
 await drive.getByText(/No copies in Drive yet|^In Drive$/).first().waitFor(LONG);
 return {app,page,drive};
}

test('Drive UI: copy a backup on one computer, restore it on a new one',{timeout:180000},async()=>{
 const g=await fakeGoogle(),a=fs.mkdtempSync(path.join(os.tmpdir(),'desk-drive-a-')),b=fs.mkdtempSync(path.join(os.tmpdir(),'desk-drive-b-'));
 let run;
 try{
  const dbA=path.join(a,'desk.sqlite3');
  store(dbA,{op:'store.startup'});
  store(dbA,{op:'practice.open',runId:'run-old-computer',workspace:path.join(a,'gone')});
  store(dbA,{op:'practice.update',runId:'run-old-computer',status:'closed',phase:'closed'});
  const saved=store(dbA,{op:'store.backup'}).saved;
  run=await launch(a,g);
  const row=run.drive.getByRole('list',{name:'Backups to copy'}).locator('li').first();
  await row.getByRole('button',{name:'Copy to Drive'}).click();
  await run.drive.getByRole('status').filter({hasText:`Done: ${saved}`}).waitFor(LONG);
  assert.equal(await run.drive.getByRole('list',{name:'Drive copies'}).locator('li').count(),1);
  await run.app.close();run=null;

  run=await launch(b,g);                                     // the new computer: empty records
  const copy=run.drive.getByRole('list',{name:'Drive copies'}).locator('li').first();
  await copy.getByRole('button',{name:'Download to this computer'}).click();
  await run.drive.getByRole('status').filter({hasText:`Done: ${saved}`}).waitFor(LONG);
  const local=run.page.getByRole('list',{name:'Backups'}).locator('li').filter({hasText:'Manual'});
  await local.getByRole('button',{name:'Restore…'}).click();
  assert.match(await run.page.getByRole('status').filter({hasText:'loses nothing'}).innerText(),/no runs yet/);
  await local.getByRole('button',{name:'Yes, restore this backup'}).click();
  await run.page.getByRole('status').filter({hasText:'Restored the backup taken'}).waitFor(LONG);
  await run.page.getByRole('navigation',{name:'Desk'}).getByRole('button',{name:'Jobs'}).click();
  await run.page.getByText('Closed without submitting').waitFor(LONG);
  // With runs recorded, restore is no longer offered.
  await assert.rejects(run.page.evaluate(n=>window.desk.storeAction('restore',n),saved),/RESTORE_NOT_NEEDED/);
  assert.ok(g.calls.filter(x=>x.kind==='drive').every(x=>['GET','POST'].includes(x.method)));
 }finally{if(run)await run.app.close();await g.close();for(const d of [a,b])fs.rmSync(d,{recursive:true,force:true,maxRetries:10,retryDelay:200})}
});
