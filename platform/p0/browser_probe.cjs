/** Model-free two-client CDP probe. Uses a disposable browser and loopback fixture. */
const { createRequire } = require('module');
const path = require('path'), fs = require('fs'), os = require('os'), http = require('http');
const {chromium} = createRequire(path.join(os.tmpdir(),'desk-p0-browser','package.json'))('playwright-core');
(async()=>{
 let browser, viewer, agent;
 const server=http.createServer((req,res)=>{
  res.writeHead(200,{'Content-Type':'text/html'});
  res.end('<title>Desk P0 fixture</title><label>Candidate<input id=name></label><div id=status>Ready</div>');
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-browser-'));
 const executable=path.join(process.env.LOCALAPPDATA,'ms-playwright/chromium-1248/chrome-win64/chrome.exe');
 try{
  // A temporary browser process, never a personal browser profile.
  const {spawn}=require('child_process');
  browser=spawn(executable,['--headless=new','--remote-debugging-address=127.0.0.1','--remote-debugging-port=0','--user-data-dir='+dir,'about:blank'],{stdio:'ignore',windowsHide:true});
  let endpoint;
  for(let i=0;i<80;i++){try{const [port,route]=fs.readFileSync(path.join(dir,'DevToolsActivePort'),'utf8').trim().split('\n');endpoint='http://127.0.0.1:'+port;break}catch{}await new Promise(r=>setTimeout(r,100))}
  if(!endpoint)throw Error('Browser endpoint unavailable');
  agent=await chromium.connectOverCDP(endpoint);
  viewer=await chromium.connectOverCDP(endpoint);
  const a=agent.contexts()[0].pages()[0];
  await a.goto('http://127.0.0.1:'+server.address().port);
  const v=viewer.contexts()[0].pages().find(p=>p.url()===a.url());
  if(!v)throw Error('Viewer cannot find agent tab');
  let owner='agent',denied=0;
  async function fill(who,page,value){if(owner!==who){denied++;return false}await page.locator('#name').fill(value);return true}
  await fill('agent',a,'Agent draft');
  const mirrored=(await v.locator('#name').inputValue())==='Agent draft';
  owner='human';
  await fill('agent',a,'Must not happen');
  await fill('human',v,'Human correction');
  const humanSeen=(await a.locator('#name').inputValue())==='Human correction';
  const frame=await v.screenshot();
  owner='agent';
  await fill('agent',a,'Resumed after review');
  const resumed=(await v.locator('#name').inputValue())==='Resumed after review';
  console.log(JSON.stringify({sameTab:!!v,mirrored,humanSeen,resumed,deniedAgentWrites:denied,viewerFrameBytes:frame.length,
    limitation:'Broker denies cooperative clients only. CDP clients retain direct write capability. No runtime isolation proved.'}));
  if(!(mirrored&&humanSeen&&resumed&&denied===1))process.exitCode=1;
 }finally{
  // Disconnect clients without closing other clients first, then own process.
  if(agent)await agent.close();
  if(viewer)await viewer.close();
  if(browser){browser.kill();await new Promise(r=>browser.once('exit',r))}
  await new Promise(r=>server.close(r));
  fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200});
 }
})().catch(e=>{console.error(e.message);process.exitCode=1});
