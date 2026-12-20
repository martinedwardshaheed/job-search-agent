"""Read-only local subscription preflight. Never stores account identifiers or tokens."""
import json
import queue
import shutil
import subprocess
import threading
import time

class Client:
    def __init__(self):
        self.proc = subprocess.Popen([shutil.which("codex"), "app-server"], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                     encoding="utf-8")
        self.q = queue.Queue()
        self.seq = 0
        threading.Thread(target=self.read, daemon=True).start()
    def read(self):
        for line in self.proc.stdout:
            try:
                self.q.put(json.loads(line))
            except ValueError:
                pass
    def send(self, value):
        self.proc.stdin.write(json.dumps(value) + "\n")
        self.proc.stdin.flush()
    def call(self, method, params=None):
        self.seq += 1
        self.send({"id": self.seq, "method": method, "params": params or {}})
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            m = self.q.get(timeout=max(0.1, deadline-time.monotonic()))
            if m.get("id") == self.seq:
                if "error" in m:
                    raise RuntimeError("Protocol error " + str(m["error"].get("code")))
                return m["result"]
        raise TimeoutError(method)
    def close(self):
        if self.proc.poll() is not None:
            return
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            self.proc.wait(timeout=5)

if __name__ == "__main__":
    c = Client()
    try:
        c.call("initialize", {"clientInfo": {"name": "desk_p0", "version": "0.1.0"}})
        c.send({"method": "initialized", "params": {}})
        account = c.call("account/read", {"refreshToken": False})
        a = account.get("account") or {}
        if a.get("type") != "chatgpt":
            raise RuntimeError("Subscription sign-in required. No API fallback will run.")
        print(json.dumps({"authType": a.get("type"), "plan": a.get("planType"),
                          "requiresOpenaiAuth": account.get("requiresOpenaiAuth")}))
        quotas = c.call("account/rateLimits/read")
        print(json.dumps({"quotaReadable": bool(quotas), "quotaWindows": list(quotas.keys())}))
        models = c.call("model/list")
        print(json.dumps({"models": [m.get("id") for m in models.get("data", [])]}))
    finally:
        c.close()
