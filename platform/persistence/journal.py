"""Orchestration metadata only. Candidate files remain authoritative.

P1 fake runs live in runs/events. P3 practice sessions live in separate practice_*
tables, so a practice is never mistaken for the fake demo run. Practice events and
receipts hold codes, identifiers and timestamps only: never answers, CV text, file
paths of candidate documents, reservation tokens or session secrets."""
import json
import re
import shutil
import sqlite3
import sys
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

PHASES = ['search','shortlist','documents','review','submitting','receipt']
TYPES = {'run.start','run.pause','run.resume','run.cancel','run.advance'}

SUPPORTED=3

def connect(path):
    db=sqlite3.connect(path, timeout=10)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    version=db.execute('PRAGMA user_version').fetchone()[0]
    if version>SUPPORTED:
        db.close();raise ValueError('UNSUPPORTED_SCHEMA')
    if version<SUPPORTED and db.execute('SELECT COUNT(*) FROM sqlite_master').fetchone()[0]:
        # Existing data from an older build: keep a copy from before the update, for rollback.
        take_backup(db,Path(path).parent/'backups','pre-update',version)
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, revision INTEGER NOT NULL, status TEXT NOT NULL, phase TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS events(run_id TEXT NOT NULL REFERENCES runs(id), seq INTEGER NOT NULL, event_id TEXT UNIQUE NOT NULL, stamp TEXT NOT NULL, type TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(run_id,seq))')
        db.execute('CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY, payload TEXT NOT NULL, outcome TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS runtime_connections(provider TEXT PRIMARY KEY, state TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS runtime_usage(provider TEXT NOT NULL, request_id TEXT NOT NULL, input INTEGER, cached_input INTEGER, cache_write INTEGER, output INTEGER, PRIMARY KEY(provider,request_id))')
        db.execute('CREATE TABLE IF NOT EXISTS practice_runs(id TEXT PRIMARY KEY, workspace TEXT NOT NULL, status TEXT NOT NULL, phase TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS practice_events(run_id TEXT NOT NULL REFERENCES practice_runs(id), seq INTEGER NOT NULL, stamp TEXT NOT NULL, type TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(run_id,seq))')
        db.execute('CREATE TABLE IF NOT EXISTS practice_receipts(run_id TEXT PRIMARY KEY REFERENCES practice_runs(id), reference TEXT, outcome TEXT NOT NULL, evidence TEXT NOT NULL, stamp TEXT NOT NULL)')
        # P9, additive (older builds ignore it): which approved Gmail drafts were created. Metadata
        # only: a fingerprint prefix and a recipient count, never addresses, subjects or text.
        db.execute('CREATE TABLE IF NOT EXISTS draft_log(id TEXT PRIMARY KEY, stamp TEXT NOT NULL, fp TEXT NOT NULL, recipients INTEGER NOT NULL, outcome TEXT NOT NULL)')
        # P11, additive: metered paid API responses with a USD estimate in micro-dollars (NULL = unpriced).
        db.execute('CREATE TABLE IF NOT EXISTS api_usage(stamp TEXT NOT NULL, model TEXT NOT NULL, input INTEGER NOT NULL, write5m INTEGER NOT NULL, write1h INTEGER NOT NULL, cache_read INTEGER NOT NULL, output INTEGER NOT NULL, usd_micros INTEGER, outcome TEXT NOT NULL, prices TEXT NOT NULL)')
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

def drafts(db,req):
    op=req['op']
    if op=='drafts.record':
        fp,n,outcome,i=req.get('fp'),req.get('recipients'),req.get('outcome'),req.get('id')
        if not (isinstance(fp,str) and re.match(r'^[0-9a-f]{12}$',fp)) or type(n) is not int or not 1<=n<=10 \
                or outcome not in ('created','unverified') or not (isinstance(i,str) and re.match(r'^[0-9a-f-]{36}$',i)):
            raise ValueError('INVALID_DRAFT_RECORD')
        with db:db.execute('INSERT INTO draft_log VALUES(?,?,?,?,?)',(i,now(),fp,n,outcome))
        return {'recorded':True}
    if op=='drafts.list':
        return {'drafts':[dict(r) for r in db.execute('SELECT stamp,fp,recipients,outcome FROM draft_log ORDER BY stamp DESC, rowid DESC LIMIT 20')]}
    raise ValueError('INVALID_OPERATION')

