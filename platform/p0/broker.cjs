const http=require('node:http'),fs=require('node:fs'),path=require('node:path');
const {Gate,token}=require('./gate.cjs');
async function createBroker(page,origin,attachment){
 const gate=new Gate(),human=token(),agent=token();let stopped=false,lease=Date.now();
 const allowedOrigin=new URL(origin).origin;
 await page.context().route('**/*',route=>new URL(route.request().url()).origin===allowedOrigin?route.continue():route.abort());
 const publicState=()=>({owner:gate.owner,revision:gate.revision,url:page.url(),pending:[...gate.pending.values()].map(a=>structuredClone(a))});
 const execute=async p=>{
  if(stopped)throw Error('Disconnected');
  if(p.type==='goto'){const u=new URL(p.url);if(u.origin!==allowedOrigin)throw Error('Origin forbidden');await page.goto(u.href)}
  else if(p.type==='fill'){await page.locator(p.selector).fill(p.value)}
  else if(p.type==='upload'){await page.locator('#cv').setInputFiles(attachment)}
  else if(p.type==='click'){await page.locator(p.selector).click()}
  else throw Error('Unsupported action');
  return {url:page.url(),text:await page.locator('body').innerText()};
 };
 function validate(p){
  if(!p||typeof p!=='object')throw Error('Action required');
  const valid=p.type==='goto'?typeof p.url==='string'&&new URL(p.url).origin===allowedOrigin:
    p.type==='fill'?['#full_name','#email','#phone','#q_notice','#q_visa','#q_why'].includes(p.selector)&&typeof p.value==='string'&&p.value.length<=1000:
    p.type==='upload'||p.type==='click'&&['button:has-text("Next")','button:has-text("Review")','button:has-text("Submit application")'].includes(p.selector);
  if(!valid)throw Error('Unsupported action');
 }
 const server=http.createServer(async(req,res)=>{
  res.setHeader('Cache-Control','no-store');res.setHeader('X-Content-Type-Options','nosniff');res.setHeader('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'");
  const reply=(code,data)=>{res.writeHead(code,{'Content-Type':'application/json'});res.end(JSON.stringify(data))};
  try{
   if(req.headers.host!==new URL(base).host)return reply(403,{error:'Host denied'});
   if(req.headers.origin&&req.headers.origin!==base)return reply(403,{error:'Origin denied'});
   if(req.method==='GET'&&['/','/ui.js','/ui.css'].includes(req.url)){
    const file={'/':'review.html','/ui.js':'ui.js','/ui.css':'ui.css'}[req.url];res.setHeader('Content-Type',file.endsWith('.html')?'text/html':file.endsWith('.js')?'text/javascript':'text/css');return res.end(fs.readFileSync(path.join(__dirname,file)))
   }
   const auth=req.headers.authorization;
   const actor=auth==='Bearer '+human?'human':auth==='Bearer '+agent?'agent':null;
   if(!actor)return reply(401,{error:'Session required'});
   if(actor==='human')lease=Date.now();
   if(req.method==='GET'&&req.url==='/state')return reply(200,publicState());
   if(req.method==='GET'&&req.url==='/frame'&&actor==='human'){
    const b=await gate.serialize(()=>page.screenshot());res.setHeader('Content-Type','image/png');return res.end(b)
   }
   let raw='';for await(const chunk of req){raw+=chunk;if(raw.length>16384)return reply(413,{error:'Too large'})}
   const body=JSON.parse(raw||'{}');
   if(req.method!=='POST')return reply(405,{error:'Method denied'});
   if(req.url==='/propose'){validate(body);return reply(200,gate.propose(body))}
   if(actor==='human'&&req.url==='/decision')return reply(200,gate.decision(body.id,body.revision,body.allow===true));
   if(actor==='human'&&req.url==='/control')return reply(200,{revision:await gate.take(body.owner)});
   if(actor==='human'&&req.url==='/disconnect'){stopped=true;await gate.take('human');return reply(200,{disconnected:true})}
   if(req.url==='/execute'){
    if(stopped||Date.now()-lease>10000)throw Error('Review session unavailable');
    return reply(200,await gate.run(body.id,body.revision,actor,execute))
   }
   return reply(403,{error:'Capability denied'});
  }catch(e){reply(409,{error:e.message})}
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const base='http://127.0.0.1:'+server.address().port;
 async function nativeApproval(request){
  if(request.method!=='item/commandExecution/requestApproval')return {decision:'decline'};
  const p=request.params||{};
  if(p.additionalPermissions||p.networkApprovalContext)return {decision:'decline'};
  if(!p.threadId||!p.turnId||!p.itemId||!p.command)return {decision:'decline'};
  const a=gate.propose({type:'runtime-command',threadId:p.threadId,turnId:p.turnId,itemId:p.itemId,command:p.command,cwd:p.cwd||'',reason:p.reason||''});
  const deadline=Date.now()+60000;
  while(!stopped&&Date.now()<deadline&&Date.now()-lease<=10000){
   const current=gate.pending.get(a.id);
   if(current.status==='approved'){
    try{await gate.run(a.id,a.revision,'agent',async()=>{});return {decision:'accept'}}catch{return {decision:'decline'}}
   }
   if(current.status!=='pending')return {decision:'decline'};
   await new Promise(r=>setTimeout(r,50));
  }
  const current=gate.pending.get(a.id);if(current&&current.status==='pending')current.status='cancelled';
  return {decision:'decline'};
 }
 return {nativeApproval,base,human,agent,gate,url:base+'/#'+human,close:()=>new Promise(r=>server.close(r))};
}
module.exports={createBroker};
