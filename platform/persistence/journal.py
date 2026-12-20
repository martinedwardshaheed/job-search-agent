"""P1 orchestration metadata only. Candidate files remain authoritative."""
import json
import sqlite3
import sys
import uuid
from datetime import datetime, timezone

PHASES = ['search','shortlist','documents','review','submitting','receipt']
TYPES = {'run.start','run.pause','run.resume','run.cancel','run.advance'}

def connect(path):
    db=sqlite3.connect(path, timeout=10)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    version=db.execute('PRAGMA user_version').fetchone()[0]
    if version>2: raise ValueError('UNSUPPORTED_SCHEMA')
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, revision INTEGER NOT NULL, status TEXT NOT NULL, phase TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS events(run_id TEXT NOT NULL REFERENCES runs(id), seq INTEGER NOT NULL, event_id TEXT UNIQUE NOT NULL, stamp TEXT NOT NULL, type TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(run_id,seq))')
        db.execute('CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY, payload TEXT NOT NULL, outcome TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS runtime_connections(provider TEXT PRIMARY KEY, state TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS runtime_usage(provider TEXT NOT NULL, request_id TEXT NOT NULL, input INTEGER, cached_input INTEGER, cache_write INTEGER, output INTEGER, PRIMARY KEY(provider,request_id))')
        db.execute('PRAGMA user_version=2')
    return db

def event(db, run, kind):
    seq=db.execute('SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE run_id=?',(run['id'],)).fetchone()[0]
    body={k:run[k] for k in ('phase','status')}
    db.execute('INSERT INTO events VALUES(?,?,?,?,?,?)',(run['id'],seq,str(uuid.uuid4()),datetime.now(timezone.utc).isoformat(),kind,json.dumps(body)))

def replay(db,run_id,after):
    if not isinstance(run_id,str) or len(run_id)>80 or type(after)!=int or after<0: raise ValueError('INVALID_REPLAY')
    return [dict(schemaVersion=1,runId=r['run_id'],seq=r['seq'],eventId=r['event_id'],timestampUtc=r['stamp'],type=r['type'],redactedBody=json.loads(r['body'])) for r in db.execute('SELECT * FROM events WHERE run_id=? AND seq>? ORDER BY seq',(run_id,after))]

def snapshot(db):
    row=db.execute('SELECT * FROM runs ORDER BY rowid DESC LIMIT 1').fetchone()
    run=dict(row,runtime='fake') if row else None
    return dict(schemaVersion=1,run=run,events=replay(db,run['id'],0) if run else [],locked=False)

def recover(db):
    db.execute('BEGIN IMMEDIATE')
    try:
        for row in db.execute("SELECT * FROM runs WHERE status='running'").fetchall():
            run=dict(row);run['revision']+=1
            run['status']='reconciliation' if run['phase']=='submitting' else 'paused'
            db.execute('UPDATE runs SET revision=?,status=? WHERE id=?',(run['revision'],run['status'],run['id']))
            event(db,run,'run.recovered')
        result=snapshot(db);db.commit();return result
    except Exception:db.rollback();raise

def command(db,c):
    if set(c)!={'requestId','runId','expectedRevision','type'}:raise ValueError('INVALID_COMMAND')
    if c['type'] not in TYPES or type(c['expectedRevision'])!=int or c['expectedRevision']<0:raise ValueError('INVALID_COMMAND')
    if not isinstance(c['requestId'],str) or not 1<=len(c['requestId'])<=80:raise ValueError('INVALID_COMMAND')
    if c['runId'] is not None and (not isinstance(c['runId'],str) or len(c['runId'])>80):raise ValueError('INVALID_COMMAND')
    payload=json.dumps(c,sort_keys=True)
    db.execute('BEGIN IMMEDIATE')
    try:
        old=db.execute('SELECT * FROM requests WHERE id=?',(c['requestId'],)).fetchone()
        if old:
            if old['payload']!=payload:raise ValueError('REQUEST_CONFLICT')
            db.rollback();return json.loads(old['outcome'])
        if c['type']=='run.start':
            if c['runId'] is not None or c['expectedRevision']!=0:raise ValueError('STALE_REVISION')
            if db.execute("SELECT 1 FROM runs WHERE status NOT IN ('completed','cancelled')").fetchone():raise ValueError('RUN_ACTIVE')
            run=dict(id=str(uuid.uuid4()),revision=1,status='running',phase='search')
            db.execute('INSERT INTO runs VALUES(:id,:revision,:status,:phase)',run)
        else:
            row=db.execute('SELECT * FROM runs WHERE id=?',(c['runId'],)).fetchone()
            if not row or row['revision']!=c['expectedRevision']:raise ValueError('STALE_REVISION')
            run=dict(row);kind=c['type'];status=run['status']
            if kind=='run.pause' and status=='running':run['status']='paused'
            elif kind=='run.resume' and status=='paused':run['status']='running'
            elif kind=='run.cancel' and status not in ('completed','cancelled'):run['status']='cancelled'
            elif kind=='run.advance' and status=='running':
                run['phase']=PHASES[PHASES.index(run['phase'])+1]
                if run['phase']=='receipt':run['status']='completed'
            else:raise ValueError('INVALID_TRANSITION')
            run['revision']+=1
            db.execute('UPDATE runs SET revision=:revision,status=:status,phase=:phase WHERE id=:id',run)
        event(db,run,c['type'])
        result=snapshot(db)
        db.execute('INSERT INTO requests VALUES(?,?,?)',(c['requestId'],payload,json.dumps(result)))
        db.commit();return result
    except Exception:db.rollback();raise

def main():
    try:
        raw=sys.stdin.read(16385)
        if len(raw)>16384:raise ValueError('TOO_LARGE')
        req=json.loads(raw)
        with connect(sys.argv[1]) as db:
            op=req.get('op')
            if op=='snapshot':result=snapshot(db)
            elif op=='recover':result=recover(db)
            elif op=='command':result=command(db,req['command'])
            elif op=='replay':result=replay(db,req['runId'],req['after'])
            elif op=='backup':
                with sqlite3.connect(sys.argv[2]) as target:db.backup(target)
                result={'saved':True}
            else:raise ValueError('INVALID_OPERATION')
        print(json.dumps({'ok':True,'result':result}))
    except Exception as e:
        code=str(e) if isinstance(e,ValueError) else 'JOURNAL_ERROR'
        print(json.dumps({'ok':False,'error':code}));sys.exit(1)
if __name__=='__main__':main()
