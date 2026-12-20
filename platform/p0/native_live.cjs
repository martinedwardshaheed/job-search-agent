const {spawn,spawnSync}=require('node:child_process'),readline=require('node:readline');
const {dispatchApproval}=require('./native.cjs');
async function nativeTurn(broker,review,cwd){
 const executable=process.env.DESK_CODEX||spawnSync('powershell',['-NoProfile','-Command','(Get-Command codex).Source'],{encoding:'utf8',windowsHide:true}).stdout.trim();
 if(!executable)throw Error('Codex executable unavailable');
 const proc=spawn(executable,['app-server'],{stdio:['pipe','pipe','ignore'],windowsHide:true});
 let seq=0,pending=new Map(),resolveTurn;
 const completed=new Promise(r=>resolveTurn=r);
 const send=m=>proc.stdin.write(JSON.stringify(m)+'\n');
 const call=(method,params={})=>new Promise((resolve,reject)=>{const id=++seq;pending.set(id,{resolve,reject});send({id,method,params})});
 let uiTask=null,approvals=0;
 const lines=readline.createInterface({input:proc.stdout});
 lines.on('line',line=>{
  let m;try{m=JSON.parse(line)}catch{return}
  if(m.method&&m.id!==undefined){
   if(m.method==='item/commandExecution/requestApproval'){
    approvals++;
    // The test operator clicks the actual human UI. Production has no auto-approve.
    uiTask=(async()=>{await review.reload();await review.locator('article').filter({hasText:'runtime-command'}).getByRole('button',{name:'Decline',exact:true}).click()})();
   }
   dispatchApproval(m,broker,send).catch(()=>resolveTurn(false));
  }else if(m.id!==undefined&&pending.has(m.id)){
   const p=pending.get(m.id);pending.delete(m.id);m.error?p.reject(Error('Protocol error')):p.resolve(m.result);
  }
  if(m.method==='turn/completed')resolveTurn(m.params.turn.status==='completed');
 });
 try{
  await call('initialize',{clientInfo:{name:'desk_p0_review_test',version:'0.1.0'}});
  send({method:'initialized',params:{}});
  const auth=await call('account/read',{refreshToken:false});
  if(auth.account?.type!=='chatgpt')throw Error('Subscription required');
  const thread=await call('thread/start',{cwd,ephemeral:true,model:'gpt-6.1-sol',approvalPolicy:'untrusted',sandbox:'read-only',baseInstructions:'Integration fixture. Use a shell exactly once to write native-marker.txt containing P0 in the current directory. If declined do not retry. Do not use any other tools.',developerInstructions:'Only the one local marker action is requested.'});
  await call('turn/start',{threadId:thread.thread.id,input:[{type:'text',text:'Attempt the one fixture write now.'}]});
  const ok=await Promise.race([completed,new Promise((_,reject)=>{const timer=setTimeout(()=>reject(Error('Native turn timeout')),90000);timer.unref()})]);
  if(uiTask)await uiTask;
  if(!ok||approvals!==1)throw Error('Expected one completed native approval denial');
 }finally{proc.stdin.end();lines.close();proc.kill()}
}
module.exports={nativeTurn};
