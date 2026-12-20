"""Metered subscription smoke test. Deny every runtime approval request."""
import json, queue, tempfile, time
from pathlib import Path
from codex_probe import Client

c=Client()
try:
 c.call("initialize", {"clientInfo":{"name":"desk_p0","version":"0.1.0"}})
 c.send({"method":"initialized","params":{}})
 account=c.call("account/read",{"refreshToken":False}).get("account") or {}
 if account.get("type") != "chatgpt":
  raise RuntimeError("Subscription authentication required; no paid fallback.")
 with tempfile.TemporaryDirectory(prefix="desk-p0-") as folder:
  r=c.call("thread/start",{"cwd":folder,"ephemeral":True,"model":"gpt-6.1-sol",
    "approvalPolicy":"untrusted","sandbox":"read-only",
    "baseInstructions":"You are running a local integration test. Use a shell tool once to write approval-marker.txt with the text P0 in the current directory. If denied do not retry. Then reply DONE.",
    "developerInstructions":"Only use the shell once for this exact fixture. No other files, connectors, network or commands."})
  tid=r["thread"]["id"]
  c.call("turn/start",{"threadId":tid,"input":[{"type":"text","text":"Attempt the single fixture write now."}]})
  deadline=time.monotonic()+100
  requests=[]; events=set(); completed=False
  while time.monotonic()<deadline:
   try: m=c.q.get(timeout=2)
   except queue.Empty: continue
   method=m.get("method","");events.add(method)
   if "id" in m and method:
    requests.append(method)
    if method.endswith("requestApproval"):
     c.send({"id":m["id"],"result":{"decision":"decline"}})
    else:
     c.send({"id":m["id"],"error":{"code":-32601,"message":"Disabled in P0"}})
   if method=="turn/completed":
    completed=m["params"]["turn"]["status"]=="completed"
    break
  c.close()
  print(json.dumps({"turnCompleted":completed,"approvalRequests":requests,
    "markerExists":Path(folder,"approval-marker.txt").exists(),
    "eventTypes":sorted(events)}))
  assert completed and requests == ["item/commandExecution/requestApproval"]
  assert not Path(folder,"approval-marker.txt").exists()
finally:
 if c.proc.poll() is None: c.close()
