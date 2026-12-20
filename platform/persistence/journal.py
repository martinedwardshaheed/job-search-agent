"""Orchestration metadata only. Candidate files remain authoritative.

P1 fake runs live in runs/events. P3 practice sessions live in separate practice_*
tables, so a practice is never mistaken for the fake demo run. Practice events and
receipts hold codes, identifiers and timestamps only: never answers, CV text, file
paths of candidate documents, reservation tokens or session secrets."""
import json
import re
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
    if version>3: raise ValueError('UNSUPPORTED_SCHEMA')
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, revision INTEGER NOT NULL, status TEXT NOT NULL, phase TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS events(run_id TEXT NOT NULL REFERENCES runs(id), seq INTEGER NOT NULL, event_id TEXT UNIQUE NOT NULL, stamp TEXT NOT NULL, type TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(run_id,seq))')
        db.execute('CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY, payload TEXT NOT NULL, outcome TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS runtime_connections(provider TEXT PRIMARY KEY, state TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS runtime_usage(provider TEXT NOT NULL, request_id TEXT NOT NULL, input INTEGER, cached_input INTEGER, cache_write INTEGER, output INTEGER, PRIMARY KEY(provider,request_id))')
        db.execute('CREATE TABLE IF NOT EXISTS practice_runs(id TEXT PRIMARY KEY, workspace TEXT NOT NULL, status TEXT NOT NULL, phase TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS practice_events(run_id TEXT NOT NULL REFERENCES practice_runs(id), seq INTEGER NOT NULL, stamp TEXT NOT NULL, type TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(run_id,seq))')
        db.execute('CREATE TABLE IF NOT EXISTS practice_receipts(run_id TEXT PRIMARY KEY REFERENCES practice_runs(id), reference TEXT, outcome TEXT NOT NULL, evidence TEXT NOT NULL, stamp TEXT NOT NULL)')
        db.execute('PRAGMA user_version=3')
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

# ---- P3 practice sessions
SAFE=re.compile(r'^[A-Za-z0-9][A-Za-z0-9 _.:/@+-]{0,119}$')
PRACTICE_STATUS={'active','closed','reconciliation','resolved','abandoned'}
UNSETTLED=('submitting','reconciliation')

def now():return datetime.now(timezone.utc).isoformat()

def safe(value,name='value'):
    if not isinstance(value,str) or not SAFE.match(value):raise ValueError('INVALID_PRACTICE_'+name.upper())
    return value

def redacted(body):
    if not isinstance(body,dict) or len(body)>8:raise ValueError('INVALID_PRACTICE_BODY')
    return {safe(k,'body'):safe(v,'body') for k,v in body.items()}

def practice_event(db,run_id,kind,body):
    seq=db.execute('SELECT COALESCE(MAX(seq),0)+1 FROM practice_events WHERE run_id=?',(run_id,)).fetchone()[0]
    db.execute('INSERT INTO practice_events VALUES(?,?,?,?,?)',(run_id,seq,now(),safe(kind,'type'),json.dumps(redacted(body))))

def practice_run(db,run_id):
    row=db.execute('SELECT * FROM practice_runs WHERE id=?',(safe(run_id,'run'),)).fetchone()
    if not row:raise ValueError('PRACTICE_RUN_UNKNOWN')
    return dict(row)

def practice_history(db,run_id):
    events=[dict(seq=r['seq'],timestampUtc=r['stamp'],type=r['type'],redactedBody=json.loads(r['body'])) for r in db.execute('SELECT * FROM practice_events WHERE run_id=? ORDER BY seq',(run_id,))]
    r=db.execute('SELECT * FROM practice_receipts WHERE run_id=?',(run_id,)).fetchone()
    return dict(run=practice_run(db,run_id),events=events,receipt=dict(r) if r else None)

