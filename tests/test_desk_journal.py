"""P1 durable journal acceptance tests."""
import importlib.util
from pathlib import Path
import uuid
from contextlib import closing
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


# ---- P6 store health: fresh install, damaged file, update and rollback, backup rotation
def listed(path):
    from contextlib import closing
    with closing(j.connect(path)) as db:          # Windows keeps an open file locked
        return practice(db, 'practice.list')['runs']

def test_fresh_install_takes_one_daily_backup(tmp_path):
    state = j.startup(tmp_path / 'desk.sqlite3')
    assert state['status'] == 'fresh' and state['schema'] == j.SUPPORTED
    assert [b['kind'] for b in state['backups']] == ['daily']
    assert [b['kind'] for b in j.startup(tmp_path / 'desk.sqlite3')['backups']] == ['daily']    # not twice a day
    assert all('/' not in b['name'] and '\\' not in b['name'] for b in state['backups'])


def test_damaged_file_is_set_aside_and_the_newest_good_backup_restored(tmp_path):
    path = tmp_path / 'desk.sqlite3'
    j.startup(path)
    db = j.connect(path); practice(db, 'practice.open', runId='run-1', workspace='w'); db.close()
    good = j.store(path, {'op': 'store.backup'})['saved']
    (tmp_path / 'backups' / 'desk-manual-v3-20991231T000000000000Z.sqlite3').write_bytes(b'not a database')  # newest, unusable
    path.write_bytes(b'\x00garbage' * 64)
    state = j.startup(path)
    assert state['status'] == 'restored' and state['restored'] == good
    assert (tmp_path / state['setAside']).read_bytes().startswith(b'\x00garbage')        # kept, not deleted
    assert listed(path)[0]['id'] == 'run-1'
    path.write_bytes(b'garbage again')
    for b in (tmp_path / 'backups').glob('*.sqlite3'):
        b.unlink()
    assert j.startup(path)['status'] == 'damaged_fresh'


def test_older_data_is_copied_before_migration(tmp_path):
    import sqlite3
    path = tmp_path / 'desk.sqlite3'
    from contextlib import closing
    with closing(sqlite3.connect(path)) as old, old:
        old.execute('CREATE TABLE runs(id TEXT PRIMARY KEY, revision INTEGER NOT NULL, status TEXT NOT NULL, phase TEXT NOT NULL)')
        old.execute("INSERT INTO runs VALUES('r1',1,'paused','search')")
        old.execute('PRAGMA user_version=2')
    state = j.startup(path)
    pre = [b for b in state['backups'] if b['kind'] == 'pre-update']
    assert state['schema'] == 3 and len(pre) == 1 and pre[0]['schema'] == 2
    assert j.inspect(tmp_path / 'backups' / pre[0]['name']) == (True, 2)


def test_data_from_a_newer_build_is_untouched_until_the_person_restores(tmp_path):
    import sqlite3
    path = tmp_path / 'desk.sqlite3'
    j.startup(path)
    db = j.connect(path); practice(db, 'practice.open', runId='run-1', workspace='w'); db.close()
    # What a newer build would do: copy before its migration, then move to schema 4.
    from contextlib import closing
    with closing(j.connect(path)) as db:
        pre = j.take_backup(db, tmp_path / 'backups', 'pre-update')
    with closing(sqlite3.connect(path)) as newer, newer:
        newer.execute('CREATE TABLE future(x)'); newer.execute('PRAGMA user_version=4')
    before = path.read_bytes()
    state = j.startup(path)
    assert state['status'] == 'newer' and state['schema'] == 4 and path.read_bytes() == before
    with pytest.raises(ValueError, match='UNSUPPORTED_SCHEMA'):
        j.connect(path)
    for bad in ('../desk.sqlite3', 'desk-manual-v3-x.sqlite3', None):
        with pytest.raises(ValueError, match='BACKUP_UNKNOWN'):
            j.restore(path, bad)
    state = j.restore(path, pre)
    assert state['status'] == 'restored' and state['schema'] == 3
    assert j.inspect(tmp_path / state['setAside'])[1] == 4                          # the newer data is kept
    assert listed(path)[0]['id'] == 'run-1'


