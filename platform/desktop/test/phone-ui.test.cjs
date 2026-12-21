// The Desk window turns on the phone view; a "phone" (a TLS client) checks the fingerprint shown, pairs, reads, is removed.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const https=require('node:https'),tls=require('node:tls');
const {_electron}=require('../../p0/node_modules/playwright');
const executablePath=require('electron');
const LONG={timeout:60000};

// Like a phone browser after the person compared the fingerprint: trust exactly that certificate.
function phone(url,fingerprint){
 const u=new URL(url);let cookie='';
 const go=(method,p,body)=>new Promise((resolve,reject)=>{
  // agent:false: a fresh TLS handshake each time, so the certificate is really presented (a resumed session may not carry it).
  const r=https.request({host:u.hostname,port:u.port,method,path:p,rejectUnauthorized:false,agent:false,
   headers:{...(cookie?{Cookie:cookie}:{}),...(body!==undefined?{'Content-Type':'application/x-www-form-urlencoded',Origin:u.origin}:{})}},res=>{
   const seen=res.socket.getPeerCertificate().fingerprint256;
   if(seen!==fingerprint)return reject(new Error('fingerprint mismatch'));
   const set=res.headers['set-cookie']?.[0];if(set)cookie=set.split(';')[0];
   let b='';res.on('data',c=>b+=c);res.on('end',()=>resolve({status:res.statusCode,body:b}));
  });r.on('error',reject);if(body!==undefined)r.write(body);r.end();
 });
 return go;
}

test('Phone view UI: fingerprint shown, one-time code pairs, Today titles only, locked hides them, removal works',{timeout:120000},async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-phone-ui-'));
 const env={...process.env,DESK_DATA_DIR:dir,DESK_PHONE_BIND:'127.0.0.1',DESK_TEST_MEMORY_VAULT:'1'};
 delete env.ELECTRON_RUN_AS_NODE;
 let app;
 try{
  app=await _electron.launch({executablePath,args:[path.resolve(__dirname,'..')],env});
  const page=await app.firstWindow();await page.waitForFunction(()=>window.desk);
  await page.getByRole('navigation',{name:'Desk'}).getByRole('button',{name:'Connections'}).click();
  const card=page.locator('section.phone');
  await card.getByRole('button',{name:'Turn on phone view'}).click();
  await card.getByRole('status').filter({hasText:'On · this network only'}).waitFor(LONG);
  const info=card.getByRole('region',{name:'How to open it on the phone'});
  const url=await info.locator('dd code').first().innerText(),fingerprint=await info.locator('code.fingerprint').innerText();
  assert.match(url,/^https:\/\/127\.0\.0\.1:\d+\/$/);assert.match(fingerprint,/^([0-9A-F]{2}:){31}[0-9A-F]{2}$/);
  const go=phone(url,fingerprint);
  assert.match((await go('GET','/')).body,/Pair this phone/);
  await card.getByRole('button',{name:'Pair a phone'}).click();
  const code=await info.locator('.pair-code').innerText();
  assert.equal((await go('POST','/pair',new URLSearchParams({code,name:'Test phone'}).toString())).status,303);
  await card.getByRole('list',{name:'Paired phones'}).getByText(/Test phone/).waitFor(LONG);
  assert.match(await card.getByRole('list',{name:'Paired phones'}).innerText(),/Test phone · last seen \d{1,2} [A-Z][a-z]{2} \d{4}, \d{2}:\d{2} \S+ · expires \d{1,2} [A-Z][a-z]{2} \d{4}/);
  let r=await go('GET','/');
  assert.match(r.body,/<h1>Today<\/h1>/);assert.match(r.body,/Nothing needs you right now|<li>/);
  assert.doesNotMatch(r.body,/<form[^>]*action="\/(?!forget)/,'the phone has no actions');
  await app.evaluate(({powerMonitor})=>powerMonitor.emit('lock-screen'));
  assert.match((await go('GET','/')).body,/The Desk is locked/);
  await assert.rejects(page.evaluate(()=>window.desk.phoneAction('code')),/SESSION_LOCKED/);
  await app.evaluate(({powerMonitor})=>powerMonitor.emit('unlock-screen'));
  await card.getByRole('list',{name:'Paired phones'}).getByRole('button',{name:'Remove'}).click();
  await card.getByRole('list',{name:'Paired phones'}).waitFor({state:'detached',...LONG});
  assert.match((await go('GET','/')).body,/Pair this phone/,'removed phone lost access');
  await card.getByRole('button',{name:'Turn off'}).click();
  await card.getByRole('status').filter({hasText:'Off'}).waitFor(LONG);
  await assert.rejects(go('GET','/'),/ECONNREFUSED/);
 }finally{if(app)await app.close();fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200})}
});

