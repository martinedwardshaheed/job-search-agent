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


# ---- P3 practice sessions: separate from the P1 fake run, redacted, recoverable
def practice(db, op, **body):
    return j.practice(db, dict(op=op, **body))


def test_practice_runs_are_separate_redacted_and_single(tmp_path):
    db = j.connect(tmp_path / 'd.sqlite3')
    assert db.execute('PRAGMA user_version').fetchone()[0] == 3
    practice(db, 'practice.open', runId='run-1', workspace=str(tmp_path / 'w'))
    with pytest.raises(ValueError, match='PRACTICE_ACTIVE'):
        practice(db, 'practice.open', runId='run-2', workspace=str(tmp_path / 'x'))
    for bad in ({'answer': 'Alex Sample\nRivera'}, {'k': 'x' * 200}, {str(i): 'v' for i in range(9)}, 'text'):
        with pytest.raises(ValueError):
            practice(db, 'practice.update', runId='run-1', phase='executing', body=bad)
    assert len(practice(db, 'practice.history', runId='run-1')['events']) == 1     # nothing half-written
    h = practice(db, 'practice.update', runId='run-1', phase='awaiting-approval', type='practice.proposed',
                 body={'step': 'details', 'fp': 'abcdef012345'})
    assert h['events'][-1]['redactedBody'] == {'step': 'details', 'fp': 'abcdef012345',
                                                'phase': 'awaiting-approval', 'status': 'active'}
    assert j.snapshot(db)['run'] is None                     # the P1 demo run is untouched


def test_practice_recovery_reconciles_only_a_possible_submission(tmp_path):
    db = j.connect(tmp_path / 'd.sqlite3')
    practice(db, 'practice.open', runId='run-1', workspace='w1')
    practice(db, 'practice.update', runId='run-1', phase='submitting')
    found = practice(db, 'practice.recover')
    assert found['reconcile'] == [{'id': 'run-1', 'workspace': 'w1'}] and found['cleanup'] == []
    with pytest.raises(ValueError, match='PRACTICE_ACTIVE'):        # no fresh attempt while unresolved
        practice(db, 'practice.open', runId='run-2', workspace='w2')
    with pytest.raises(ValueError, match='PRACTICE_UNSETTLED'):
        practice(db, 'practice.forget', runId='run-1')
    practice(db, 'practice.receipt', runId='run-1', reference=None, outcome='submitted', evidence='reconciled submitted')
    with pytest.raises(ValueError, match='PRACTICE_RECEIPT_EXISTS'):
        practice(db, 'practice.receipt', runId='run-1', reference='MOCK-0001', outcome='submitted', evidence='again')
    practice(db, 'practice.update', runId='run-1', status='resolved', phase='reconciled')
    practice(db, 'practice.open', runId='run-2', workspace='w2')
    practice(db, 'practice.update', runId='run-2', phase='awaiting-approval')
    found = practice(db, 'practice.recover')
    assert found['reconcile'] == [] and {r['id'] for r in found['cleanup']} == {'run-1', 'run-2'}
    assert practice(db, 'practice.history', runId='run-2')['run']['status'] == 'abandoned'
    practice(db, 'practice.forget', runId='run-1')
    assert [r['id'] for r in practice(db, 'practice.recover')['cleanup']] == ['run-2']
    with pytest.raises(ValueError, match='INVALID_PRACTICE_REFERENCE'):
        practice(db, 'practice.receipt', runId='run-2', reference='MOCK 1; drop', outcome='submitted', evidence='x')


def test_practice_list_is_newest_first_without_workspace_paths(tmp_path):
    db = j.connect(tmp_path / 'd.sqlite3')
    assert practice(db, 'practice.list') == {'runs': []}
    practice(db, 'practice.open', runId='run-1', workspace=str(tmp_path / 'secret-path-1'))
    practice(db, 'practice.receipt', runId='run-1', reference='MOCK-0001', outcome='submitted', evidence='confirmation page')
    practice(db, 'practice.update', runId='run-1', status='resolved', phase='complete')
    practice(db, 'practice.open', runId='run-2', workspace=str(tmp_path / 'secret-path-2'))
    runs = practice(db, 'practice.list')['runs']
    assert [r['id'] for r in runs] == ['run-2', 'run-1']
    assert 'secret-path' not in repr(runs) and all('workspace' not in r for r in runs)
    assert runs[1]['receipt']['reference'] == 'MOCK-0001' and 'run_id' not in runs[1]['receipt']
    assert runs[0]['receipt'] is None and runs[0]['events'][0]['type'] == 'practice.opened'
    assert [e['type'] for e in runs[1]['events']][-1] == 'practice.phase'
