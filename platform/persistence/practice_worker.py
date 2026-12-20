"""Trusted, fixture-only approval bridge. No live candidate path is accepted by the UI."""
import datetime as dt,json,re,shutil,subprocess,sys,uuid
from pathlib import Path
REPO=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(REPO/'tools'))
import policy
from common import file_lock,load_yaml

CV='cv/out/ALEX_SAMPLE_RIVERA_CV_fabrikam_pmo_analyst.pdf'
JOB='https://careers.fabrikam.example/jobs/pmo-analyst-123'
def tool(name,*args):
 r=subprocess.run([sys.executable,str(REPO/'tools'/name),*map(str,args)],capture_output=True,text=True,timeout=90)
 if r.returncode:raise ValueError('FIXTURE_CHECK_FAILED')
 return r.stdout
def checked(root):
 root=Path(root).resolve()
 if not (root/'.desk-fixture').is_file() or root.parent.name.startswith('desk-practice-') is False:raise ValueError('FIXTURE_ONLY')
 return root
def action(root):return json.loads((root/'action.json').read_text())
def show(root):
 a=action(root);bound=policy.payload(a,root)
 return dict(fingerprint=policy.fingerprint(bound),summary='Fabrikam · PMO Analyst · practice portal',payload=bound)
def approve(root,fingerprint,session):
 if not isinstance(session,str) or not session:raise ValueError('SESSION_REQUIRED')
 with file_lock(policy.ledger_path(root).with_name('.approvals.lock'),what='Desk fixture approval'):
  a=action(root);bound=policy.payload(a,root);fp=policy.fingerprint(bound)
  if fingerprint!=fp:raise ValueError('STALE_PAYLOAD')
  verdict,_,_=policy.decide(root,a,dt.date.today())
  if verdict==policy.BLOCK:raise ValueError('POLICY_BLOCK')
  ledger=policy.load_ledger(root)
  # One current approval per fingerprint. A consumed approval is never revived.
  if any(e['fingerprint']==fp and e.get('used') for e in ledger):raise ValueError('APPROVAL_USED')
  if not any(e['fingerprint']==fp and not e.get('used') for e in ledger):
   ledger.append(dict(id=a['id'],summary='Practice application',date=dt.date.today().isoformat(),approved_at=dt.datetime.now().isoformat(),fingerprint=fp,payload=bound,used=False,approved_via='desk_fixture',desk_session=session))
   policy.save_ledger(root,ledger)
 return show(root)
def check(root,consume=False):
 with file_lock(policy.ledger_path(root).with_name('.approvals.lock'),what='Desk fixture check'):
  verdict,_,bound=policy.decide(root,action(root),dt.date.today())
  if verdict!=policy.ALLOW:raise ValueError('POLICY_REVIEW_REQUIRED')
  if consume:
   ledger=policy.load_ledger(root)
   for e in ledger:
    if e['fingerprint']==policy.fingerprint(bound) and not e.get('used'):
     e['used']=True;policy.save_ledger(root,ledger);break
 return {'allowed':True}
def setup(root,target):
 shutil.copytree(REPO/'examples/sample-candidate',root)
 (root/'.desk-fixture').write_text('fictional')
 (root/'applications').mkdir()
 shutil.copyfile(REPO/'templates/tracker.template.csv',root/'applications/tracker.csv')
 shutil.copyfile(REPO/'templates/browser.template.yaml',root/'browser.yaml')
 text=tool('build_cv.py',root,root/'cv/variants/example_variant.yaml')
 docx=re.search(r'wrote (.+?\.docx)',text).group(1).strip()
 tool('docx_to_pdf.py',docx,docx[:-5]+'.pdf')
 tool('postings.py','save',root,'--company','Fabrikam','--role_title','PMO Analyst','--job_url',JOB,'--file',REPO/'examples/sample-postings/fabrikam_pmo_analyst.txt')
 tool('fit_report.py','check',root,root/'cv/fit/example_fit.yaml')
 ident=load_yaml(root/'profile.yaml')['identity']
 answers=dict(full_name=ident['full_name'],email=ident['email'],phone=ident['phone'],q_notice='1 month',q_visa='No',q_why='I am interested in coordinating PMO reporting and project governance.')
 a=dict(id=str(uuid.uuid4()),kind='submit',channel='portal',via='browser',target=target,answers=answers,attachments=[CV],application=dict(company='Fabrikam',role_title='PMO Analyst',job_url=JOB,application_id='',fit_report='cv/fit/example_fit.yaml',cv=CV))
 (root/'action.json').write_text(json.dumps(a))
 return dict(answers=answers,cv=str(root/CV))
def main():
 root=Path(sys.argv[1]);req=json.loads(sys.stdin.read(8192));op=req['op']
 if op=='setup':result=setup(root,req['target'])
 else:
  root=checked(root)
  if op=='show':result=show(root)
  elif op=='approve':result=approve(root,req['fingerprint'],req['session'])
  elif op=='check':result=check(root,req.get('consume',False))
  elif op=='reserve':
   text=tool('tracker.py','reserve',root,'--company','Fabrikam','--role_title','PMO Analyst','--job_url',JOB)
   result={'token':re.search(r'^token: (.+)$',text,re.M).group(1)}
  elif op=='submitting':
   tool('tracker.py','submitting',root,'--company','Fabrikam','--job_url',JOB,'--token',req['token']);result={}
  elif op=='receipt':
   tool('tracker.py','add',root,'--company','Fabrikam','--role_title','PMO Analyst','--field','job_url='+JOB,'--field','status=applied');result={'receipt':'MOCK-0001'}
  else:raise ValueError('INVALID_OPERATION')
 print(json.dumps(result))
if __name__=='__main__':
 try:main()
 except Exception:
  print(json.dumps({'error':'PRACTICE_POLICY_ERROR'}));sys.exit(1)
