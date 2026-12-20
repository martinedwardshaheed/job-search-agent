const {test}=require('node:test'),assert=require('node:assert/strict');
const {Gate}=require('./gate.cjs');
test('immutable decisions, ownership, stale revisions and replay',async()=>{
 const g=new Gate(),payload={type:'fill',value:'Approved'};const a=g.propose(payload);payload.value='Changed';
 g.decision(a.id,a.revision,true);
 let seen;
 await g.run(a.id,a.revision,'agent',async p=>{seen=p.value});
 assert.equal(seen,'Approved');
 await assert.rejects(g.run(a.id,a.revision,'agent',()=>assert.fail('replay')));
 const b=g.propose({type:'click'});g.decision(b.id,b.revision,true);
 await g.take('human');
 await assert.rejects(g.run(b.id,b.revision,'agent',()=>assert.fail('old owner')));
 assert.throws(()=>g.decision(b.id,b.revision,true));
});
test('pause acknowledges after active input, cancels queued old input',async()=>{
 const g=new Gate(),a=g.propose({}),b=g.propose({});g.decision(a.id,0,true);g.decision(b.id,0,true);
 let release;const lock=new Promise(r=>release=r),order=[];
 const active=g.run(a.id,0,'agent',async()=>{order.push('start');await lock;order.push('done')});
 await new Promise(r=>setImmediate(r));
 const queued=g.run(b.id,0,'agent',()=>assert.fail('queued agent write'));
 const queuedCheck=assert.rejects(queued);const pause=g.take('human');
 release();await active;await pause;await queuedCheck;assert.deepEqual(order,['start','done']);assert.equal(g.owner,'human');
});
