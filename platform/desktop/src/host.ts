import {spawnSync} from 'node:child_process';
import {randomUUID} from 'node:crypto';
import path from 'node:path';
import {mkdirSync} from 'node:fs';
import type {CommandType, Snapshot, JournalEvent} from './contracts';
export class Host {
 private locked=false;
 private worker=path.resolve(__dirname,'../../persistence/journal.py');
 constructor(private databasePath:string,private pythonExe=process.env.DESK_PYTHON||'python'){
  mkdirSync(path.dirname(databasePath),{recursive:true});this.call({op:'recover'});
 }
 private call(request:unknown):any{
  const p=spawnSync(this.pythonExe,[this.worker,this.databasePath],{input:JSON.stringify(request),encoding:'utf8',timeout:15000,windowsHide:true,maxBuffer:1024*1024});
  let data;try{data=JSON.parse(p.stdout||'')}catch{throw Error('JOURNAL_UNAVAILABLE')}
  if(!data.ok)throw Error(data.error||'JOURNAL_ERROR');return data.result;
 }
 snapshot():Snapshot{return {...this.call({op:'snapshot'}),locked:this.locked}}
 command(type:CommandType,runId:string|null,expectedRevision:number):Snapshot{
  if(this.locked)throw Error('SESSION_LOCKED');
  return {...this.call({op:'command',command:{requestId:randomUUID(),runId,expectedRevision,type}}),locked:this.locked};
 }
 replay(runId:string,after:number):JournalEvent[]{return this.call({op:'replay',runId,after})}
 setLocked(locked:boolean):void{
  if(locked&&!this.locked){
   const state=this.snapshot();
   if(state.run?.status==='running')this.command('run.pause',state.run.id,state.run.revision);
  }
  this.locked=locked;
 }
}