// The pairing form submitted by a real browser engine (Chromium, through Electron), not a hand-built request:
// the browser decides the Origin header itself, from the page's referrer policy.
test('Phone view in a real browser: the pairing form posts, pairs and unpairs',{timeout:120000},async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-phone-browser-'));
 const env={...process.env,DESK_DATA_DIR:dir,DESK_PHONE_BIND:'127.0.0.1',DESK_TEST_MEMORY_VAULT:'1'};
 delete env.ELECTRON_RUN_AS_NODE;
 let app;
 try{
  app=await _electron.launch({executablePath,args:[path.resolve(__dirname,'..')],env});
  const page=await app.firstWindow();await page.waitForFunction(()=>window.desk);
  await page.getByRole('navigation',{name:'Desk'}).getByRole('button',{name:'Connections'}).click();
  const card=page.locator('section.phone');
  await card.getByRole('button',{name:'Turn on phone view'}).click();
  await card.getByRole('status').filter({hasText:'On · this network only'}).waitFor(LONG);
  const info=card.getByRole('region',{name:'How to open it on the phone'});
  const url=await info.locator('dd code').first().innerText(),fingerprint=await info.locator('code.fingerprint').innerText();
  await card.getByRole('button',{name:'Pair a phone'}).click();
  const code=await info.locator('.pair-code').innerText();
  // A separate browser profile that trusts exactly the certificate whose fingerprint the Desk shows.
  const pin='sha256/'+Buffer.from(fingerprint.replace(/:/g,''),'hex').toString('base64');
  const opened=app.waitForEvent('window');
  await app.evaluate(({BrowserWindow,session},{url,pin})=>{
   const s=session.fromPartition('phone-browser-test');
   s.setCertificateVerifyProc((req,cb)=>cb(req.certificate.fingerprint===pin?0:-2));
   const w=new BrowserWindow({show:false,webPreferences:{partition:'phone-browser-test',sandbox:true,contextIsolation:true}});
   w.loadURL(url);
  },{url,pin});
  const phonePage=await opened;
  await phonePage.getByRole('heading',{name:'Pair this phone'}).waitFor(LONG);
  await phonePage.getByLabel('Pairing code').fill(code);
  await phonePage.getByLabel('Name for this phone').fill('Real browser');
  await Promise.all([phonePage.waitForNavigation(LONG),phonePage.getByRole('button',{name:'Pair'}).click()]);
  assert.doesNotMatch(await phonePage.locator('body').innerText(),/Forbidden/,'the browser\'s own POST is accepted');
  await phonePage.getByRole('heading',{name:'Today'}).waitFor(LONG);
  await card.getByRole('list',{name:'Paired phones'}).getByText(/Real browser/).waitFor(LONG);
  await phonePage.getByRole('button',{name:'Unpair this phone'}).click();
  await phonePage.getByRole('heading',{name:'Pair this phone'}).waitFor(LONG);
  await card.getByRole('list',{name:'Paired phones'}).waitFor({state:'detached',...LONG});
 }finally{if(app)await app.close();fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200})}
});
