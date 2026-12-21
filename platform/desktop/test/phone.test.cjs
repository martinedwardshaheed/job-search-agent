// P10 phone view: TLS with a pinned self-signed certificate, one-time pairing, revocable devices, read only.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const https=require('node:https'),http=require('node:http'),tls=require('node:tls'),{X509Certificate}=require('node:crypto');
const esbuild=require('esbuild');
const build=fs.mkdtempSync(path.join(os.tmpdir(),'desk-phone-build-'));
for(const name of ['phone','gmail'])esbuild.buildSync({entryPoints:[path.resolve(__dirname,`../src/${name}.ts`)],outfile:path.join(build,`${name}.cjs`),bundle:true,platform:'node',format:'cjs',logLevel:'silent'});
const {PhoneServer}=require(path.join(build,'phone.cjs'));
const {MemoryVault}=require(path.join(build,'gmail.cjs'));
process.on('exit',()=>fs.rmSync(build,{recursive:true,force:true}));

function setup(){
 let clock=Date.now(),locked=false;
 const vault=new MemoryVault();
 const status=()=>locked?{locked:true,updated:new Date(clock).toISOString(),items:[]}
  :{locked:false,updated:new Date(clock).toISOString(),items:[{kind:'event',title:'Interview: <b>Fabrikam</b>'},{kind:'decision',title:'A Gmail draft is waiting for your approval'}]};
 const p=new PhoneServer({vault,status,bind:'127.0.0.1',now:()=>clock});
 const req=(method,pathname,{cookie,origin,body,host,ca,type}={})=>new Promise((resolve,reject)=>{
  const s=p.snapshot(),u=new URL(s.url);
  const r=https.request({host:'127.0.0.1',port:u.port,method,path:pathname,ca:ca??JSON.parse(vault.get()).tls.cert,checkServerIdentity:(_h,c)=>tls.checkServerIdentity('127.0.0.1',c),
   headers:{Host:host??u.host,...(cookie?{Cookie:cookie}:{}),...(origin?{Origin:origin}:{}),...(body!==undefined?{'Content-Type':type??'application/x-www-form-urlencoded'}:{})}},res=>{
   let b='';res.on('data',c=>b+=c);res.on('end',()=>resolve({status:res.statusCode,headers:res.headers,body:b}));
  });
  r.on('error',reject);if(body!==undefined)r.write(body);r.end();
 });
 const pair=async(code,name='Pixel')=>req('POST','/pair',{origin:p.snapshot().url.replace(/\/$/,''),body:new URLSearchParams({code,name}).toString()});
 const cookieOf=res=>/desk_device=([^;]+)/.exec(res.headers['set-cookie']?.[0]??'')?.[1];
 return {p,vault,req,pair,cookieOf,tick:ms=>{clock+=ms},lock:v=>{locked=v}};
}

