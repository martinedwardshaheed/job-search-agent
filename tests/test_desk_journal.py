"""P1 durable journal acceptance tests."""
import importlib.util
from pathlib import Path
import uuid
import pytest
spec=importlib.util.spec_from_file_location('desk_journal',Path(__file__).parents[1]/'platform/persistence/journal.py')
j=importlib.util.module_from_spec(spec);spec.loader.exec_module(j)

def cmd(db,kind='run.start',state=None,request_id=None):
    run=(state or {}).get('run')
    return j.command(db,dict(requestId=request_id or str(uuid.uuid4()),runId=run['id'] if run else None,
                            expectedRevision=run['revision'] if run else 0,type=kind))

def test_replay_dedup_and_stale_decisions(tmp_path):
    db=j.connect(tmp_path/'journal.sqlite3')
    first=cmd(db,request_id='same')
    assert cmd(db,request_id='same')==first
    with pytest.raises(ValueError,match='REQUEST_CONFLICT'):
        j.command(db,dict(requestId='same',runId=None,expectedRevision=1,type='run.start'))
    second=cmd(db,'run.pause',first)
    with pytest.raises(ValueError,match='STALE_REVISION'):cmd(db,'run.cancel',first)
    events=j.replay(db,first['run']['id'],1)
    assert [e['seq'] for e in events]==[2]
    assert second['run']['status']=='paused'
    assert set(events[0]['redactedBody'])=={'status','phase'}
    db.close()

@pytest.mark.parametrize('phase',j.PHASES[:-1])
def test_crash_recovery_at_each_phase(tmp_path,phase):
    file=tmp_path/'journal.sqlite3';db=j.connect(file);state=cmd(db)
    while state['run']['phase']!=phase:state=cmd(db,'run.advance',state)
    db.close();db=j.connect(file);state=j.recover(db)
    assert state['run']['status']==('reconciliation' if phase=='submitting' else 'paused')
    if phase=='submitting':
        with pytest.raises(ValueError,match='INVALID_TRANSITION'):cmd(db,'run.resume',state)
    assert len({e['eventId'] for e in state['events']})==len(state['events'])
    before=state
    assert j.recover(db)==before
    db.close()

def test_completion_backup_and_atomic_rollback(tmp_path):
    db=j.connect(tmp_path/'journal.sqlite3');state=cmd(db)
    with pytest.raises(ValueError,match='RUN_ACTIVE'):cmd(db)
    for _ in range(5):state=cmd(db,'run.advance',state)
    assert state['run']['status']=='completed'
    before=j.snapshot(db)
    with pytest.raises(ValueError,match='INVALID_TRANSITION'):cmd(db,'run.advance',state)
    assert j.snapshot(db)==before
    backup=j.connect(tmp_path/'backup.sqlite3');db.backup(backup)
    assert j.snapshot(backup)==before
    assert cmd(db)['run']['id']!=state['run']['id']
    backup.close();db.close()