def test_backup_rotation_keeps_the_newest(tmp_path):
    path = tmp_path / 'desk.sqlite3'
    j.startup(path)
    for _ in range(9):
        j.store(path, {'op': 'store.backup'})
    kinds = [b['kind'] for b in j.backups(tmp_path / 'backups')]
    assert kinds.count('manual') == 7 and kinds.count('daily') == 1
    (tmp_path / 'backups' / 'desk-manual-v3-1.sqlite3.tmp').write_bytes(b'partial')
    j.startup(path)
    assert not list((tmp_path / 'backups').glob('*.tmp'))


def test_empty_flag_and_import_of_a_downloaded_backup(tmp_path):
    path = tmp_path / 'desk.sqlite3'
    assert j.startup(path)['empty'] is True
    with closing(j.connect(path)) as db:
        practice(db, 'practice.open', runId='run-1', workspace='w')
    assert j.store(path, {'op': 'store.list'})['empty'] is False
    good = j.store(path, {'op': 'store.backup'})['saved']
    folder = tmp_path / 'backups'
    data = (folder / good).read_bytes()
    (folder / good).unlink()
    (folder / 'download-0123456789abcdef.tmp').write_bytes(data)
    state = j.store(path, {'op': 'store.import', 'name': good, 'tmp': 'download-0123456789abcdef.tmp'})
    assert good in [b['name'] for b in state['backups']] and not list(folder.glob('*.tmp'))
    (folder / 'download-0123456789abcdef.tmp').write_bytes(b'not sqlite')
    with pytest.raises(ValueError, match='BACKUP_UNUSABLE'):
        j.store(path, {'op': 'store.import', 'name': 'desk-manual-v3-20991231T000000000000Z.sqlite3', 'tmp': 'download-0123456789abcdef.tmp'})
    assert not list(folder.glob('*.tmp'))                     # a bad download is removed
    (folder / 'download-0123456789abcdef.tmp').write_bytes(data)
    with pytest.raises(ValueError, match='BACKUP_UNUSABLE'):    # the name must state the real format
        j.store(path, {'op': 'store.import', 'name': 'desk-manual-v2-20991231T000000000000Z.sqlite3', 'tmp': 'download-0123456789abcdef.tmp'})
    for name, tmp in (('../x.sqlite3', 'download-0123456789abcdef.tmp'), (good, '../desk.sqlite3')):
        with pytest.raises(ValueError, match='BACKUP_UNKNOWN'):
            j.store(path, {'op': 'store.import', 'name': name, 'tmp': tmp})


def test_draft_log_holds_metadata_only(tmp_path):
    path = tmp_path / 'desk.sqlite3'
    with closing(j.connect(path)) as db:
        entry = {'op': 'drafts.record', 'id': str(uuid.uuid4()), 'fp': 'ab12cd34ef56', 'recipients': 2, 'outcome': 'created'}
        assert j.drafts(db, entry) == {'recorded': True}
        assert j.drafts(db, {'op': 'drafts.list'})['drafts'][0]['recipients'] == 2
        for bad in ({'fp': 'hiring@x.example'}, {'recipients': 0}, {'recipients': '2'}, {'outcome': 'sent'}, {'id': 'x'}):
            with pytest.raises(ValueError, match='INVALID_DRAFT_RECORD'):
                j.drafts(db, {**entry, 'id': str(uuid.uuid4()), **bad})
        assert j.drafts(db, {'op': 'drafts.list'})['drafts'][0].keys() == {'stamp', 'fp', 'recipients', 'outcome'}


def test_api_usage_metering_and_month_total(tmp_path):
    path = tmp_path / 'desk.sqlite3'
    with closing(j.connect(path)) as db:
        row = {'op': 'api.record', 'model': 'claude-opus-5-5', 'input': 20, 'write5m': 0, 'write1h': 0, 'cacheRead': 0,
               'output': 12, 'usd': 0.00032, 'outcome': 'end_turn', 'prices': '2026-12-21'}
        j.api(db, row)
        j.api(db, {**row, 'model': 'claude-x-9', 'usd': None})
        assert j.api(db, {'op': 'api.month'}) == {'usd': 0.00032, 'unpriced': 1}
        assert [r['usd'] for r in j.api(db, {'op': 'api.list'})['usage']] == [None, 0.00032]
        for bad in ({'input': -1}, {'output': '12'}, {'usd': 5000}, {'model': 'sk-ant-secret key'}, {'outcome': 'Sent!'}, {'prices': 'today'}):
            with pytest.raises(ValueError, match='INVALID_API_RECORD'):
                j.api(db, {**row, **bad})
