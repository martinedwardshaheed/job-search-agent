// P8 Drive copies of The Desk's own backups, against the loopback fake of Google and the real store.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawnSync}=require('node:child_process');
const esbuild=require('esbuild');
const {fakeGoogle}=require('./fake-google.cjs');
const build=fs.mkdtempSync(path.join(os.tmpdir(),'desk-drive-build-'));
for(const name of ['drive','gmail'])esbuild.buildSync({entryPoints:[path.resolve(__dirname,`../src/${name}.ts`)],outfile:path.join(build,`${name}.cjs`),bundle:true,platform:'node',format:'cjs',logLevel:'silent'});
const {DriveConnector,DRIVE_SCOPE}=require(path.join(build,'drive.cjs'));
const {MemoryVault}=require(path.join(build,'gmail.cjs'));
process.on('exit',()=>fs.rmSync(build,{recursive:true,force:true}));
const JOURNAL=path.resolve(__dirname,'../../persistence/journal.py'),PY=process.env.DESK_PYTHON||'python';
function store(db,req){const p=spawnSync(PY,[JOURNAL,db],{input:JSON.stringify(req),encoding:'utf8'});const o=JSON.parse(p.stdout);if(!o.ok)throw Error(o.error);return o.result}

async function setup(opts={}){
 const g=await fakeGoogle(opts),dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-drive-')),db=path.join(dir,'desk.sqlite3');
 const first=store(db,{op:'store.startup'}).backups[0].name;
 const make=()=>new DriveConnector({clientId:'desk-test.apps.example',endpoints:g.endpoints,vault:new MemoryVault(),open:g.open,consentTimeout:3000,backoff:20,
  backupsDir:path.join(dir,'backups'),importBackup:(name,tmp)=>store(db,{op:'store.import',name,tmp})});
 return {g,dir,db,first,c:make(),done:async()=>{await g.close();fs.rmSync(dir,{recursive:true,force:true})}};
}

test('drive.file only; copy up into the Desk folder, verified; list ignores anything that is not a Desk backup',async()=>{
 const t=await setup({driveDecoy:true});
 try{
  const s=await t.c.act('connect');
  assert.deepEqual(s.scopes,[DRIVE_SCOPE]);assert.equal(t.g.calls.find(x=>x.kind==='auth').params.scope,DRIVE_SCOPE);
  assert.deepEqual((await t.c.act('list')).files,[],'the decoy was offered');
  const up=await t.c.act('upload',t.first);
  assert.equal(up.done,t.first);assert.deepEqual(up.files.map(f=>f.name),[t.first]);
  const stored=[...t.g.state.drive.values()];
  const folder=stored.find(f=>f.mimeType==='application/vnd.google-apps.folder');
  const copy=stored.find(f=>f.name===t.first);
  assert.deepEqual(folder.appProperties,{desk:'folder'});assert.deepEqual(copy.parents,[folder.id]);
  assert.deepEqual(copy.bytes,fs.readFileSync(path.join(t.dir,'backups',t.first)));
  await assert.rejects(t.c.act('upload',t.first),/DRIVE_ALREADY_COPIED/);
  for(const bad of ['../desk.sqlite3','desk.sqlite3',undefined])await assert.rejects(t.c.act('upload',bad),/DRIVE_FILE_UNKNOWN/);
  // A second upload reuses the folder.
  const second=store(t.db,{op:'store.backup'}).saved;
  await t.c.act('upload',second);
  assert.equal([...t.g.state.drive.values()].filter(f=>f.mimeType==='application/vnd.google-apps.folder').length,1);
  assert.ok(t.g.calls.filter(x=>x.kind==='drive').every(x=>x.method==='GET'||x.method==='POST'),'no delete or update');
 }finally{t.c.cancel();await t.done()}
});

test('download on a new computer: checksum and store integrity checked, then restorable',async()=>{
 const t=await setup();
 try{
  await t.c.act('connect');await t.c.act('list');await t.c.act('upload',t.first);
  fs.rmSync(path.join(t.dir,'backups',t.first));                        // as if on a new computer
  const id=t.c.snapshot().files[0].id;
  await assert.rejects(t.c.act('download','drv-not-listed-1'),/DRIVE_FILE_UNKNOWN/);
  const d=await t.c.act('download',id);
  assert.equal(d.done,t.first);
  const state=store(t.db,{op:'store.list'});
  assert.ok(state.backups.some(b=>b.name===t.first));assert.equal(state.empty,true);
  assert.deepEqual(fs.readdirSync(path.join(t.dir,'backups')).filter(f=>f.endsWith('.tmp')),[]);
  await assert.rejects(t.c.act('download',id),/BACKUP_EXISTS/);
 }finally{t.c.cancel();await t.done()}
});

test('a tampered download or an unconfirmed upload is never trusted',async()=>{
 let t=await setup({tamperDownload:true});
 try{
  await t.c.act('connect');await t.c.act('list');await t.c.act('upload',t.first);
  fs.rmSync(path.join(t.dir,'backups',t.first));
  await assert.rejects(t.c.act('download',t.c.snapshot().files[0].id),/DRIVE_DOWNLOAD_UNVERIFIED/);
  assert.equal(fs.existsSync(path.join(t.dir,'backups',t.first)),false);
  assert.deepEqual(fs.readdirSync(path.join(t.dir,'backups')).filter(f=>f.endsWith('.tmp')),[]);
 }finally{t.c.cancel();await t.done()}
 t=await setup({badUploadChecksum:true});
 try{
  await t.c.act('connect');await t.c.act('list');
  await assert.rejects(t.c.act('upload',t.first),/DRIVE_UPLOAD_UNVERIFIED/);
  assert.equal(t.c.snapshot().done,null);
 }finally{t.c.cancel();await t.done()}
 t=await setup({deny:true});
 try{await assert.rejects(t.c.act('connect'),/DRIVE_CONSENT_DENIED/)}finally{await t.done()}
 t=await setup({scope:'https://www.googleapis.com/auth/drive'});
 try{await assert.rejects(t.c.act('connect'),/DRIVE_SCOPE_DENIED/);assert.equal(t.g.state.revoked.length,1)}finally{await t.done()}
});
