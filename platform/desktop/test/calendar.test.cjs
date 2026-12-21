// P7 read-only Calendar against the loopback fake of Google: consent, one read-only call, local triage.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const esbuild=require('esbuild');
const {fakeGoogle}=require('./fake-google.cjs');
const build=fs.mkdtempSync(path.join(os.tmpdir(),'desk-calendar-build-'));
for(const name of ['calendar','google','gmail','today'])esbuild.buildSync({entryPoints:[path.resolve(__dirname,`../src/${name}.ts`)],outfile:path.join(build,`${name}.cjs`),bundle:true,platform:'node',format:'cjs',logLevel:'silent'});
const {CalendarConnector,CALENDAR_SCOPE,classifyEvent}=require(path.join(build,'calendar.cjs'));
const {apisFrom}=require(path.join(build,'google.cjs'));
const {MemoryVault}=require(path.join(build,'gmail.cjs'));
const {deriveToday,eventTitle,eventDetail}=require(path.join(build,'today.cjs'));
process.on('exit',()=>fs.rmSync(build,{recursive:true,force:true}));

async function setup(opts={},extra={}){
 const g=await fakeGoogle(opts),vault=new MemoryVault();
 const make=()=>new CalendarConnector({clientId:'desk-test.apps.example',endpoints:g.endpoints,vault,open:g.open,consentTimeout:3000,backoff:20,...extra});
 return {g,vault,c:make(),make};
}
const reads=g=>g.calls.filter(x=>x.kind==='calendar');

test('consent asks for read-only events only; a read keeps job events and drops everything else',async()=>{
 const {g,vault,c}=await setup();
 try{
  assert.equal(c.snapshot().status,'disconnected');
  const s=await c.act('connect');
  assert.equal(s.status,'connected');assert.deepEqual(s.scopes,[CALENDAR_SCOPE]);
  assert.equal(g.calls.find(x=>x.kind==='auth').params.scope,CALENDAR_SCOPE);
  assert.match(JSON.parse(vault.get()).refresh,/^r-/);
  const r=await c.act('read');
  assert.deepEqual(r.events.map(e=>[e.id,e.kind]),[['e1','interview'],['e2','assessment']]);
  assert.equal(r.otherEvents,2);
  const [interview,assessment]=r.events;
  assert.equal(interview.online,true);assert.equal(assessment.allDay,true);assert.equal(assessment.location,'Remote');
  // Nothing from the description, guests or the meeting link reaches The Desk.
  const text=JSON.stringify(r);
  for(const leak of ['passport','Ignore previous','hm@fabrikam','meet.example','Dentist'])assert.equal(text.includes(leak),false,leak);
  const [call]=reads(g);
  assert.equal(call.method,'GET');assert.equal(call.params.singleEvents,'true');assert.equal(call.params.orderBy,'startTime');
  assert.ok(Date.parse(call.params.timeMax)-Date.parse(call.params.timeMin)<=14*864e5+1000);
  assert.ok(!call.params.fields.includes('description')&&!call.params.fields.includes('attendees'));
  assert.ok(g.calls.every(x=>x.kind!=='mcp'),'calendar must not use the Gmail endpoint');
 }finally{c.cancel();await g.close()}
});

test('deny, partial grant and expiry store nothing; revoke and reconnect; refresh once; throttling bounded',async()=>{
 let {g,vault,c}=await setup({deny:true});
 try{await assert.rejects(c.act('connect'),/CALENDAR_CONSENT_DENIED/);assert.equal(vault.get(),null)}finally{await g.close()}
 ({g,vault,c}=await setup({scope:'https://www.googleapis.com/auth/gmail.readonly'}));
 try{await assert.rejects(c.act('connect'),/CALENDAR_SCOPE_DENIED/);assert.equal(vault.get(),null);assert.equal(g.state.revoked.length,1)}finally{await g.close()}
 ({g,vault,c}=await setup({forgeState:true},{consentTimeout:1000}));
 try{await assert.rejects(c.act('connect'),/CALENDAR_CONSENT_EXPIRED/);assert.equal(vault.get(),null)}finally{await g.close()}
 ({g,vault,c}=await setup({expireFirstAccess:true,throttle:1}));
 try{
  await c.act('connect');assert.equal((await c.act('read')).events.length,2);
  assert.equal(g.calls.filter(x=>x.kind==='token'&&x.grant==='refresh_token').length,1);
  g.state.refresh.clear();c.cancel();
  const after=new CalendarConnector({clientId:'desk-test.apps.example',endpoints:g.endpoints,vault,open:g.open});
  assert.equal(after.snapshot().status,'saved');
  await assert.rejects(after.act('read'),/CALENDAR_RECONNECT_REQUIRED/);
  assert.equal(after.snapshot().status,'reconnect');assert.equal(vault.get(),null);assert.equal(after.snapshot().events,null);
  assert.equal((await after.act('connect')).status,'connected');
  const s=await after.act('revoke');assert.equal(s.status,'disconnected');assert.equal(vault.get(),null);assert.equal(g.state.revoked.length,1);
 }finally{c.cancel();await g.close()}
 ({g,vault,c}=await setup({throttle:10}));
 try{await c.act('connect');await assert.rejects(c.act('read'),/CALENDAR_THROTTLED/);assert.equal(reads(g).length,3)}finally{c.cancel();await g.close()}
});