def api(db,req):
    op=req['op']
    if op=='api.record':
        counts=[req.get(k) for k in ('input','write5m','write1h','cacheRead','output')]
        usd=req.get('usd')
        if not (isinstance(req.get('model'),str) and re.match(r'^[a-z0-9.-]{3,64}$',req['model'])) or any(type(c) is not int or c<0 for c in counts) \
                or not (usd is None or (type(usd) in (int,float) and 0<=usd<1000)) or not (isinstance(req.get('outcome'),str) and re.match(r'^[a-z_]{1,32}$',req['outcome'])) \
                or not (isinstance(req.get('prices'),str) and re.match(r'^\d{4}-\d{2}-\d{2}$',req['prices'])):
            raise ValueError('INVALID_API_RECORD')
        with db:db.execute('INSERT INTO api_usage VALUES(?,?,?,?,?,?,?,?,?,?)',(now(),req['model'],*counts,None if usd is None else round(usd*1e6),req['outcome'],req['prices']))
        return {'recorded':True}
    if op=='api.month':
        month=datetime.now(timezone.utc).strftime('%Y-%m')
        r=db.execute('SELECT COALESCE(SUM(usd_micros),0),SUM(usd_micros IS NULL) FROM api_usage WHERE substr(stamp,1,7)=?',(month,)).fetchone()
        return {'usd':r[0]/1e6,'unpriced':r[1] or 0}
    if op=='api.list':
        return {'usage':[dict(stamp=r['stamp'],model=r['model'],input=r['input'],write5m=r['write5m'],write1h=r['write1h'],cacheRead=r['cache_read'],output=r['output'],
            usd=None if r['usd_micros'] is None else r['usd_micros']/1e6,outcome=r['outcome'],prices=r['prices']) for r in db.execute('SELECT * FROM api_usage ORDER BY stamp DESC, rowid DESC LIMIT 20')]}
    raise ValueError('INVALID_OPERATION')

# ---- P6 store health: damaged files, data from a newer build, rotating backups
BACKUP=re.compile(r'^desk-(daily|manual|pre-update)-v([0-9]{1,3})-([0-9]{8}T[0-9]{12}Z)\.sqlite3$')
KEEP={'daily':7,'manual':7,'pre-update':3}

def stamp():return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')

def inspect(path):
    """(intact, schema) of a database file, read-only. Not a database: (False, None)."""
    try:
        with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
            intact=db.execute('PRAGMA quick_check').fetchone()[0]=='ok'
            return intact,db.execute('PRAGMA user_version').fetchone()[0]
    except sqlite3.DatabaseError:
        return False,None

def backups(folder):
    out=[]
    for f in Path(folder).glob('desk-*.sqlite3'):
        m=BACKUP.match(f.name)
        if m:out.append(dict(name=f.name,kind=m[1],schema=int(m[2]),stamp=m[3]))
    return sorted(out,key=lambda b:b['stamp'],reverse=True)

def take_backup(db,folder,kind,schema=None):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    schema=db.execute('PRAGMA user_version').fetchone()[0] if schema is None else schema
    name=f'desk-{kind}-v{schema}-{stamp()}.sqlite3';tmp=folder/(name+'.tmp')
    with closing(sqlite3.connect(tmp)) as target:db.backup(target)
    tmp.replace(folder/name)
    for old in [b for b in backups(folder) if b['kind']==kind][KEEP[kind]:]:(folder/old['name']).unlink(missing_ok=True)
    return name

def set_aside(path,label):
    """Never delete the person's data: move it (and its rollback journal) next to itself."""
    p=Path(path);aside=p.with_name(f'{p.name}.{label}-{stamp()}')
    p.replace(aside)
    hot=p.with_name(p.name+'-journal')
    if hot.exists():hot.replace(aside.with_name(aside.name+'-journal'))
    return aside.name

def store_state(path,status,**extra):
    folder=Path(path).parent/'backups'
    intact,schema=inspect(path) if Path(path).exists() else (True,None)
    state=dict(status=status,schema=schema,supported=SUPPORTED,backups=backups(folder),restored=None,setAside=None,saved=None,empty=empty(path))
    state.update(extra);return state

def empty(path):
    """No demo or practice runs recorded: restoring over these records loses nothing."""
    try:
        with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return all(db.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]==0 for t in ('runs','practice_runs') if t in tables)
    except sqlite3.DatabaseError:
        return False

