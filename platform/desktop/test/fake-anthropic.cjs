// A loopback stand-in for the Claude API: GET /v1/models (free) and POST /v1/messages (metered).
const http=require('node:http');
const KEY='sk-ant-test-0123456789abcdefWXYZ';
function fakeAnthropic(mode={}){
 const calls=[];
 const server=http.createServer((req,res)=>{
  let body='';req.on('data',c=>body+=c);req.on('end',()=>{
   const json=(status,obj,headers={})=>{res.writeHead(status,{'Content-Type':'application/json',...headers});res.end(JSON.stringify(obj))};
   // The SDK (1.x) sends the key as a Bearer token; older clients use x-api-key. Either names the credential.
   const key=req.headers['x-api-key']??((req.headers.authorization||'').replace(/^Bearer /,'')||null);
   calls.push({method:req.method,path:req.url,key,version:req.headers['anthropic-version']??null,body:body?JSON.parse(body):null});
   if(mode.status)return json(mode.status,{type:'error',error:{type:mode.status===429?'rate_limit_error':'error',message:'fake'}},mode.status===429?{'retry-after':'0'}:{});
   if(key!==KEY)return json(401,{type:'error',error:{type:'authentication_error',message:'invalid x-api-key'}});
   if(req.method==='GET'&&req.url.startsWith('/v1/models'))
    return json(200,{data:['claude-opus-5-5','claude-sonnet-5-5','claude-haiku-5-5'].map(id=>({type:'model',id,display_name:id,created_at:'2026-01-01T00:00:00Z'})),has_more:false,first_id:'claude-opus-5-5',last_id:'claude-haiku-5-5'});
   if(req.method==='POST'&&req.url==='/v1/messages'){
    const b=JSON.parse(body);
    return json(200,{id:'msg_fake',type:'message',role:'assistant',model:b.model,content:[{type:'text',text:'THE_DESK_OK'}],stop_reason:mode.refuse?'refusal':'end_turn',stop_sequence:null,
     usage:{input_tokens:20,output_tokens:12,cache_creation_input_tokens:0,cache_read_input_tokens:0,cache_creation:{ephemeral_5m_input_tokens:0,ephemeral_1h_input_tokens:0},inference_geo:mode.geo??'global',server_tool_use:null,service_tier:'standard'}});
   }
   json(404,{type:'error',error:{type:'not_found_error',message:'unknown'}});
  });
 });
 return new Promise(r=>server.listen(0,'127.0.0.1',()=>r({base:`http://127.0.0.1:${server.address().port}`,calls,mode,close:()=>new Promise(c=>server.close(c))})));
}
module.exports={fakeAnthropic,KEY};