def practice(db,req):
    """One transaction per call. The workspace path is the host's own disposable folder."""
    op=req['op']
    db.execute('BEGIN IMMEDIATE')
    try:
        if op=='practice.open':
            if db.execute("SELECT 1 FROM practice_runs WHERE status IN ('active','reconciliation')").fetchone():raise ValueError('PRACTICE_ACTIVE')
            ws=req['workspace']
            if not isinstance(ws,str) or not 0<len(ws)<=1024:raise ValueError('INVALID_PRACTICE_WORKSPACE')
            run_id=safe(req['runId'],'run');stamp=now()
            db.execute('INSERT INTO practice_runs VALUES(?,?,?,?,?,?)',(run_id,ws,'active','preparing',stamp,stamp))
            practice_event(db,run_id,'practice.opened',{})
            result=practice_history(db,run_id)
        elif op=='practice.update':
            run=practice_run(db,req['runId'])
            status=req.get('status',run['status']);phase=safe(req.get('phase',run['phase']),'phase')
            if status not in PRACTICE_STATUS:raise ValueError('INVALID_PRACTICE_STATUS')
            if run['status'] in ('resolved','closed','abandoned'):raise ValueError('PRACTICE_FINISHED')
            db.execute('UPDATE practice_runs SET status=?,phase=?,updated=? WHERE id=?',(status,phase,now(),run['id']))
            practice_event(db,run['id'],safe(req.get('type','practice.phase'),'type'),dict(req.get('body') or {},phase=phase,status=status))
            result=practice_history(db,run['id'])
        elif op=='practice.receipt':
            run=practice_run(db,req['runId'])
            if db.execute('SELECT 1 FROM practice_receipts WHERE run_id=?',(run['id'],)).fetchone():raise ValueError('PRACTICE_RECEIPT_EXISTS')
            ref=req.get('reference')
            if ref is not None and not re.match(r'^[A-Z]{2,8}-[0-9]{1,8}$',str(ref)):raise ValueError('INVALID_PRACTICE_REFERENCE')
            if req.get('outcome') not in ('submitted','not_submitted'):raise ValueError('INVALID_PRACTICE_OUTCOME')
            db.execute('INSERT INTO practice_receipts VALUES(?,?,?,?,?)',(run['id'],ref,req['outcome'],safe(req['evidence'],'evidence'),now()))
            practice_event(db,run['id'],'practice.receipt',{'outcome':req['outcome'],**({'reference':ref} if ref else {})})
            result=practice_history(db,run['id'])
        elif op=='practice.recover':
            # After a restart nothing is running. A run that may have reached the
            # employer needs reconciliation; any other unfinished run is abandoned.
            for row in db.execute("SELECT * FROM practice_runs WHERE status='active'").fetchall():
                status='reconciliation' if row['phase'] in UNSETTLED else 'abandoned'
                db.execute('UPDATE practice_runs SET status=?,updated=? WHERE id=?',(status,now(),row['id']))
                practice_event(db,row['id'],'practice.recovered',{'status':status,'phase':row['phase']})
            result=dict(
                reconcile=[dict(id=r['id'],workspace=r['workspace']) for r in db.execute("SELECT * FROM practice_runs WHERE status='reconciliation' ORDER BY created")],
                cleanup=[dict(id=r['id'],workspace=r['workspace']) for r in db.execute("SELECT * FROM practice_runs WHERE status IN ('abandoned','closed','resolved') AND workspace<>''")])
        elif op=='practice.forget':
            # The host deleted a verified disposable workspace: keep the run, drop the path.
            run=practice_run(db,req['runId'])
            if run['status'] in ('active','reconciliation'):raise ValueError('PRACTICE_UNSETTLED')
            db.execute("UPDATE practice_runs SET workspace='' WHERE id=?",(run['id'],))
            result={'forgotten':True}
        elif op=='practice.history':
            result=practice_history(db,safe(req['runId'],'run'))
        elif op=='practice.list':
            # For the Jobs and Decisions screens: newest first, without workspace paths.
            runs=[]
            for row in db.execute('SELECT id FROM practice_runs ORDER BY created DESC, rowid DESC LIMIT 20').fetchall():
                h=practice_history(db,row['id']);run=h['run'];run.pop('workspace',None)
                receipt=h['receipt'];receipt and receipt.pop('run_id',None)
                runs.append(dict(run,receipt=receipt,events=h['events'][-60:]))
            result={'runs':runs}
        else:raise ValueError('INVALID_OPERATION')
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
            elif isinstance(op,str) and op.startswith('practice.'):result=practice(db,req)
            elif op=='backup':
                with sqlite3.connect(sys.argv[2]) as target:db.backup(target)
                result={'saved':True}
            else:raise ValueError('INVALID_OPERATION')
        print(json.dumps({'ok':True,'result':result}))
    except Exception as e:
        code=str(e) if isinstance(e,ValueError) else 'JOURNAL_ERROR'
        print(json.dumps({'ok':False,'error':code}));sys.exit(1)
if __name__=='__main__':main()
