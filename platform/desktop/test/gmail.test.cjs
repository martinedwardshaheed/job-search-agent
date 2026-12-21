// P4 read-only Gmail connector against a loopback fake of Google OAuth and the Gmail MCP endpoint.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const esbuild=require('esbuild');
const {fakeGoogle,WRITE_TOOLS}=require('./fake-google.cjs');
const build=fs.mkdtempSync(path.join(os.tmpdir(),'desk-gmail-build-'));
for(const name of ['gmail','inbox'])esbuild.buildSync({entryPoints:[path.resolve(__dirname,`../src/${name}.ts`)],outfile:path.join(build,`${name}.cjs`),bundle:true,platform:'node',format:'cjs',logLevel:'silent'});
const {GmailConnector,MemoryVault,endpointsFrom,READONLY_SCOPE}=require(path.join(build,'gmail.cjs'));
const {classify,deadlineOf}=require(path.join(build,'inbox.cjs'));
process.on('exit',()=>fs.rmSync(build,{recursive:true,force:true}));

async function setup(opts={},connector={}){
 const g=await fakeGoogle(opts),vault=new MemoryVault();
 const make=(extra={})=>new GmailConnector({clientId:'desk-test.apps.example',endpoints:g.endpoints,vault,open:g.open,consentTimeout:3000,backoff:20,...connector,...extra});
 return {g,vault,c:make(),make};
}
const toolCalls=g=>g.calls.filter(x=>x.kind==='mcp'&&x.method==='tools/call').map(x=>x.tool);

test('consent: PKCE, read-only scope, one-use loopback listener, vault and pinned read tools',async()=>{
 const {g,vault,c}=await setup();
 try{
  assert.equal(c.snapshot().status,'disconnected');
  const s=await c.act('connect');
  assert.equal(s.status,'connected');assert.deepEqual(s.scopes,[READONLY_SCOPE]);
  assert.deepEqual(s.tools,['search_threads','get_thread']);assert.equal(s.disabledTools,1+WRITE_TOOLS.length);
  const auth=g.calls.find(x=>x.kind==='auth').params;
  assert.equal(auth.scope,READONLY_SCOPE);assert.equal(auth.code_challenge_method,'S256');assert.equal(auth.access_type,'offline');
  assert.match(auth.state,/^[A-Za-z0-9_-]{43}$/);assert.match(auth.redirect_uri,/^http:\/\/127\.0\.0\.1:\d+\/oauth2callback$/);
  const stored=JSON.parse(vault.get());assert.match(stored.refresh,/^r-/);assert.equal(JSON.stringify(s).includes(stored.refresh),false);
  // The listener is gone: a replayed callback cannot reach anything.
  await assert.rejects(fetch(auth.redirect_uri+'?state='+auth.state+'&code=x'));
  assert.deepEqual(toolCalls(g),[]);
 }finally{c.cancel();await g.close()}
});

test('read: local triage, real deadlines only, injected instructions flagged and never acted on',async()=>{
 const {g,c}=await setup();
 try{
  await c.act('connect');
  const s=await c.act('read');
  assert.equal(s.items.length,3);
  const [first]=s.items;assert.equal(first.category,'assessment');assert.equal(first.deadline,'28 December 2026');
  assert.ok(first.flags.includes('assessment_link'));assert.equal(first.suspicious,false);
  const evil=s.items.find(i=>i.from.includes('totally-real-jobs'));
  assert.equal(evil.suspicious,true);
  for(const f of ['instructions_to_agent','asks_for_payment','asks_for_id_documents','asks_to_send_documents','login_link','verification_code'])assert.ok(evil.flags.includes(f),f);
  assert.equal(s.items.find(i=>i.from.includes('contoso')).category,'confirmation');
  // Only the pinned read tools were ever called; no write tool, however the mail was worded.
  const used=toolCalls(g);assert.ok(used.length>=4);assert.ok(used.every(t=>t==='search_threads'||t==='get_thread'),used.join());
  const search=g.calls.find(x=>x.tool==='search_threads').args;assert.match(search.query,/^newer_than:14d /);assert.equal(search.pageSize,20);
 }finally{c.cancel();await g.close()}
});

test('deny, forged callback, expiry and partial consent store nothing',async()=>{
 let {g,vault,c}=await setup({deny:true});
 try{await assert.rejects(c.act('connect'),/GMAIL_CONSENT_DENIED/);assert.equal(vault.get(),null);assert.equal(c.snapshot().status,'disconnected');assert.equal(c.snapshot().lastError,'GMAIL_CONSENT_DENIED')}finally{await g.close()}
 ({g,vault,c}=await setup({forgeState:true},{consentTimeout:1200}));
 try{await assert.rejects(c.act('connect'),/GMAIL_CONSENT_EXPIRED/);assert.equal(vault.get(),null);assert.equal(g.calls.filter(x=>x.kind==='token').length,0)}finally{await g.close()}
 ({g,vault,c}=await setup({scope:'openid'}));
 try{await assert.rejects(c.act('connect'),/GMAIL_SCOPE_DENIED/);assert.equal(vault.get(),null);assert.equal(g.state.revoked.length,1)}finally{await g.close()}
});

