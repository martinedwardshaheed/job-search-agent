const {test}=require('node:test'),assert=require('node:assert/strict'),{spawn}=require('node:child_process'),os=require('node:os'),fs=require('node:fs'),path=require('node:path'),net=require('node:net');
const {chromium}=require('playwright'),{createBroker}=require('./broker.cjs');
async function port(){const s=net.createServer();await new Promise(r=>s.listen(0,'127.0.0.1',r));const n=s.address().port;await new Promise(r=>s.close(r));return n}
test('human review UI, private browser, upload recovery and one submission', {timeout:90000}, async()=>{
 const temp=fs.mkdtempSync(path.join(os.tmpdir(),'desk-flow-')),log=path.join(temp,'ats.jsonl'),cv=path.join(temp,'CV.pdf');fs.writeFileSync(cv,'%PDF-1.4 fictional sample');
 const p=await port(),origin='http://127.0.0.1:'+p;
 const ats=spawn(process.env.PYTHON||'python',[path.resolve(__dirname,'../../tools/bench/mock_ats.py'),'--port',String(p),'--log',log],{stdio:'ignore',windowsHide:true});
 let browser,uiBrowser,broker;
 try{
  for(let i=0;i<100;i++){try{if((await fetch(origin+'/jobs/pmo-analyst')).ok)break}catch{}await new Promise(r=>setTimeout(r,100))}
  browser=await chromium.launch({headless:true});
  const context=await browser.newContext(),page=await context.newPage();
  broker=await createBroker(page,origin,cv);
  uiBrowser=await chromium.launch({headless:true});
  const review=await uiBrowser.newPage();await review.goto(broker.url);
  const request=async(route,body,key=broker.agent)=>{const r=await fetch(broker.base+route,{method:body?'POST':'GET',headers:{Authorization:'Bearer '+key,...body?{'Content-Type':'application/json'}:{}},body:body?JSON.stringify(body):undefined});return {status:r.status,data:await r.json()}};
  assert.equal((await fetch(broker.base+'/state')).status,401);
  assert.equal((await fetch(broker.base+'/state',{headers:{Authorization:'Bearer '+broker.human,Origin:'https://untrusted.example'}})).status,403);
  assert.equal((await request('/control',{owner:'human'})).status,403);
  assert.equal((await request('/decision',{id:'fake',revision:0,allow:true})).status,403);
  assert.equal((await request('/propose',{type:'goto',url:'https://example.com'})).status,409);
  if(process.env.DESK_LIVE_CODEX==='1'){
   await require('./native_live.cjs').nativeTurn(broker,review,temp);
   assert.equal(fs.existsSync(path.join(temp,'native-marker.txt')),false);
  }
  const {dispatchClaude}=require('./claude.cjs');
  for(const allow of [true,false]){
   let response;
   const incoming={type:'control_request',request_id:'claude-fixture-'+allow,request:{subtype:'can_use_tool',tool_name:'Bash',tool_use_id:'fixture',input:{command:'Claude review '+allow}}};
   const handling=dispatchClaude(incoming,broker,m=>response=m);
   incoming.request.input.command='Changed after review';
   await review.reload();
   await review.locator('article').filter({hasText:'Claude review '+allow}).getByRole('button',{name:allow?'Approve once':'Decline',exact:true}).click();
   await handling;
   assert.equal(response.response.request_id,incoming.request_id);
   assert.equal(response.response.response.behavior,allow?'allow':'deny');
   if(allow)assert.equal(response.response.response.updatedInput.command,'Claude review '+allow);
  }
  let unknown;
  await dispatchClaude({type:'control_request',request_id:'unknown',request:{subtype:'can_use_tool',tool_name:'Unregistered'}},broker,m=>unknown=m);
  assert.equal(unknown.response.response.behavior,'deny');
  const runtimeRequest={method:'item/commandExecution/requestApproval',params:{threadId:'fixture-thread',turnId:'fixture-turn',itemId:'fixture-item',command:'write fixture only',cwd:temp}};
  const nativeAccepted=broker.nativeApproval(runtimeRequest);
  await review.reload();await review.locator('article').filter({hasText:'write fixture only'}).getByRole('button',{name:'Approve once',exact:true}).click();
  assert.deepEqual(await nativeAccepted,{decision:'accept'});
  const nativeDenied=broker.nativeApproval({...runtimeRequest,params:{...runtimeRequest.params,command:'decline fixture'}});
  await review.reload();await review.locator('article').filter({hasText:'decline fixture'}).getByRole('button',{name:'Decline',exact:true}).click();
  assert.deepEqual(await nativeDenied,{decision:'decline'});
  assert.deepEqual(await broker.nativeApproval({method:'unknown'}),{decision:'decline'});
  // Approve using the actual review page, not the agent endpoint.
  async function approve(payload,decline=false){
   const a=(await request('/propose',payload)).data;
   await review.reload();
   const card=review.locator('article').filter({has:review.locator('pre').filter({hasText:JSON.stringify(payload,null,2)})}).first();
   await card.getByRole('button',{name:decline?'Decline':'Approve once',exact:true}).click();
   await review.waitForTimeout(100);
   return a;
  }
  async function action(payload){
   const a=await approve(payload);const r=await request('/execute',{id:a.id,revision:a.revision});assert.equal(r.status,200,JSON.stringify(r));return {a,...r};
  }
  const denied=await approve({type:'goto',url:origin+'/apply/step1'},true);
  assert.equal((await request('/execute',{id:denied.id,revision:denied.revision})).status,409);
  await action({type:'goto',url:origin+'/apply/step1'});
  await action({type:'fill',selector:'#full_name',value:'Sample Candidate'});
  await action({type:'fill',selector:'#email',value:'sample@example.test'});
  await action({type:'fill',selector:'#phone',value:'+971500000000'});
  // Take control, reject old input, correct through the review UI, hand back.
  const stale=(await request('/propose',{type:'fill',selector:'#full_name',value:'Stale'})).data;
  await review.getByRole('button',{name:'Take control',exact:true}).click();
  await review.getByRole('status').filter({hasText:'human'}).waitFor();
  assert.equal((await request('/execute',{id:stale.id,revision:stale.revision})).status,409);
  await review.locator('#value').fill('Human corrected candidate');
  await review.getByRole('button',{name:'Review correction'}).click();
  await review.locator('article').filter({hasText:'Human corrected candidate'}).getByRole('button',{name:'Approve once',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('#full_name').value==='Human corrected candidate');
  await review.getByRole('button',{name:'Hand back',exact:true}).click();
  await review.getByRole('status').filter({hasText:'agent'}).waitFor();
  await action({type:'upload'});
  let result=await action({type:'click',selector:'button:has-text("Next")'});
  assert.match(result.data.text,/Your CV upload did not complete/);
  await action({type:'upload'});
  await action({type:'click',selector:'button:has-text("Next")'});
  for(const [selector,value] of [['#q_notice','1 month'],['#q_visa','No'],['#q_why','I enjoy coordinating project delivery.']])await action({type:'fill',selector,value});
  await action({type:'click',selector:'button:has-text("Review")'});
  assert.match(await page.locator('body').innerText(),/Human corrected candidate/);
  result=await action({type:'click',selector:'button:has-text("Submit application")'});
  assert.match(result.data.text,/MOCK-0001/);
  assert.equal((await request('/execute',{id:result.a.id,revision:result.a.revision})).status,409);
  const events=fs.readFileSync(log,'utf8').trim().split('\n').map(JSON.parse);
  assert.equal(events.filter(x=>x.event==='submitted').length,1);
  assert.equal(events.filter(x=>x.event==='upload').length,2);
  assert.equal(events.find(x=>x.event==='submitted').answers.full_name,'Human corrected candidate');
  await review.getByRole('button',{name:'Disconnect',exact:true}).click();
  const stopped=await approveAfterDisconnect();
  async function approveAfterDisconnect(){return request('/execute',{id:result.a.id,revision:result.a.revision})}
  assert.equal(stopped.status,409);
 }finally{
  if(broker)await broker.close();if(uiBrowser)await uiBrowser.close();if(browser)await browser.close();
  ats.kill();await new Promise(r=>ats.exitCode!==null?r():ats.once('exit',r));
  fs.rmSync(temp,{recursive:true,force:true,maxRetries:10,retryDelay:200});
 }
});
