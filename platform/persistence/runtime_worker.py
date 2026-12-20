"""Native-client subscription adapters. Only a fixed diagnostic task is exposed."""
import json, os, queue, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parents[1]/'persistence'))
from journal import connect
sys.path.insert(0,str(Path(__file__).parents[1]/'p0'))
from codex_probe import Client

PROVIDERS=('codex','claude')
EMPTY={'input':None,'cachedInput':None,'cacheWrite':None,'output':None}
def number(v):return v if type(v) in (int,float) and v>=0 else None
def usage_claude(u):
    ordinary=number(u.get('input_tokens'));read=number(u.get('cache_read_input_tokens'));write=number(u.get('cache_creation_input_tokens'))
    total=sum(v or 0 for v in (ordinary,read,write)) if any(v is not None for v in (ordinary,read,write)) else None
    return dict(input=total,cachedInput=read,cacheWrite=write,output=number(u.get('output_tokens')))
def usage_codex(u):
    return dict(input=number(u.get('inputTokens')),cachedInput=number(u.get('cachedInputTokens')),cacheWrite=None,output=number(u.get('outputTokens')))
def quota_codex(q):
    rate=q.get('rateLimits') or {}
    windows=[w for w in (rate.get('primary'),rate.get('secondary')) if isinstance(w,dict)]
    blocked=[w for w in windows if (number(w.get('usedPercent')) or 0)>=100]
    selected=(blocked or windows or [{}])[0]
    return {'usedPercent':number(selected.get('usedPercent')),'resetsAt':number(selected.get('resetsAt'))}, bool(blocked or q.get('ordinaryUsageAllowed') is False)

def inspect(provider,check=False):
    if provider not in PROVIDERS:raise ValueError('INVALID_PROVIDER')
    keys=('OPENAI_API_KEY',) if provider=='codex' else ('ANTHROPIC_API_KEY','ANTHROPIC_AUTH_TOKEN','CLAUDE_CODE_OAUTH_TOKEN','CLAUDE_CODE_USE_BEDROCK','CLAUDE_CODE_USE_VERTEX','CLAUDE_CODE_USE_FOUNDRY')
    if any(os.environ.get(k) for k in keys):raise ValueError('PAID_CREDENTIALS_PRESENT')
    if not shutil.which(provider):raise ValueError('CLIENT_NOT_INSTALLED')
    state=dict(provider=provider,status='connected',plan=None,quota=None,usage=EMPTY.copy(),lastError=None,lastCheck=None)
    if provider=='claude':
        r=subprocess.run(['claude','auth','status','--json'],capture_output=True,text=True,timeout=15)
        try:a=json.loads(r.stdout)
        except ValueError:raise ValueError('SIGN_IN_REQUIRED')
        if a.get('authMethod')!='claude.ai' or not a.get('loggedIn'):raise ValueError('SIGN_IN_REQUIRED')
        state['plan']=a.get('subscriptionType') if a.get('subscriptionType') in ('pro','max','team','enterprise','ultra') else None
        if check:
            with tempfile.TemporaryDirectory(prefix='desk-runtime-') as cwd:
                args=['claude','-p','Reply exactly THE_DESK_OK. Do not use tools.','--output-format','json','--model','sonnet','--restricted','--tools','','--strict-mcp-config','--mcp-config','{"mcpServers":{}}','--permission-prompts','none','--no-session-persistence','--max-turns','1']
                result=subprocess.run(args,cwd=cwd,capture_output=True,text=True,timeout=90)
                try:m=json.loads(result.stdout)
                except ValueError:raise ValueError('RUNTIME_FAILED')
                if m.get('is_error') or result.returncode:
                    if 'limit' in str(m).lower():raise ValueError('USAGE_LIMIT')
                    raise ValueError('RUNTIME_FAILED')
                state['usage']=usage_claude(m.get('usage') or {})
                state['lastCheck']='passed'
    else:
        c=Client()
        try:
            c.call('initialize',{'clientInfo':{'name':'desk_p2','version':'0.2.0'}})
            c.send({'method':'initialized','params':{}})
            a=c.call('account/read',{'refreshToken':False}).get('account') or {}
            if a.get('type')!='chatgpt':raise ValueError('SIGN_IN_REQUIRED')
            state['plan']=a.get('planType') if a.get('planType') in ('plus','pro','team','business','enterprise','free','edu') else None
            try:state['quota'],limited=quota_codex(c.call('account/rateLimits/read'))
            except Exception:state['quota']=None;limited=False
            if limited:state['status']='limited'
            if check and not limited:
                with tempfile.TemporaryDirectory(prefix='desk-runtime-') as cwd:
                    t=c.call('thread/start',{'cwd':cwd,'ephemeral':True,'model':'gpt-6.1-sol','approvalPolicy':'untrusted','sandbox':'read-only','baseInstructions':'Reply exactly THE_DESK_OK. Do not invoke any tool.','config':{'mcp_servers':{}}})
                    c.call('turn/start',{'threadId':t['thread']['id'],'input':[{'type':'text','text':'Reply THE_DESK_OK.'}]})
                    deadline=time.monotonic()+90;completed=False
                    while time.monotonic()<deadline:
                        try:m=c.q.get(timeout=2)
                        except queue.Empty:continue
                        method=m.get('method','')
                        if method and 'id' in m:
                            if method.endswith('requestApproval'):c.send({'id':m['id'],'result':{'decision':'decline'}})
                            else:c.send({'id':m['id'],'error':{'code':-32601,'message':'Unavailable'}})
                        if method=='thread/tokenUsage/updated':
                            state['usage']=usage_codex((m.get('params',{}).get('tokenUsage') or {}).get('total') or {})
                        if method=='turn/completed':
                            turn=m['params']['turn']
                            if turn.get('status')!='completed':
                                if 'usageLimit' in str(turn):raise ValueError('USAGE_LIMIT')
                                raise ValueError('RUNTIME_FAILED')
                            completed=True;break
                    c.close()
                    if not completed:raise ValueError('RUNTIME_TIMEOUT')
                    state['lastCheck']='passed'
        finally:c.close()
    return state

