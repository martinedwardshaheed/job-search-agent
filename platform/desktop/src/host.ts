import {spawn,spawnSync, type ChildProcess} from 'node:child_process';
import {randomUUID} from 'node:crypto';
import path from 'node:path';
import {mkdirSync} from 'node:fs';
import type {CommandType, Snapshot, JournalEvent,Provider,RuntimeAction,RuntimeSnapshot,PracticeAction,PracticeSnapshot,PracticeHistory,StoreAction,StoreSnapshot} from './contracts';
import {PracticeController,PRACTICE_MODES,type PracticeMode} from './practice';
import {GmailConnector,MemoryVault,endpointsFrom,type Vault} from './gmail';
import type {GmailAction,GmailSnapshot,CalendarAction,CalendarSnapshot,DriveAction,DriveSnapshot,DraftsAction,DraftsSnapshot,DraftInput,DraftLogEntry,PhoneAction,PhoneSnapshot,PhoneStatus,ApiAction,ApiSnapshot,ApiUsageEntry} from './contracts';
import {CalendarConnector} from './calendar';
import {DriveConnector} from './drive';
import {DraftsConnector} from './drafts';
import {PhoneServer} from './phone';
import {ApiBilling} from './billing';
import {deriveToday} from './today';
import {apisFrom} from './google';
/** Each Google capability has its own grant and vault file. */
export type VaultFor=(provider:'calendar'|'drive'|'drafts'|'phone'|'anthropic-api')=>Vault;
export class Host {
 private locked=false;
 private runtimeChild:ChildProcess|null=null;
 private runtimeGeneration=0;
 private runtimeWorker=path.resolve(__dirname,'../../persistence/runtime_worker.py');
 private worker=path.resolve(__dirname,'../../persistence/journal.py');
 private practiceController:PracticeController|null=null;
 private gmailConnector:GmailConnector|null=null;
 private calendarConnector:CalendarConnector|null=null;
 private driveConnector:DriveConnector|null=null;
 private draftsConnector:DraftsConnector|null=null;
 private phoneServer:PhoneServer|null=null;
 private apiBilling:ApiBilling|null=null;
 /** What the store's startup check found. In 'newer' mode only store operations run. */
 private storeHealth:StoreSnapshot;
 constructor(private databasePath:string,private pythonExe=process.env.DESK_PYTHON||'python',private gmailVault:Vault=new MemoryVault(),private openExternal:(url:string)=>Promise<void>=async()=>{throw Error('GMAIL_BROWSER_UNAVAILABLE')},private vaultFor:VaultFor=()=>new MemoryVault()){
  mkdirSync(path.dirname(databasePath),{recursive:true});
  this.storeHealth=this.call({op:'store.startup'});
  if(this.storeHealth.status!=='newer')this.reopen();
 }
 /** The practice controller, created on first use. Its mode is a host startup option only. */
 private reopen():void{this.call({op:'recover'});this.runtimeSync({op:'restore'})}
 private practiceHost():PracticeController{
  if(!this.practiceController){
   if(this.storeHealth.status==='newer')throw Error('STORE_NEWER_VERSION');
   const mode=(process.env.DESK_PRACTICE_MODE||'approve_each_phase') as PracticeMode;
   if(!PRACTICE_MODES.includes(mode))throw Error('INVALID_MODE');
   this.practiceController=new PracticeController({repo:path.resolve(__dirname,'../../..'),python:this.pythonExe,dataDir:path.dirname(this.databasePath),mode,store:(request)=>this.call(request)});
   this.practiceController.recover();
  }
  return this.practiceController;
 }
 private call(request:unknown):any{
  const op=String((request as {op?:unknown})?.op??'');
  if(this.storeHealth?.status==='newer'&&!op.startsWith('store.'))throw Error('STORE_NEWER_VERSION');
  const p=spawnSync(this.pythonExe,[this.worker,this.databasePath],{input:JSON.stringify(request),encoding:'utf8',timeout:15000,windowsHide:true,maxBuffer:1024*1024});
  let data;try{data=JSON.parse(p.stdout||'')}catch{throw Error('JOURNAL_UNAVAILABLE')}
  if(!data.ok)throw Error(data.error||'JOURNAL_ERROR');return data.result;
 }
 private runtimeSync(request:unknown):RuntimeSnapshot{
  if(this.storeHealth.status==='newer')throw Error('STORE_NEWER_VERSION');
  const p=spawnSync(this.pythonExe,[this.runtimeWorker,this.databasePath],{input:JSON.stringify(request),encoding:'utf8',timeout:15000,windowsHide:true,maxBuffer:1024*1024});
  if(p.status!==0)throw Error('RUNTIME_UNAVAILABLE');
  try{return {...JSON.parse(p.stdout),busy:this.runtimeChild!==null}}catch{throw Error('RUNTIME_UNAVAILABLE')}
 }
 runtimes():RuntimeSnapshot{return this.runtimeSync({op:'snapshot'})}
 cancelRuntime():void{
  this.runtimeGeneration++;
  const child=this.runtimeChild;
  if(child?.pid){
   if(process.platform==='win32')spawnSync('taskkill',['/PID',String(child.pid),'/T','/F'],{windowsHide:true,stdio:'ignore'});
   else {try{process.kill(-child.pid,'SIGTERM')}catch{child.kill()}}
  }
 }
 async runtime(action:RuntimeAction,provider:Provider):Promise<RuntimeSnapshot>{
  if(!['refresh','disconnect','check'].includes(action)||!['codex','claude'].includes(provider))throw Error('INVALID_REQUEST');
  if(this.locked)throw Error('SESSION_LOCKED');
  if(this.runtimeChild)throw Error('RUNTIME_BUSY');
  const generation=this.runtimeGeneration;
  return new Promise((resolve,reject)=>{
   const child=spawn(this.pythonExe,[this.runtimeWorker,this.databasePath],{windowsHide:true,detached:process.platform!=='win32',stdio:['pipe','pipe','ignore']});
   this.runtimeChild=child;let output='';let expired=false;
   const timer=setTimeout(()=>{expired=true;this.cancelRuntime()},120000);
   child.stdout.on('data',b=>{output+=b.toString();if(output.length>1024*1024)this.cancelRuntime()});
   child.on('error',()=>{clearTimeout(timer);this.runtimeChild=null;reject(Error('RUNTIME_UNAVAILABLE'))});
   child.on('close',code=>{
    clearTimeout(timer);this.runtimeChild=null;
    if(generation!==this.runtimeGeneration){try{this.runtimeSync({op:'restore'})}catch{}reject(Error(expired?'RUNTIME_TIMEOUT':'RUNTIME_CANCELLED'));return}
    if(code!==0){reject(Error('RUNTIME_UNAVAILABLE'));return}
    try{resolve({...JSON.parse(output),busy:false})}catch{reject(Error('RUNTIME_UNAVAILABLE'))}
   });
   child.stdin.on('error',()=>{});
   child.stdin.end(JSON.stringify({op:action,provider,requestId:randomUUID()}));
  });
 }
 /** Read-only Gmail. Client ID and (test-only, loopback) endpoints are host startup options. */
 private gmailHost():GmailConnector{
  if(!this.gmailConnector){
   const endpoints=endpointsFrom(process.env.DESK_GOOGLE_ENDPOINTS);
   const auth=endpoints.auth;
   this.gmailConnector=new GmailConnector({clientId:process.env.DESK_GOOGLE_CLIENT_ID||null,clientSecret:process.env.DESK_GOOGLE_CLIENT_SECRET||null,endpoints,vault:this.gmailVault,
    // Only Google's authorization page (or the loopback test page) is ever opened.
    open:(url)=>{if(!url.startsWith(auth+'?'))throw Error('GMAIL_CONFIG_INVALID');return this.openExternal(url)}});
  }
  return this.gmailConnector;
 }
 gmail():GmailSnapshot{return this.gmailHost().snapshot()}
 async gmailAction(action:GmailAction):Promise<GmailSnapshot>{
  if(this.locked&&!['cancel','disconnect','revoke'].includes(action))throw Error('SESSION_LOCKED');
  return this.gmailHost().act(action);
 }
 cancelGmail():void{this.gmailConnector?.cancel();this.calendarConnector?.cancel();this.driveConnector?.cancel();this.draftsConnector?.cancel()}
 /** Read-only Calendar (P7): same client ID, its own consent and vault file. */
 private calendarHost():CalendarConnector{
  if(!this.calendarConnector){
   const apis=apisFrom(process.env.DESK_GOOGLE_ENDPOINTS);
   this.calendarConnector=new CalendarConnector({clientId:process.env.DESK_GOOGLE_CLIENT_ID||null,clientSecret:process.env.DESK_GOOGLE_CLIENT_SECRET||null,
    endpoints:{auth:apis.auth,token:apis.token,revoke:apis.revoke,calendar:apis.calendar},vault:this.vaultFor('calendar'),
    open:(url)=>{if(!url.startsWith(apis.auth+'?'))throw Error('CALENDAR_CONFIG_INVALID');return this.openExternal(url)}});
  }
  return this.calendarConnector;
 }
 calendar():CalendarSnapshot{return this.calendarHost().snapshot()}
 /** Drive copies of The Desk's own backups (P8). Downloads are validated by the store before they count. */
 private driveHost():DriveConnector{
  if(!this.driveConnector){
   const apis=apisFrom(process.env.DESK_GOOGLE_ENDPOINTS);
   this.driveConnector=new DriveConnector({clientId:process.env.DESK_GOOGLE_CLIENT_ID||null,clientSecret:process.env.DESK_GOOGLE_CLIENT_SECRET||null,
    endpoints:{auth:apis.auth,token:apis.token,revoke:apis.revoke,drive:apis.drive},vault:this.vaultFor('drive'),
    open:(url)=>{if(!url.startsWith(apis.auth+'?'))throw Error('DRIVE_CONFIG_INVALID');return this.openExternal(url)},
    backupsDir:path.join(path.dirname(this.databasePath),'backups'),
    importBackup:(name,tmp)=>{this.call({op:'store.import',name,tmp})}});
  }
  return this.driveConnector;
 }
 drive():DriveSnapshot{return this.driveHost().snapshot()}
 /** Approved Gmail drafts (P9): the person approves the exact message; the Desk never sends. */
 private draftsHost():DraftsConnector{
  if(!this.draftsConnector){
   const apis=apisFrom(process.env.DESK_GOOGLE_ENDPOINTS);
   this.draftsConnector=new DraftsConnector({clientId:process.env.DESK_GOOGLE_CLIENT_ID||null,clientSecret:process.env.DESK_GOOGLE_CLIENT_SECRET||null,
    endpoints:{auth:apis.auth,token:apis.token,revoke:apis.revoke,gmail:apis.gmail},vault:this.vaultFor('drafts'),
    open:(url)=>{if(!url.startsWith(apis.auth+'?'))throw Error('DRAFTS_CONFIG_INVALID');return this.openExternal(url)},
    record:(entry)=>{this.call({op:'drafts.record',...entry})}});
  }
  return this.draftsConnector;
 }
 drafts():DraftsSnapshot{return this.draftsHost().snapshot()}
 async draftsAction(action:DraftsAction,arg?:DraftInput|string):Promise<DraftsSnapshot>{
  if(this.locked&&!['cancel','discard','disconnect','revoke'].includes(action))throw Error('SESSION_LOCKED');
  return this.draftsHost().act(action,arg);
 }
 /** Phone view (P10). Only Today's titles, computed here from current state, without starting anything. */
 private phoneHost():PhoneServer{
  return this.phoneServer??=new PhoneServer({vault:this.vaultFor('phone'),bind:process.env.DESK_PHONE_BIND==='127.0.0.1'?'127.0.0.1':undefined,
   status:()=>this.phoneStatus()});
 }
 phoneStatus():PhoneStatus{
  const updated=new Date().toISOString();
  if(this.locked)return {locked:true,updated,items:[]};
  const quiet=<T,>(f:()=>T):T|null=>{try{return f()}catch{return null}};
  const items=deriveToday(this.practiceController?.snapshot()??null,quiet(()=>this.practiceHistory()),quiet(()=>this.gmail()),quiet(()=>this.runtimes()),
   quiet(()=>this.calendar()),Date.now(),quiet(()=>this.drafts()));
  return {locked:false,updated,items:items.map(({kind,title})=>({kind,title}))};
 }
 phone():PhoneSnapshot{return this.phoneHost().snapshot()}
 async phoneAction(action:PhoneAction,arg?:string):Promise<PhoneSnapshot>{
  const p=this.phoneHost();
  if(this.locked&&!['stop','revoke','reset'].includes(action))throw Error('SESSION_LOCKED');
  if(action==='start')return p.start();
  if(action==='stop')return p.stop();
  if(action==='code')return p.newCode();
  if(action==='revoke')return p.revoke(String(arg));
  if(action==='reset')return p.reset();
  throw Error('INVALID_REQUEST');
 }
 /** Opt-in API key and metering (P11). The test base URL must be loopback. */
 private billingHost():ApiBilling{
  const base=process.env.DESK_ANTHROPIC_BASE_URL;
  if(base&&!/^http:\/\/127\.0\.0\.1:\d+$/.test(base))throw Error('API_CONFIG_INVALID');
  return this.apiBilling??=new ApiBilling({vault:this.vaultFor('anthropic-api'),baseURL:base||undefined,
   record:(entry)=>{this.call({op:'api.record',...entry})},
   month:()=>this.call({op:'api.month'}),
   recent:()=>(this.call({op:'api.list'}) as {usage:ApiUsageEntry[]}).usage});
 }
 api():ApiSnapshot{return this.billingHost().snapshot()}
 async apiAction(action:ApiAction,arg?:string|number):Promise<ApiSnapshot>{
  if(this.locked&&action!=='forget')throw Error('SESSION_LOCKED');
  return this.billingHost().act(action,arg);
 }
 async closePhone():Promise<void>{await this.phoneServer?.stop()}
 draftLog():DraftLogEntry[]{return (this.call({op:'drafts.list'}) as {drafts:DraftLogEntry[]}).drafts}
 async driveAction(action:DriveAction,arg?:string):Promise<DriveSnapshot>{
  if(this.locked&&!['cancel','disconnect','revoke'].includes(action))throw Error('SESSION_LOCKED');
  if(action==='upload'&&this.storeHealth.status==='newer')throw Error('STORE_NEWER_VERSION');
  return this.driveHost().act(action,arg);
 }
 async calendarAction(action:CalendarAction):Promise<CalendarSnapshot>{
  if(this.locked&&!['cancel','disconnect','revoke'].includes(action))throw Error('SESSION_LOCKED');
  return this.calendarHost().act(action);
 }
 async practiceState():Promise<PracticeSnapshot>{return this.practiceHost().snapshot()}
 practiceHistory():PracticeHistory{return this.call({op:'practice.list'})}
 /** Named commands from the Desk window only. Approve carries the full fingerprint the person saw. */
 async practice(action:PracticeAction,revision:number,fingerprint?:string):Promise<PracticeSnapshot>{
  if(this.locked&&action!=='close')throw Error('SESSION_LOCKED');
  return this.practiceHost().act(action,revision,fingerprint);
 }
 async closePractice():Promise<void>{await this.practiceController?.close()}
 /** The startup finding stays visible for this session; the backup list is read fresh. */
 store():StoreSnapshot{
  const now=this.call({op:'store.list'}) as StoreSnapshot;
  return {...now,status:this.storeHealth.status,restored:this.storeHealth.restored,setAside:this.storeHealth.setAside,saved:this.storeHealth.saved};
 }
 storeAction(action:StoreAction,name?:string):StoreSnapshot{
  if(this.locked)throw Error('SESSION_LOCKED');
  if(action==='backup'){
   if(this.storeHealth.status==='newer')throw Error('STORE_NEWER_VERSION');
   this.storeHealth={...this.storeHealth,saved:(this.call({op:'store.backup'}) as StoreSnapshot).saved};
   return this.store();
  }
  // Restore replaces only records this build cannot open, or records with no runs at all
  // (a new computer restoring a Drive copy). The replaced file is kept beside it.
  if(this.storeHealth.status!=='newer'&&!(this.call({op:'store.list'}) as StoreSnapshot).empty)throw Error('RESTORE_NOT_NEEDED');
  this.storeHealth=this.call({op:'store.restore',name});
  this.practiceController=null;            // recreated on next use, recovering from the restored records
  this.reopen();
  return this.store();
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
