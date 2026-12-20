export type CommandType = 'run.start' | 'run.pause' | 'run.resume' | 'run.cancel' | 'run.advance';
export interface Run { id:string; revision:number; status:string; phase:string; runtime:'fake'; }
export interface JournalEvent {schemaVersion:1; runId:string; seq:number; eventId:string; timestampUtc:string; type:string; redactedBody:Record<string,string>;}
export interface Snapshot {schemaVersion:1; run:Run|null; events:JournalEvent[]; locked:boolean;}
export interface DeskAPI {
 snapshot():Promise<Snapshot>;
 practiceState():Promise<PracticeSnapshot>;
 practiceHistory():Promise<PracticeHistory>;
 store():Promise<StoreSnapshot>;
 storeAction(action:StoreAction,name?:string):Promise<StoreSnapshot>;
 practice(action:PracticeAction,revision:number,fingerprint?:string):Promise<PracticeSnapshot>;
 runtimes():Promise<RuntimeSnapshot>;
 runtime(action:RuntimeAction,provider:Provider):Promise<RuntimeSnapshot>;
 command(type:CommandType,runId:string|null,expectedRevision:number):Promise<Snapshot>;
 replay(runId:string,after:number):Promise<JournalEvent[]>;
 gmail():Promise<GmailSnapshot>;
 gmailAction(action:GmailAction):Promise<GmailSnapshot>;
 calendar():Promise<CalendarSnapshot>;
 drive():Promise<DriveSnapshot>;
 drafts():Promise<DraftsSnapshot>;
 phone():Promise<PhoneSnapshot>;
 api():Promise<ApiSnapshot>;
 apiAction(action:ApiAction,arg?:string|number):Promise<ApiSnapshot>;
 phoneAction(action:PhoneAction,arg?:string):Promise<PhoneSnapshot>;
 draftsAction(action:DraftsAction,arg?:DraftInput|string):Promise<DraftsSnapshot>;
 draftLog():Promise<DraftLogEntry[]>;
 driveAction(action:DriveAction,arg?:string):Promise<DriveSnapshot>;
 calendarAction(action:CalendarAction):Promise<CalendarSnapshot>;
}

export type Provider = 'codex' | 'claude';
export type RuntimeAction = 'refresh' | 'disconnect' | 'check';
export interface RuntimeConnection {
 provider:Provider;
 status:'disconnected'|'connected'|'limited'|'unavailable'|'error';
 plan:string|null;
 quota:{usedPercent:number|null;resetsAt:number|null}|null;
 usage:{input:number|null;cachedInput:number|null;cacheWrite:number|null;output:number|null};
 lastError:string|null;
 lastCheck:'passed'|null;
}
export interface RuntimeSnapshot {connections:RuntimeConnection[];busy:boolean;}

export type PracticeAction='start'|'advance'|'approve'|'skip'|'take'|'handback'|'close';
export interface PracticeSnapshot {
 revision:number; phase:string; owner:'agent'|'human'; frame:string|null;
 pending:{fingerprint:string;summary:string;payload:Record<string,unknown>}|null;
 receipt:string|null; error:string|null;
}

export type GmailAction='connect'|'cancel'|'read'|'disconnect'|'revoke';
export type InboxCategory='offer'|'assessment'|'interview'|'recruiter_reply'|'rejection'|'confirmation'|'other';
export type InboxFlag='instructions_to_agent'|'asks_for_payment'|'asks_for_id_documents'|'asks_to_send_documents'|'login_link'|'verification_code'|'link'|'assessment_link';
export interface InboxItem {id:string; category:InboxCategory; from:string; subject:string; received:string|null; deadline:string|null; flags:InboxFlag[]; suspicious:boolean;}
/** Read-only Gmail. No send, draft, label or trash capability exists in the Desk. */
export interface GmailSnapshot {
 status:'not_configured'|'disconnected'|'connecting'|'saved'|'connected'|'reconnect'|'incompatible';
 scopes:string[];            // granted scopes, as Google reported them
 tools:string[];             // allowlisted read tools the Desk will call
 disabledTools:number;       // other tools the server offers, never called
 busy:boolean; lastError:string|null;
 items:InboxItem[]|null; readAt:string|null;
}

