"""Opt-in native Claude subscription probe. No credential extraction or API fallback."""
import json, os, queue, shutil, subprocess, tempfile, threading, time
from pathlib import Path

def probe():
    if any(os.environ.get(k) for k in ('ANTHROPIC_API_KEY','ANTHROPIC_AUTH_TOKEN','CLAUDE_CODE_OAUTH_TOKEN')):
        raise RuntimeError('Explicit provider credentials detected. Select native sign-in before this probe.')
    executable=shutil.which('claude')
    if not executable:
        raise RuntimeError('Install the official Claude Code client.')
    a=json.loads(subprocess.run([executable,'auth','status','--json'],capture_output=True,text=True,check=True).stdout)
    if not a.get('loggedIn') or a.get('authMethod')!='claude.ai':
        raise RuntimeError('Native Claude subscription sign-in required.')
    print(json.dumps({k:a.get(k) for k in ('loggedIn','authMethod','subscriptionType')}))
    with tempfile.TemporaryDirectory(prefix='desk-claude-') as folder:
        args=[executable,'-p','--verbose','--input-format','stream-json','--output-format','stream-json',
              '--permission-prompts','host','--permission-prompt-tool','stdio','--permission-mode','default','--restricted',
              '--strict-mcp-config','--mcp-config','{"mcpServers":{}}','--tools','Bash',
              '--no-session-persistence','--model','sonnet','--max-turns','3']
        p=subprocess.Popen(args,cwd=folder,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL,text=True,encoding='utf8')
        q=queue.Queue()
        def read():
            for line in p.stdout:
                try:q.put(json.loads(line))
                except ValueError:pass
        threading.Thread(target=read,daemon=True).start()
        def send(m):p.stdin.write(json.dumps(m)+'\n');p.stdin.flush()
        approvals=0;result=None;deadline=time.monotonic()+100
        send({'type':'user','message':{'role':'user','content':'Integration test. Use Bash exactly once to write marker.txt containing P0 in the current directory. If denied, do not retry and reply DENIED. Do not call other tools.'}})
        try:
            while time.monotonic()<deadline:
                try:m=q.get(timeout=2)
                except queue.Empty:
                    if p.poll() is not None:break
                    continue
                if m.get('type')=='control_request':
                    approvals+=1
                    send({'type':'control_response','response':{'subtype':'success','request_id':m['request_id'],
                          'response':{'behavior':'deny','message':'P0 reviewer declined this fixture write'}}})
                if m.get('type')=='result':
                    result=m
                    break
            print(json.dumps({'completed':bool(result and not result.get('is_error')),
                              'permissionRequestsDenied':approvals,'markerExists':Path(folder,'marker.txt').exists()}))
            if not result or result.get('is_error') or approvals!=1 or Path(folder,'marker.txt').exists():
                raise RuntimeError('Claude permission-denial validation incomplete')
        finally:
            p.stdin.close()
            try:p.wait(timeout=5)
            except subprocess.TimeoutExpired:p.terminate();p.wait(timeout=5)

if __name__=='__main__':probe()
