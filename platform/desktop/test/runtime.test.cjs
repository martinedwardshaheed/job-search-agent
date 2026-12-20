const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const esbuild=require('esbuild');
test('host rejects concurrent requests and cancels the runtime process tree', {timeout:30000},async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-runtime-test-')),bundle=path.join(dir,'host.cjs');
 esbuild.buildSync({entryPoints:[path.resolve(__dirname,'../src/host.ts')],outfile:bundle,bundle:true,platform:'node',format:'cjs'});
 const {Host}=require(bundle);
 // Bundled dirname differs from production. Set the worker paths explicitly for this fixture.
 const host=Object.create(Host.prototype);
 host.databasePath=path.join(dir,'db');host.pythonExe=process.env.DESK_PYTHON||'python';host.locked=false;host.runtimeChild=null;host.runtimeGeneration=0;
 host.worker=path.resolve(__dirname,'../../persistence/journal.py');
 const fake=path.join(dir,'worker.py');
 fs.writeFileSync(fake,"import sys,json,time\nr=json.loads(sys.stdin.read())\nif r['op']=='check':time.sleep(20)\nprint(json.dumps({'connections':[],'busy':False}))\n");
 host.runtimeWorker=fake;
 try{
  const pending=host.runtime('check','codex');
  const cancelled=assert.rejects(pending,/RUNTIME_CANCELLED/);
  await assert.rejects(host.runtime('check','claude'),/RUNTIME_BUSY/);
  host.cancelRuntime();await cancelled;
  assert.equal(host.runtimeChild,null);
  host.locked=true;
  await assert.rejects(host.runtime('refresh','claude'),/SESSION_LOCKED/);
 }finally{host.cancelRuntime();fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200})}
});