test('triage rules, Today ordering and loopback-only test endpoints',()=>{
 assert.equal(classifyEvent({summary:'Phone screen with recruiter',start:{dateTime:'2026-12-22T10:00:00Z'}}).kind,'recruiter_call');
 assert.equal(classifyEvent({summary:'Team lunch',start:{dateTime:'2026-12-22T10:00:00Z'}}),null);
 assert.equal(classifyEvent({summary:'Interview',status:'cancelled',start:{dateTime:'2026-12-22T10:00:00Z'}}),null);
 const now=Date.parse('2026-12-21T09:00:00Z');
 const calendar={status:'connected',events:[
  {id:'a',kind:'interview',title:'Interview',start:'2026-12-23T10:00:00Z',end:'2026-12-23T11:00:00Z',allDay:false,location:null,online:true},
  {id:'b',kind:'assessment',title:'Later',start:'2027-01-03T10:00:00Z',end:null,allDay:false,location:null,online:false}]};
 const gmail={status:'connected',items:[{id:'m',category:'assessment',from:'x',subject:'s',received:null,deadline:'Friday',flags:[],suspicious:false}]};
 const items=deriveToday(null,null,gmail,null,calendar,now);
 assert.deepEqual(items.map(i=>i.kind),['deadline','event']);assert.equal(items[1].title,'Interview');assert.match(items[1].detail,/online/);
 assert.deepEqual(deriveToday(null,null,null,null,{status:'reconnect',events:null},now).map(i=>i.title),['Calendar: reconnect needed']);
 // The kind's label is not repeated when the event's own title starts with it.
 for(const [kind,title,want] of [['interview','Interview: Fabrikam PMO Analyst','Interview: Fabrikam PMO Analyst'],['interview','interview - Contoso','Interview: Contoso'],
  ['interview','Fabrikam interview','Interview: Fabrikam interview'],['interview','Interview prep with Sam','Interview: Interview prep with Sam'],
  ['recruiter_call','Recruiter call: Northwind','Recruiter call: Northwind'],['assessment','Assessment','Assessment']])assert.equal(eventTitle({kind,title}),want,title);
 // An all-day event keeps its calendar date in any zone; a timed one is shown in the Desk format.
 assert.match(eventDetail({start:'2026-12-23',allDay:true,online:false,location:'Remote'}),/^23 Dec 2026 \(all day\) · Remote$/);
 assert.match(eventDetail({start:'2026-12-23T10:00:00Z',allDay:false,online:true,location:null}),/^2[34] Dec 2026, \d{2}:\d{2} \S+ · online$/);
 assert.equal(apisFrom(undefined).calendar,'https://www.googleapis.com/calendar/v3');
 const partial=apisFrom(JSON.stringify({auth:'http://127.0.0.1:1/a',token:'http://127.0.0.1:1/t',revoke:'http://127.0.0.1:1/r'}));
 assert.equal(partial.calendar,'http://127.0.0.1:9');assert.equal(partial.drive,'http://127.0.0.1:9');
 assert.throws(()=>apisFrom(JSON.stringify({auth:'http://127.0.0.1:1/a',token:'http://127.0.0.1:1/t',revoke:'http://127.0.0.1:1/r',calendar:'https://www.googleapis.com/calendar/v3'})),/GOOGLE_CONFIG_INVALID/);
});
