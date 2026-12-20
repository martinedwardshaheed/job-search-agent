export type CommandType = 'run.start' | 'run.pause' | 'run.resume' | 'run.cancel' | 'run.advance';
export interface Run { id:string; revision:number; status:string; phase:string; runtime:'fake'; }
export interface JournalEvent {schemaVersion:1; runId:string; seq:number; eventId:string; timestampUtc:string; type:string; redactedBody:Record<string,string>;}
export interface Snapshot {schemaVersion:1; run:Run|null; events:JournalEvent[]; locked:boolean;}
export interface DeskAPI {
 snapshot():Promise<Snapshot>;
 command(type:CommandType,runId:string|null,expectedRevision:number):Promise<Snapshot>;
 replay(runId:string,after:number):Promise<JournalEvent[]>;
}
