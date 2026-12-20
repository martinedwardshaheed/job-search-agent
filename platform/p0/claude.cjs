/** Claude stream-json permission adapter. Native permissions remain separate from candidate consent. */
async function dispatchClaude(message,broker,send){
 if(message.type!=='control_request')return false;
 const request=structuredClone(message.request||{}),id=message.request_id;
 if(typeof id!=='string')return false;
 let allowed=false;
 if(request.subtype==='can_use_tool'&&request.tool_name==='Bash'&&typeof request.input?.command==='string'){
  const decision=await broker.nativeApproval({method:'item/commandExecution/requestApproval',params:{
   threadId:'claude-native',turnId:id,itemId:request.tool_use_id||id,
   command:request.input.command,cwd:request.cwd||'',reason:'Claude Code requests a Bash command'}});
  allowed=decision.decision==='accept';
 }
 send({type:'control_response',response:{subtype:'success',request_id:id,response:allowed?
  {behavior:'allow',updatedInput:structuredClone(request.input)}:{behavior:'deny',message:'Declined by the Desk reviewer'}}});
 return true;
}
module.exports={dispatchClaude};