def rows(db):
    result=[]
    for provider in PROVIDERS:
        r=db.execute('SELECT state FROM runtime_connections WHERE provider=?',(provider,)).fetchone()
        state=json.loads(r[0]) if r else dict(provider=provider,status='disconnected',plan=None,quota=None,usage=EMPTY.copy(),lastError=None,lastCheck=None)
        u=db.execute('SELECT input,cached_input,cache_write,output FROM runtime_usage WHERE provider=?',(provider,)).fetchall()
        state['usage']={k:sum(r[i] for r in u if r[i] is not None) if any(r[i] is not None for r in u) else None for i,k in enumerate(EMPTY)}
        result.append(state)
    return dict(connections=result,busy=False)

def main():
    req=json.loads(sys.stdin.read(4096));db=connect(sys.argv[1]);op=req['op']
    if op=='restore':
        with db:db.execute('DELETE FROM runtime_connections')
    elif op in ('refresh','disconnect','check'):
        provider=req['provider']
        if provider not in PROVIDERS:raise ValueError('INVALID_PROVIDER')
        if op=='check' and db.execute('SELECT 1 FROM runtime_usage WHERE provider=? AND request_id=?',(provider,req['requestId'])).fetchone():
            print(json.dumps(rows(db)));db.close();return
        state=dict(provider=provider,status='disconnected',plan=None,quota=None,usage=EMPTY.copy(),lastError=None,lastCheck=None)
        if op!='disconnect':
            try:state=inspect(provider,op=='check')
            except Exception as e:
                code=str(e) if isinstance(e,ValueError) else 'RUNTIME_UNAVAILABLE'
                state.update(status='limited' if code=='USAGE_LIMIT' else 'unavailable',lastError=code)
        with db:
            if op=='check' and state['lastCheck']=='passed':
                u=state['usage']
                db.execute('INSERT OR IGNORE INTO runtime_usage VALUES(?,?,?,?,?,?)',(provider,req['requestId'],u['input'],u['cachedInput'],u['cacheWrite'],u['output']))
            db.execute('INSERT OR REPLACE INTO runtime_connections VALUES(?,?)',(provider,json.dumps(state)))
    elif op!='snapshot':raise ValueError('INVALID_OPERATION')
    print(json.dumps(rows(db)));db.close()
if __name__=='__main__':main()
