"""Native subscription accounting uses canonical totals and never prices a subscription."""
import importlib.util
import json
import sys
from pathlib import Path
import pytest
spec=importlib.util.spec_from_file_location('desk_runtime',Path(__file__).parents[1]/'platform/persistence/runtime_worker.py')
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)

def test_usage_normalization_and_unknowns():
    assert r.usage_claude(dict(input_tokens=10,cache_read_input_tokens=20,cache_creation_input_tokens=5,output_tokens=3))==dict(input=35,cachedInput=20,cacheWrite=5,output=3)
    assert r.usage_codex(dict(inputTokens=35,cachedInputTokens=20,outputTokens=3))['input']==35
    assert r.usage_codex({})==r.EMPTY
    assert r.number(True) is None

def test_quota_windows_and_reset():
    quota,limited=r.quota_codex({'rateLimits':{'primary':{'usedPercent':20},'secondary':{'usedPercent':100,'resetsAt':123}}})
    assert limited and quota=={'usedPercent':100,'resetsAt':123}
    assert not r.quota_codex({})[1]
    assert r.quota_codex({'ordinaryUsageAllowed':False})[1]

@pytest.mark.parametrize('provider,key',[('codex','OPENAI_API_KEY'),('claude','ANTHROPIC_API_KEY')])
def test_no_paid_credential_fallback(monkeypatch,provider,key):
    monkeypatch.setenv(key,'fixture')
    with pytest.raises(ValueError,match='PAID_CREDENTIALS_PRESENT'):r.inspect(provider)

def test_usage_persistence_dedup_disconnect_and_restore(tmp_path,monkeypatch,capsys):
    db=tmp_path/'journal.sqlite3';calls=[]
    def inspect(provider,check):
        calls.append(check)
        return dict(provider=provider,status='connected',plan='pro',quota=None,usage=dict(input=100,cachedInput=80,cacheWrite=0,output=2),lastError=None,lastCheck='passed')
    monkeypatch.setattr(r,'inspect',inspect)
    class Input:
        def __init__(self,value):self.value=value
        def read(self,*args):return json.dumps(self.value)
    def invoke(op):
        monkeypatch.setattr(sys,'argv',['worker',str(db)])
        monkeypatch.setattr(sys,'stdin',Input(dict(op=op,provider='claude',requestId='one')))
        r.main();return json.loads(capsys.readouterr().out)
    assert invoke('check')['connections'][1]['usage']['input']==100
    assert invoke('check')['connections'][1]['usage']['input']==100
    assert calls==[True]
    assert invoke('disconnect')['connections'][1]['status']=='disconnected'
    assert invoke('restore')['connections'][1]['usage']['cachedInput']==80
    assert invoke('snapshot')['connections'][1]['quota'] is None

def test_limit_is_persisted_without_consumption(tmp_path,monkeypatch,capsys):
    monkeypatch.setattr(sys,'argv',['worker',str(tmp_path/'db')])
    monkeypatch.setattr(sys,'stdin',type('Input',(),{'read':lambda *_:json.dumps(dict(op='check',provider='codex',requestId='limit'))})())
    def limited(*args):raise ValueError('USAGE_LIMIT')
    monkeypatch.setattr(r,'inspect',limited);r.main()
    state=json.loads(capsys.readouterr().out)['connections'][0]
    assert state['status']=='limited'
    assert state['usage']==r.EMPTY