test('TLS only, pinned by the fingerprint shown; pairing is one-time and needs same-origin POST',async()=>{
 const t=setup();
 try{
  assert.equal(t.p.snapshot().status,'off');
  const s=await t.p.start();
  assert.match(s.url,/^https:\/\/127\.0\.0\.1:\d+\/$/);
  const cert=new X509Certificate(JSON.parse(t.vault.get()).tls.cert);
  assert.equal(s.fingerprint,cert.fingerprint256);assert.equal(cert.checkIP('127.0.0.1'),'127.0.0.1');
  // Unpinned clients refuse it; plain HTTP gets nothing.
  await assert.rejects(new Promise((res,rej)=>https.get(s.url,res).on('error',rej)),/self.signed|certificate/i);
  await assert.rejects(new Promise((res,rej)=>http.get(s.url.replace('https','http'),r=>{r.resume();r.on('end',()=>rej(new Error('served over http')))}).on('error',e=>rej(new Error('refused: '+e.code)))),/refused/);
  let r=await t.req('GET','/');
  assert.equal(r.status,200);assert.match(r.body,/Pair this phone/);assert.doesNotMatch(r.body,/Fabrikam/);
  assert.match(r.headers['content-security-policy'],/default-src 'none'/);assert.equal(r.headers['cache-control'],'no-store');assert.equal(r.headers['referrer-policy'],'same-origin','a browser sends its real Origin on the pairing form');
  assert.equal((await t.req('GET','/',{host:'evil.example'})).status,421);
  const code=t.p.newCode().code.value;
  assert.match(code,/^[A-HJ-NP-Z2-9]{10}$/);
  assert.equal((await t.req('POST','/pair',{body:`code=${code}`})).status,403,'no Origin');
  assert.equal((await t.req('POST','/pair',{origin:'https://evil.example',body:`code=${code}`})).status,403,'cross origin');
  assert.equal((await t.req('POST','/pair',{origin:'null',body:`code=${code}`})).status,403,'opaque origin');
  r=await t.pair(code.toLowerCase().replace(/(.{5})/,'$1-'));
  assert.equal(r.status,303);
  assert.match(r.headers['set-cookie'][0],/; Secure; HttpOnly; SameSite=Strict/);
  const token=t.cookieOf(r);assert.match(token,/^[A-Za-z0-9_-]{43}$/);
  assert.equal(t.vault.get().includes(token),false,'the token itself is never stored');
  assert.equal((await t.pair(code)).status,403,'one use');
  r=await t.req('GET','/',{cookie:`desk_device=${token}`});
  assert.match(r.body,/Interview: &#60;b&#62;Fabrikam&#60;\/b&#62;/,'titles are escaped');
  assert.match(r.body,/updated \d{2}:\d{2} \S+ · refreshes/,'the update time names its zone');
  assert.match(r.body,/A Gmail draft is waiting/);
  assert.doesNotMatch(r.body,/approve|<form[^>]*action="\/(?!forget)/i,'no actions on the phone');
  t.lock(true);
  r=await t.req('GET','/',{cookie:`desk_device=${token}`});
  assert.match(r.body,/The Desk is locked/);assert.doesNotMatch(r.body,/Fabrikam/);
  for(const [m,u] of [['POST','/approve'],['GET','/api'],['PUT','/'],['DELETE','/']])assert.ok([404,405].includes((await t.req(m,u,{cookie:`desk_device=${token}`})).status),m+u);
 }finally{await t.p.stop()}
});

test('five wrong codes burn it; codes expire; devices are revocable, expire, capped; restart keeps them; reset forgets',async()=>{
 const t=setup();
 try{
  await t.p.start();
  let code=t.p.newCode().code.value;
  for(let i=0;i<5;i++)assert.equal((await t.pair('WRONGCODE'+i)).status,403);
  assert.equal(t.p.snapshot().code,null);
  assert.equal((await t.pair(code)).status,403,'burned');
  code=t.p.newCode().code.value;t.tick(5*60*1000+1);
  assert.equal((await t.pair(code)).status,403,'expired');
  const tokens=[];
  for(let i=0;i<5;i++){tokens.push(t.cookieOf(await t.pair(t.p.newCode().code.value,'Phone '+i)))}
  assert.equal((await t.pair(t.p.newCode().code.value)).status,409,'at most five');
  assert.deepEqual(t.p.snapshot().devices.map(d=>d.name),['Phone 0','Phone 1','Phone 2','Phone 3','Phone 4']);
  assert.ok(t.p.snapshot().devices.every(d=>!('hash' in d)));
  const first=t.p.snapshot().devices[0].id;
  t.p.revoke(first);
  assert.match((await t.req('GET','/',{cookie:`desk_device=${tokens[0]}`})).body,/Pair this phone/,'revoked');
  // The phone can unpair itself.
  const origin=t.p.snapshot().url.replace(/\/$/,'');
  assert.equal((await t.req('POST','/forget',{cookie:`desk_device=${tokens[1]}`,origin,body:''})).status,303);
  assert.equal(t.p.snapshot().devices.length,3);
  // A restart keeps the certificate and devices.
  const fp=t.p.snapshot().fingerprint;await t.p.stop();assert.equal(t.p.snapshot().status,'off');
  await t.p.start();assert.equal(t.p.snapshot().fingerprint,fp);
  assert.match((await t.req('GET','/',{cookie:`desk_device=${tokens[2]}`})).body,/Today/);
  assert.equal((await t.req('POST','/pair',{origin:t.p.snapshot().url.replace(/\/$/,''),body:'code='+'A'.repeat(3000)})).status,400,'oversized body');
  t.tick(31*864e5);
  assert.equal(t.p.snapshot().devices.length,0,'devices expire after 30 days');
  assert.match((await t.req('GET','/',{cookie:`desk_device=${tokens[2]}`})).body,/Pair this phone/);
  await t.p.reset();
  assert.equal(t.vault.get(),null);
  await t.p.start();assert.notEqual(t.p.snapshot().fingerprint,fp,'reset makes a new certificate');
  assert.throws(()=>t.p.revoke('00000000-0000-0000-0000-000000000000'),/PHONE_DEVICE_UNKNOWN/);
 }finally{await t.p.stop()}
});
