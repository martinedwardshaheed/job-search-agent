// P6 pilot hardening in the real shell: fresh install, offline startup, a damaged store restored from backup,
// rollback after an update, and vault cleanup. Nothing here uses a real account or network service.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),crypto=require('node:crypto');
const {spawnSync}=require('node:child_process');
const {_electron}=require('../../p0/node_modules/playwright');
const executablePath=require('electron');
const {fakeGoogle}=require('./fake-google.cjs');
const REPO=path.resolve(__dirname,'../../..'),PY=process.env.DESK_PYTHON||'python',JOURNAL=path.join(REPO,'platform/persistence/journal.py');
const LONG={timeout:60000};
function journal(db,request){
 const p=spawnSync(PY,[JOURNAL,db],{input:JSON.stringify(request),encoding:'utf8',timeout:60000});
 const out=JSON.parse(p.stdout);if(!out.ok)throw Error(`${request.op}: ${out.error}`);return out.result;
}
function python(code,...args){const p=spawnSync(PY,['-c',code,...args],{encoding:'utf8',timeout:60000});if(p.status)throw Error(p.stderr);return p.stdout.trim()}
const sha=f=>crypto.createHash('sha256').update(fs.readFileSync(f)).digest('hex');
async function launch(dir,extra={}){
 const env={...process.env,DESK_DATA_DIR:dir,...extra};delete env.ELECTRON_RUN_AS_NODE;
 for(const k of Object.keys(extra))if(extra[k]===undefined)delete env[k];
 const app=await _electron.launch({executablePath,args:[path.resolve(__dirname,'..')],env});
 const page=await app.firstWindow();await page.waitForFunction(()=>window.desk);
 return {app,page,nav:name=>page.getByRole('navigation',{name:'Desk'}).getByRole('button',{name})};
}
const temp=name=>fs.mkdtempSync(path.join(os.tmpdir(),`desk-${name}-`));
const clean=dir=>fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200});

test('fresh install and offline startup: records created, one backup, no network, nothing invented',{timeout:120000},async()=>{
 const g=await fakeGoogle(),dir=temp('fresh');
 const env={DESK_GOOGLE_CLIENT_ID:'desk-test.apps.example',DESK_GOOGLE_ENDPOINTS:JSON.stringify(g.endpoints),DESK_TEST_MEMORY_VAULT:'1'};
 let run;
 try{
  run=await launch(dir,env);
  await run.page.getByText('Nothing needs you right now.').waitFor(LONG);
  const store=await run.page.evaluate(()=>window.desk.store());
  assert.equal(store.status,'fresh');assert.equal(store.schema,3);assert.deepEqual(store.backups.map(b=>b.kind),['daily']);
  assert.equal(fs.existsSync(path.join(dir,'practice')),false);assert.equal(fs.existsSync(path.join(dir,'connections')),false);
  assert.equal((await run.page.evaluate(()=>window.desk.gmail())).status,'disconnected');
  assert.equal(await run.page.locator('.alert').count(),0,'a fresh install shows no warnings');
  await run.nav('Jobs').click();await run.page.getByText('No applications yet.').waitFor(LONG);
  await run.app.close();run=null;
  // Restart with every network service gone: the Desk starts and works locally.
  await g.close();
  run=await launch(dir,env);
  await run.page.getByText('Nothing needs you right now.').waitFor(LONG);
  const again=await run.page.evaluate(()=>window.desk.store());
  assert.equal(again.status,'ok');assert.equal(again.backups.length,1,'no second backup on the same day');
  assert.deepEqual(g.calls,[],'startup contacted a network service');
  await run.nav('Activity').click();
  await run.page.getByRole('button',{name:'Back up now'}).click();
  await run.page.getByText(/^Backup saved:/).waitFor(LONG);
  assert.match(await run.page.getByText(/^Backup saved:/).innerText(),/^Backup saved: \d{1,2} [A-Z][a-z]{2} \d{4}, \d{2}:\d{2} \S+\.$/);
  assert.deepEqual((await run.page.evaluate(()=>window.desk.store())).backups.map(b=>b.kind).sort(),['daily','manual']);
 }finally{if(run)await run.app.close();await g.close().catch(()=>{});clean(dir)}
});

