const key=location.hash.slice(1)||sessionStorage.getItem('desk-review');if(key)sessionStorage.setItem('desk-review',key);history.replaceState(null,'',location.pathname);let state;
async function api(url,body){const r=await fetch(url,{method:body?'POST':'GET',headers:{Authorization:'Bearer '+key,...body?{'Content-Type':'application/json'}:{}},body:body?JSON.stringify(body):undefined});const data=await r.json();if(!r.ok)throw Error(data.error);return data}
function error(e){document.querySelector('#status').textContent=e.message}
async function refresh(){
 try{state=await api('/state');document.querySelector('#status').textContent='Control Â· '+state.owner+' Â· revision '+state.revision;document.querySelector('#url').textContent=state.url;
 const root=document.querySelector('#cards');root.replaceChildren();
 for(const a of state.pending.filter(a=>a.status==='pending'||a.status==='approved')){
  const card=document.createElement('article'),pre=document.createElement('pre');pre.textContent=JSON.stringify(a.payload,null,2);card.append(pre);
  for(const allow of [true,false]){const b=document.createElement('button');b.textContent=allow?'Approve once':'Decline';b.onclick=async()=>{b.disabled=true;try{await api('/decision',{id:a.id,revision:a.revision,allow});if(allow&&state.owner==='human'&&a.payload.type!=='runtime-command')await api('/execute',{id:a.id,revision:a.revision});await refresh()}catch(e){error(e)}};card.append(b)}root.append(card)
 }
 const r=await fetch('/frame',{headers:{Authorization:'Bearer '+key}});if(r.ok){const img=document.querySelector('#frame'),old=img.src;img.src=URL.createObjectURL(await r.blob());if(old.startsWith('blob:'))URL.revokeObjectURL(old)}
 }catch(e){error(e)}
}
for(const owner of ['human','agent'])document.getElementById(owner).onclick=async()=>{try{await api('/control',{owner});await refresh()}catch(e){error(e)}};
document.querySelector('#disconnect').onclick=async()=>{try{await api('/disconnect',{});clearInterval(interval);document.querySelector('#status').textContent='Disconnected'}catch(e){error(e)}};
document.querySelector('#edit').onsubmit=async e=>{e.preventDefault();try{await api('/propose',{type:'fill',selector:document.querySelector('#field').value,value:document.querySelector('#value').value});await refresh()}catch(e){error(e)}};
refresh();const interval=setInterval(refresh,1500);
