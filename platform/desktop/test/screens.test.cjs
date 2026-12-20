// Pure P5 logic: Today's queue order and counts come from host state only; palette contrast meets WCAG AA.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const esbuild=require('esbuild');
const build=fs.mkdtempSync(path.join(os.tmpdir(),'desk-screens-build-'));
esbuild.buildSync({entryPoints:[path.resolve(__dirname,'../src/today.ts')],outfile:path.join(build,'today.cjs'),bundle:true,platform:'node',format:'cjs',logLevel:'silent'});
const {deriveToday,decisionHistory}=require(path.join(build,'today.cjs'));
process.on('exit',()=>fs.rmSync(build,{recursive:true,force:true}));

const mail=(id,deadline,suspicious=false)=>({id,category:'assessment',from:'a@b.example',subject:'s'+id,received:null,deadline,flags:[],suspicious});
const practice=(phase,pending=null,error=null)=>({revision:1,phase,owner:'agent',frame:null,pending,receipt:null,error});

test('Today: empty means nothing invented',()=>{
 assert.deepEqual(deriveToday(null,null,null,null),[]);
 assert.deepEqual(deriveToday(practice('idle'),{runs:[]},{status:'disconnected',items:null},{connections:[],busy:false}),[]);
});

test('Today: deadlines first, then decisions, recovery, connections and warnings; one item each',()=>{
 const gmail={status:'connected',items:[mail('1',null),mail('2','Friday'),mail('3','within 48 hours',true)]};
 const runtimes={busy:false,connections:[{provider:'codex',status:'limited',lastError:null},{provider:'claude',status:'connected',lastError:null}]};
 const history={runs:[{id:'r1',status:'reconciliation',events:[]}]};
 const items=deriveToday(practice('final-review',{fingerprint:'f'.repeat(64),summary:'Submit',payload:{}}),history,gmail,runtimes);
 assert.deepEqual(items.map(i=>i.kind),['deadline','deadline','decision','recovery','connection','warning']);
 assert.equal(items[2].title,'Approve or skip the final submission');
 assert.match(items[1].detail,/possible scam/);
 assert.equal(items.at(-1).title,'1 email looks like a scam or manipulation');
 assert.equal(new Set(items.map(i=>i.key)).size,items.length);
 // A stopped practice is reported once; recovery wins over "stopped".
 assert.deepEqual(deriveToday(practice('blocked',null,'POLICY_BLOCK'),null,null,null).map(i=>i.detail),['Reason code: POLICY_BLOCK']);
 assert.deepEqual(deriveToday(practice('reconciliation',null,'PRACTICE_UNRESOLVED'),null,null,null).map(i=>i.kind),['recovery']);
 assert.deepEqual(deriveToday(practice('checkpoint',null,'HUMAN_CHECK_REQUIRED'),null,null,null).map(i=>i.kind),['security_check']);
});

test('Decision history: settled outcomes only, newest first',()=>{
 const ev=(seq,type,stamp,step='details')=>({seq,type,timestampUtc:stamp,redactedBody:{step}});
 const h={runs:[{id:'abcdef0123',status:'resolved',events:[ev(1,'practice.opened','2026-12-21T10:00:00Z'),ev(2,'practice.proposed','2026-12-21T10:01:00Z'),
  ev(3,'practice.approved','2026-12-21T10:02:00Z'),ev(4,'practice.refused','2026-12-21T10:03:00Z','submit'),ev(5,'practice.skipped','2026-12-21T10:04:00Z')]}]};
 assert.deepEqual(decisionHistory(h).map(d=>[d.outcome,d.step,d.run]),[['skipped','details','abcdef01'],['refused','submit','abcdef01'],['approved','details','abcdef01']]);
});

test('palette: text and status colours meet WCAG AA (4.5:1) on their backgrounds',()=>{
 const css=fs.readFileSync(path.resolve(__dirname,'../src/style.css'),'utf8');
 const v=Object.fromEntries([...css.matchAll(/--([a-z0-9-]+):\s*(#[0-9a-f]{6})/gi)].map(m=>[m[1],m[2]]));
 const lum=hex=>{const c=[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)/255).map(x=>x<=.03928?x/12.92:((x+.055)/1.055)**2.4);return .2126*c[0]+.7152*c[1]+.0722*c[2]};
 const ratio=(a,b)=>{const [x,y]=[lum(v[a]),lum(v[b])].sort((p,q)=>q-p);return (x+.05)/(y+.05)};
 for(const [fg,bg] of [['text','canvas'],['text','panel'],['muted','panel'],['muted','canvas'],['teal','panel'],['coral','panel'],['amber-ink','panel'],
  ['honey-ink','honey'],['on-midnight','midnight'],['on-midnight-muted','midnight'],['honey','midnight-2'],['honey','midnight']])
  assert.ok(ratio(fg,bg)>=4.5,`${fg} on ${bg}: ${ratio(fg,bg).toFixed(2)}`);
});