test('a damaged store is set aside and the newest good backup restored, with a visible notice',{timeout:120000},async()=>{
 const dir=temp('damaged'),db=path.join(dir,'desk.sqlite3');
 let run;
 try{
  journal(db,{op:'store.startup'});
  journal(db,{op:'practice.open',runId:'run-before-damage',workspace:path.join(dir,'gone')});
  journal(db,{op:'practice.update',runId:'run-before-damage',status:'closed',phase:'closed'});
  journal(db,{op:'store.backup'});
  fs.writeFileSync(db,Buffer.alloc(4096,7));
  run=await launch(dir);
  const notice=run.page.getByRole('status').filter({hasText:'were damaged and were restored'});
  await notice.waitFor(LONG);
  assert.match(await notice.innerText(),/kept as desk\.sqlite3\.damaged-/);
  const kept=fs.readdirSync(dir).filter(f=>f.startsWith('desk.sqlite3.damaged-'));
  assert.equal(kept.length,1);assert.deepEqual(fs.readFileSync(path.join(dir,kept[0])),Buffer.alloc(4096,7));
  await run.nav('Jobs').click();
  await run.page.getByText('Closed without submitting').waitFor(LONG);
 }finally{if(run)await run.app.close();clean(dir)}
});

test('rollback after an update: newer records are untouched until the person restores the pre-update backup',{timeout:120000},async()=>{
 const dir=temp('rollback'),db=path.join(dir,'desk.sqlite3');
 let run;
 try{
  journal(db,{op:'store.startup'});
  journal(db,{op:'practice.open',runId:'run-before-update',workspace:path.join(dir,'gone')});
  journal(db,{op:'practice.update',runId:'run-before-update',status:'closed',phase:'closed'});
  // What a newer build does: copy before its migration, then move the records to format 4.
  python(`import sys,sqlite3;from contextlib import closing;sys.path.insert(0,sys.argv[1]);import journal as j
with closing(j.connect(sys.argv[2])) as db: j.take_backup(db,sys.argv[3],'pre-update')
with closing(sqlite3.connect(sys.argv[2])) as db, db: db.execute('CREATE TABLE future(x)'); db.execute('PRAGMA user_version=4')`,
   path.dirname(JOURNAL),db,path.join(dir,'backups'));
  const before=sha(db);
  run=await launch(dir);
  await run.page.getByRole('heading',{name:'These records are from a newer version of The Desk'}).waitFor(LONG);
  assert.equal(sha(db),before,'opening changed the newer records');
  await assert.rejects(run.page.evaluate(()=>window.desk.practiceState()),/STORE_NEWER_VERSION/);
  await assert.rejects(run.page.evaluate(()=>window.desk.command('run.start',null,0)),/STORE_NEWER_VERSION/);
  await assert.rejects(run.page.evaluate(()=>window.desk.storeAction('backup')),/STORE_NEWER_VERSION/);
  await assert.rejects(run.page.evaluate(()=>window.desk.storeAction('restore','../desk.sqlite3')),/INVALID_REQUEST/);
  await run.page.getByRole('button',{name:'See backups'}).click();
  const list=run.page.getByRole('list',{name:'Backups'});
  const pre=list.locator('li').filter({hasText:'Before an update'});
  await pre.getByRole('button',{name:'Restore…'}).click();
  assert.match(await run.page.getByRole('status').filter({hasText:'kept beside it'}).innerText(),/not deleted/);
  await pre.getByRole('button',{name:'Yes, restore this backup'}).click();
  await run.page.getByRole('status').filter({hasText:'Restored the backup taken'}).waitFor(LONG);
  const aside=fs.readdirSync(dir).filter(f=>f.startsWith('desk.sqlite3.replaced-'));
  assert.equal(aside.length,1);assert.equal(sha(path.join(dir,aside[0])),before,'the newer records were not kept intact');
  assert.equal((await run.page.evaluate(()=>window.desk.practiceState())).phase,'idle');
  await run.nav('Jobs').click();
  await run.page.getByText('Closed without submitting').waitFor(LONG);
 }finally{if(run)await run.app.close();clean(dir)}
});

test('vault cleanup: an interrupted write and an unreadable credential are removed, not used',{timeout:120000},async()=>{
 const dir=temp('vault'),conn=path.join(dir,'connections');
 fs.mkdirSync(conn,{recursive:true});
 fs.writeFileSync(path.join(conn,'local.gmail.vault'),'not sealed by this computer');
 fs.writeFileSync(path.join(conn,'local.gmail.vault.4242.tmp'),'partial');
 let run;
 try{
  run=await launch(dir,{DESK_GOOGLE_CLIENT_ID:'desk-test.apps.example',DESK_TEST_MEMORY_VAULT:undefined});
  const sealed=await run.app.evaluate(({safeStorage})=>safeStorage.isEncryptionAvailable());
  const gmail=await run.page.evaluate(()=>window.desk.gmail());
  assert.equal(fs.existsSync(path.join(conn,'local.gmail.vault.4242.tmp')),false);
  assert.equal(gmail.status,'disconnected');
  // Where the OS store works the unreadable file is deleted; where it is locked or absent it is left for later.
  assert.equal(fs.existsSync(path.join(conn,'local.gmail.vault')),!sealed);
 }finally{if(run)await run.app.close();clean(dir)}
});