/** Practice runs kept in the local store, newest first. No workspace paths. */
export interface PracticeEvent {seq:number; timestampUtc:string; type:string; redactedBody:Record<string,string>;}
export interface PracticeRecord {
 id:string; status:'active'|'closed'|'reconciliation'|'resolved'|'abandoned'; phase:string; created:string; updated:string;
 receipt:{reference:string|null; outcome:'submitted'|'not_submitted'; evidence:string; stamp:string}|null;
 events:PracticeEvent[];
}
export interface PracticeHistory {runs:PracticeRecord[];}

/** Local store health (P6). Backup names only: no paths. */
export type StoreAction='backup'|'restore';
export interface StoreBackup {name:string; kind:'daily'|'manual'|'pre-update'; schema:number; stamp:string;}
export interface StoreSnapshot {
 status:'ok'|'fresh'|'restored'|'damaged_fresh'|'newer';
 schema:number|null; supported:number; backups:StoreBackup[];
 restored:string|null; setAside:string|null; saved:string|null;
 empty:boolean;             // no runs recorded: a restore loses nothing
}

/** P7 read-only Calendar: job-related events only, no descriptions, attendees or links. */
export type CalendarAction='connect'|'cancel'|'read'|'disconnect'|'revoke';
export interface CalendarEvent {id:string; kind:'interview'|'assessment'|'recruiter_call'; title:string; start:string; end:string|null; allDay:boolean; location:string|null; online:boolean;}
export interface CalendarSnapshot {
 status:'not_configured'|'disconnected'|'connecting'|'saved'|'connected'|'reconnect';
 scopes:string[]; busy:boolean; lastError:string|null;
 events:CalendarEvent[]|null; otherEvents:number; readAt:string|null;
}

/** P8 Drive: copies of The Desk's own backups only (drive.file scope). */
export type DriveAction='connect'|'cancel'|'list'|'upload'|'download'|'disconnect'|'revoke';
export interface DriveFile {id:string; name:string; kind:'daily'|'manual'|'pre-update'; schema:number; size:number|null; created:string|null; md5:string|null;}
export interface DriveSnapshot {
 status:'not_configured'|'disconnected'|'connecting'|'saved'|'connected'|'reconnect';
 scopes:string[]; busy:boolean; lastError:string|null; files:DriveFile[]|null; done:string|null;
}

/** P9 outbound mail: an approved Gmail draft, never a send. */
export type DraftsAction='connect'|'cancel'|'review'|'discard'|'approve'|'disconnect'|'revoke';
export interface DraftInput {to:string[]; subject:string; body:string;}
export interface DraftsSnapshot {
 status:'not_configured'|'disconnected'|'connecting'|'saved'|'connected'|'reconnect';
 scopes:string[]; busy:boolean; lastError:string|null;
 /** The exact message awaiting approval: approving needs this full fingerprint before `expires`. */
 pending:{fingerprint:string; to:string[]; subject:string; body:string; bytes:number; expires:string}|null;
 created:{id:string; fingerprint:string; verified:boolean; at:string}|null;
}
export interface DraftLogEntry {stamp:string; fp:string; recipients:number; outcome:'created'|'unverified';}

/** P10 phone view: read-only status on the person's own phone over the local network. */
export type PhoneAction='start'|'stop'|'code'|'revoke'|'reset';
export interface PhoneDevice {id:string; name:string; created:string; lastSeen:string; expires:string;}
export interface PhoneSnapshot {
 status:'off'|'on'; url:string|null; fingerprint:string|null; lastError:string|null;
 code:{value:string; expires:string}|null; devices:PhoneDevice[];
}
/** What the phone page shows: Today's titles only, nothing when locked. */
export interface PhoneStatus {locked:boolean; updated:string; items:{kind:string; title:string}[];}

/** P11 API billing: an opt-in key, a monthly cap, metering. Estimates only; the provider's bill is authoritative. */
export type ApiAction='save'|'forget'|'check'|'cap'|'diagnostic';
export interface ApiUsageEntry {stamp:string; model:string; input:number; write5m:number; write1h:number; cacheRead:number; output:number; usd:number|null; outcome:string; prices:string;}
export interface ApiPriceRow {id:string; label:string; input:number; write5m:number; write1h:number; cacheRead:number; output:number;}
export interface ApiSnapshot {
 status:'none'|'saved'|'checked'; keyHint:string|null; cap:number|null; spentThisMonth:number; unpricedThisMonth:number;
 busy:boolean; lastError:string|null; models:string[]|null;
 prices:{source:string; retrieved:string; models:ApiPriceRow[]}; recent:ApiUsageEntry[];
}