test('expired token refreshes once on a safe read; throttling backs off within bounds',async()=>{
 let {g,c}=await setup({expireFirstAccess:true,throttle:1});
 try{
  await c.act('connect');const s=await c.act('read');assert.equal(s.items.length,3);
  assert.equal(g.calls.filter(x=>x.kind==='token'&&x.grant==='refresh_token').length,1);
 }finally{c.cancel();await g.close()}
 ({g,c}=await setup({throttle:10}));
 try{await c.act('connect');await assert.rejects(c.act('read'),/GMAIL_THROTTLED/);assert.equal(toolCalls(g).length,3)}finally{c.cancel();await g.close()}
});

test('a revoked grant pauses Gmail and asks to reconnect; reconnect works',async()=>{
 const {g,vault,c}=await setup({expireFirstAccess:true});
 try{
  await c.act('connect');g.state.refresh.clear();      // revoked in the Google account
  await assert.rejects(c.act('read'),/GMAIL_RECONNECT_REQUIRED/);
  assert.equal(c.snapshot().status,'reconnect');assert.equal(vault.get(),null);assert.equal(c.snapshot().items,null);
  assert.equal((await c.act('connect')).status,'connected');assert.equal((await c.act('read')).items.length,3);
 }finally{c.cancel();await g.close()}
});

test('disconnect cancels an in-flight read, clears the vault and revokes on request; restart restores',async()=>{
 let {g,vault,c,make}=await setup({hold:1500});
 try{
  await c.act('connect');
  const reading=c.act('read'),cancelled=assert.rejects(reading,/GMAIL_CANCELLED/);await new Promise(r=>setTimeout(r,200));
  assert.equal(c.snapshot().busy,true);await assert.rejects(c.act('read'),/GMAIL_BUSY/);
  const s=await c.act('revoke');await cancelled;
  assert.equal(s.status,'disconnected');assert.equal(vault.get(),null);assert.equal(g.state.revoked.length,1);assert.equal(c.snapshot().items,null);
 }finally{c.cancel();await g.close()}
 ({g,vault,c,make}=await setup());
 try{
  await c.act('connect');c.cancel();
  const after=make();assert.equal(after.snapshot().status,'saved');     // a restart: detached until used
  assert.equal((await after.act('read')).items.length,3);assert.equal(after.snapshot().status,'connected');
  assert.equal((await after.act('disconnect')).status,'disconnected');assert.equal(g.state.revoked.length,0);
 }finally{c.cancel();await g.close()}
});

test('incompatible tools disable reading; SSE responses work; configuration is host-only and loopback-only for tests',async()=>{
 let {g,c}=await setup({schema:'broken'});
 try{await assert.rejects(c.act('connect'),/GMAIL_TOOLS_INCOMPATIBLE/);assert.equal(c.snapshot().status,'incompatible');assert.deepEqual(c.snapshot().tools,[]);assert.deepEqual(toolCalls(g),[])}finally{c.cancel();await g.close()}
 ({g,c}=await setup({sse:true,writeTools:false}));
 try{await c.act('connect');assert.equal((await c.act('read')).items.length,3);assert.equal(c.snapshot().disabledTools,1)}finally{c.cancel();await g.close()}
 const none=new GmailConnector({clientId:null,vault:new MemoryVault(),open:async()=>{}});
 assert.equal(none.snapshot().status,'not_configured');await assert.rejects(none.act('connect'),/GMAIL_NOT_CONFIGURED/);
 assert.throws(()=>endpointsFrom(JSON.stringify({auth:'https://evil.example/a',token:'http://127.0.0.1:1/t',revoke:'http://127.0.0.1:1/r',mcp:'http://127.0.0.1:1/m'})),/GMAIL_CONFIG_INVALID/);
 assert.equal(endpointsFrom(undefined).mcp,'https://gmailmcp.googleapis.com/mcp/v1');
});

test('triage reports the message wording, never a computed date',()=>{
 assert.equal(deadlineOf('Please reply within 48 hours.'),'within 48 hours');
 assert.equal(deadlineOf('Complete it before Friday at 5pm GST.'),'Friday at 5pm GST');
 assert.equal(deadlineOf('Let us know your availability.'),null);
 const offer=classify({id:'x',from:'a',subject:'Offer letter',date:null,body:'We are pleased to offer you the role.'});
 assert.equal(offer.category,'offer');assert.equal(offer.suspicious,false);
 const fee=classify({id:'y',from:'a',subject:'Next step',date:null,body:'To proceed with your application please pay the registration fee via bank transfer.'});
 assert.equal(fee.suspicious,true);assert.ok(fee.flags.includes('asks_for_payment'));
});
