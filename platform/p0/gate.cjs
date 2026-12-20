const {randomBytes,randomUUID}=require('node:crypto');
class Gate {
 constructor(){this.owner='agent';this.revision=0;this.pending=new Map();this.tail=Promise.resolve()}
 serialize(fn){const p=this.tail.then(fn);this.tail=p.catch(()=>{});return p}
 propose(payload){const id=randomUUID();const entry={id,revision:this.revision,payload:structuredClone(payload),status:'pending'};this.pending.set(id,entry);return structuredClone(entry)}
 decision(id,revision,allow){const a=this.pending.get(id);if(!a||a.revision!==revision||revision!==this.revision||a.status!=='pending')throw Error('Stale decision');a.status=allow?'approved':'denied';return structuredClone(a)}
 take(owner){if(!['agent','human'].includes(owner))return Promise.reject(Error('Invalid owner'));const revision=++this.revision;for(const a of this.pending.values())if(['pending','approved'].includes(a.status))a.status='cancelled';return this.serialize(()=>{this.owner=owner;return revision})}
 run(id,revision,actor,fn){return this.serialize(async()=>{const a=this.pending.get(id);if(this.owner!==actor||revision!==this.revision||!a||a.revision!==revision||a.status!=='approved')throw Error('Action not authorized');a.status='consumed';return fn(structuredClone(a.payload))})}
}
const token=()=>randomBytes(32).toString('hex');
module.exports={Gate,token};
