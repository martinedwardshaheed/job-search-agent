/** Native command approval adapter. Caller owns sign-in and a fixture thread. */
async function dispatchApproval(message,broker,send){
 if(!message.method||message.id===undefined)return false;
 if(message.method==='item/commandExecution/requestApproval'){
  const result=await broker.nativeApproval(message);
  send({id:message.id,result});
 }else{
  send({id:message.id,error:{code:-32601,message:'Not enabled in P0'}});
 }
 return true;
}
module.exports={dispatchApproval};
