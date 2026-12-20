const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {_electron}=require('../../p0/node_modules/playwright');
const executablePath=require('electron');
test('sandboxed shell persists journal, rejects raw APIs and recovers a run', {timeout:90000}, async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-shell-'));
 const env={...process.env,DESK_DATA_DIR:dir};delete env.ELECTRON_RUN_AS_NODE;
 let app;
 async function launch(){app=await _electron.launch({executablePath,args:[path.resolve(__dirname,'..')],env});const page=await app.firstWindow();await page.waitForFunction(()=>window.desk);return page}
 try{
  let page=await launch();
  assert.equal(await page.evaluate(()=>typeof window.require),'undefined');
  assert.deepEqual(await page.evaluate(()=>Object.keys(window.desk).sort()),['api','apiAction','calendar','calendarAction','command','draftLog','drafts','draftsAction','drive','driveAction','gmail','gmailAction','phone','phoneAction','practice','practiceHistory','practiceState','replay','runtime','runtimes','snapshot','store','storeAction']);
  await assert.rejects(page.evaluate(()=>window.desk.command('fs.write',null,0)),/INVALID_REQUEST/);
  assert.equal((await page.evaluate(()=>window.desk.runtimes())).connections.length,2);
  await assert.rejects(page.evaluate(()=>window.desk.runtime('check','invalid')),/INVALID_REQUEST/);
  assert.deepEqual(await page.evaluate(()=>window.desk.practiceHistory()),{runs:[]});
  // The preload sends no arguments: an extra one never reaches the host.
  assert.deepEqual(await page.evaluate(()=>window.desk.practiceHistory('x')),{runs:[]});
  await page.evaluate(()=>{location.hash='evil/../x'});
  await assert.rejects(page.evaluate(()=>window.desk.practiceHistory()),/FORBIDDEN/);
  await page.evaluate(()=>{location.hash='today'});
  const practice=await page.evaluate(()=>window.desk.practiceState());
  assert.equal(practice.phase,'idle');assert.equal(practice.pending,null);assert.equal(practice.frame,null);
  // Named commands only; approve needs the full 64-hex fingerprint and nothing else carries one.
  for(const args of [['fs.write',0],['approve',0],['approve',0,'abc'],['approve',0,'g'.repeat(64)],['start',0,'a'.repeat(64)],['start',-1],['start','0'],['take',0,null]])
   await assert.rejects(page.evaluate(a=>window.desk.practice(...a),args),/INVALID_REQUEST/);
  await assert.rejects(page.evaluate(()=>window.desk.practice('approve',0,'a'.repeat(64))),/PRACTICE_CLOSED/);
  await assert.rejects(page.evaluate(()=>window.desk.practice('take',0)),/PRACTICE_CLOSED/);
  // Gmail: named actions only; no URL, token, query or recipient crosses IPC; unconfigured stays off.
  assert.equal((await page.evaluate(()=>window.desk.gmail())).status,'not_configured');
  for(const args of [['send'],['create_draft'],[]])
   await assert.rejects(page.evaluate(a=>window.desk.gmailAction(...a),args),/INVALID_REQUEST/);
  // The preload forwards the action name only: an extra query or URL never crosses IPC.
  await assert.rejects(page.evaluate(()=>window.desk.gmailAction('connect','https://evil.example')),/GMAIL_NOT_CONFIGURED/);
  await assert.rejects(page.evaluate(()=>window.desk.gmailAction('connect')),/GMAIL_NOT_CONFIGURED/);
  // Calendar: named actions only, read-only, off without a client ID.
  assert.equal((await page.evaluate(()=>window.desk.calendar())).status,'not_configured');
  for(const args of [['create_event'],['respond'],[]])await assert.rejects(page.evaluate(a=>window.desk.calendarAction(...a),args),/INVALID_REQUEST/);
  await assert.rejects(page.evaluate(()=>window.desk.calendarAction('connect')),/CALENDAR_NOT_CONFIGURED/);
  // Drive: named actions; upload takes only a backup name, download only a Drive id; no delete exists.
  for(const args of [['delete','x'],['upload','../desk.sqlite3'],['download','a/b'],['upload'],['list','x']])await assert.rejects(page.evaluate(a=>window.desk.driveAction(...a),args),/INVALID_REQUEST/);
  await assert.rejects(page.evaluate(()=>window.desk.driveAction('connect')),/DRIVE_NOT_CONFIGURED/);
  // Drafts: no send action exists; approve takes only a full fingerprint.
  for(const args of [['send'],['send','x'],['approve','abc'],['approve'],['review','text'],['review',['a']]])await assert.rejects(page.evaluate(a=>window.desk.draftsAction(...a),args),/INVALID_REQUEST/);
  await assert.rejects(page.evaluate(()=>window.desk.draftsAction('connect')),/DRAFTS_NOT_CONFIGURED/);
  assert.deepEqual(await page.evaluate(()=>window.desk.draftLog()),[]);
  // Phone view: off by default; named actions only; revoke takes a device id.
  assert.equal((await page.evaluate(()=>window.desk.phone())).status,'off');
  for(const args of [['approve'],['revoke'],['revoke','../x'],['start','x'],['code','1']])await assert.rejects(page.evaluate(a=>window.desk.phoneAction(...a),args),/INVALID_REQUEST/);
  // API billing: no key by default; the key is accepted only as a string, the diagnostic only with a model name.
  assert.equal((await page.evaluate(()=>window.desk.api())).status,'none');
  for(const args of [['save'],['save',123],['diagnostic'],['diagnostic','../x'],['cap','5'],['send','x'],['check','x']])await assert.rejects(page.evaluate(a=>window.desk.apiAction(...a),args),/INVALID_REQUEST/);
  await assert.rejects(page.evaluate(()=>window.desk.apiAction('diagnostic','claude-opus-5-5')),/API_NO_KEY/);
  let s=await page.evaluate(()=>window.desk.snapshot());assert.equal(s.run,null);
  s=await page.evaluate(()=>window.desk.command('run.start',null,0));
  const id=s.run.id;
  await assert.rejects(page.evaluate(()=>window.desk.command('run.start',null,0)),/RUN_ACTIVE/);
  await assert.rejects(page.evaluate(()=>window.desk.command('run.advance','bogus',0)),/STALE_REVISION/);
  s=await page.evaluate(async()=>{const s=await window.desk.snapshot();return window.desk.command('run.advance',s.run.id,s.run.revision)});
  assert.equal(s.run.phase,'shortlist');
  await page.reload();await page.waitForFunction(()=>window.desk);
  assert.equal((await page.evaluate(()=>window.desk.snapshot())).run.id,id);
  const prefs=await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].webContents.getLastWebPreferences());
  assert.equal(prefs.sandbox,true);assert.equal(prefs.contextIsolation,true);assert.equal(prefs.nodeIntegration,false);
  await page.getByRole('navigation',{name:'Desk'}).getByRole('button',{name:'Activity'}).click();
  await page.getByRole('button',{name:/^Pause$/}).click();
  for(let i=0;i<100&&(await page.evaluate(()=>window.desk.snapshot())).run.status!=='paused';i++)await new Promise(r=>setTimeout(r,100));
  assert.equal((await page.evaluate(()=>window.desk.snapshot())).run.status,'paused');
  const events=await page.evaluate(async()=>{const s=await window.desk.snapshot();return window.desk.replay(s.run.id,0)});
  assert.deepEqual(events.map(e=>e.seq),[1,2,3]);
  await app.close();app=null;
  page=await launch();s=await page.evaluate(()=>window.desk.snapshot());assert.equal(s.run.status,'paused');
  s=await page.evaluate(async()=>{const s=await window.desk.snapshot();return window.desk.command('run.resume',s.run.id,s.run.revision)});
  await app.close();app=null;
  page=await launch();s=await page.evaluate(()=>window.desk.snapshot());
  assert.equal(s.run.status,'paused');assert.equal(s.events.at(-1).type,'run.recovered');
  await page.evaluate(async()=>{const s=await window.desk.snapshot();return window.desk.command('run.resume',s.run.id,s.run.revision)});
  await app.evaluate(({powerMonitor})=>powerMonitor.emit('lock-screen'));
  assert.equal((await page.evaluate(()=>window.desk.snapshot())).locked,true);
  await assert.rejects(page.evaluate(async()=>{const s=await window.desk.snapshot();return window.desk.command('run.advance',s.run.id,s.run.revision)}),/SESSION_LOCKED/);
  await app.evaluate(({powerMonitor})=>powerMonitor.emit('unlock-screen'));
  await page.waitForFunction(()=>window.desk);
  assert.equal((await page.evaluate(()=>window.desk.snapshot())).run.status,'paused');
  if(process.env.DESK_SCREENSHOT)await page.screenshot({path:process.env.DESK_SCREENSHOT});
 }finally{if(app)await app.close();fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200})}
});