def import_backup(path,name,tmp):
    """A downloaded copy, written by the host as backups/<tmp>: kept only if it is an intact, readable backup."""
    folder=Path(path).parent/'backups'
    if not isinstance(name,str) or not BACKUP.match(name) or not isinstance(tmp,str) or not re.match(r'^download-[0-9a-f]{16}\.tmp$',tmp):
        raise ValueError('BACKUP_UNKNOWN')
    source=folder/tmp
    try:
        intact,schema=inspect(source)
        if not intact or schema is None or schema!=int(BACKUP.match(name)[2]):raise ValueError('BACKUP_UNUSABLE')
        if (folder/name).exists():raise ValueError('BACKUP_EXISTS')
        source.replace(folder/name)
    finally:
        source.unlink(missing_ok=True)
    return store_state(path,'ok',saved=name)

def startup(path):
    """Before anything else opens the store. Returns what happened, for the person to see."""
    p=Path(path);folder=p.parent/'backups';folder.mkdir(parents=True,exist_ok=True)
    for t in folder.glob('*.tmp'):t.unlink(missing_ok=True)          # an interrupted backup
    status,extra='ok',{}
    if not p.exists() or p.stat().st_size==0:
        status='fresh'
    else:
        intact,schema=inspect(p)
        if intact and schema is not None and schema>SUPPORTED:
            return store_state(p,'newer')                          # written by a newer build: touch nothing
        if not intact:
            extra['setAside']=set_aside(p,'damaged')
            good=next((b for b in backups(folder) if b['schema']<=SUPPORTED and inspect(folder/b['name'])==(True,b['schema'])),None)
            if good:
                shutil.copyfile(folder/good['name'],p);status='restored';extra['restored']=good['name']
            else:status='damaged_fresh'
    with closing(connect(p)) as db:                                  # migrates, with a pre-update copy
        newest=next((b for b in backups(folder) if b['kind'] in ('daily','manual')),None)
        due=newest is None or datetime.strptime(newest['stamp'],'%Y%m%dT%H%M%S%fZ').replace(tzinfo=timezone.utc)<datetime.now(timezone.utc)-timedelta(hours=20)
        if due:take_backup(db,folder,'daily')
    return store_state(p,status,**extra)

def restore(path,name):
    """The person chose a backup. The current file is set aside, never deleted."""
    p=Path(path);folder=p.parent/'backups'
    chosen=next((b for b in backups(folder) if b['name']==name),None) if isinstance(name,str) else None
    if not chosen:raise ValueError('BACKUP_UNKNOWN')
    if chosen['schema']>SUPPORTED or inspect(folder/name)!=(True,chosen['schema']):raise ValueError('BACKUP_UNUSABLE')
    aside=set_aside(p,'replaced') if p.exists() else None
    shutil.copyfile(folder/name,p)
    with closing(connect(p)):pass
    return store_state(p,'restored',restored=name,setAside=aside)

def store(path,req):
    op=req['op']
    if op=='store.startup':return startup(path)
    if op=='store.list':
        intact,schema=inspect(path)
        return store_state(path,'newer' if intact and schema and schema>SUPPORTED else 'ok')
    if op=='store.restore':return restore(path,req.get('name'))
    if op=='store.import':return import_backup(path,req.get('name'),req.get('tmp'))
    if op=='store.backup':
        with closing(connect(path)) as db:name=take_backup(db,Path(path).parent/'backups','manual')
        return store_state(path,'ok',saved=name)
    raise ValueError('INVALID_OPERATION')

def main():
    try:
        raw=sys.stdin.read(16385)
        if len(raw)>16384:raise ValueError('TOO_LARGE')
        req=json.loads(raw)
        if isinstance(req.get('op'),str) and req['op'].startswith('store.'):
            print(json.dumps({'ok':True,'result':store(sys.argv[1],req)}));return
        with connect(sys.argv[1]) as db:
            op=req.get('op')
            if op=='snapshot':result=snapshot(db)
            elif op=='recover':result=recover(db)
            elif op=='command':result=command(db,req['command'])
            elif op=='replay':result=replay(db,req['runId'],req['after'])
            elif isinstance(op,str) and op.startswith('practice.'):result=practice(db,req)
            elif isinstance(op,str) and op.startswith('drafts.'):result=drafts(db,req)
            elif isinstance(op,str) and op.startswith('api.'):result=api(db,req)
            elif op=='backup':
                with sqlite3.connect(sys.argv[2]) as target:db.backup(target)
                result={'saved':True}
            else:raise ValueError('INVALID_OPERATION')
        print(json.dumps({'ok':True,'result':result}))
    except Exception as e:
        code=str(e) if isinstance(e,ValueError) else 'JOURNAL_ERROR'
        print(json.dumps({'ok':False,'error':code}));sys.exit(1)
if __name__=='__main__':main()
