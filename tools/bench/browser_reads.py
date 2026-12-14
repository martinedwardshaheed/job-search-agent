"""Model-free check of the page-reading rules in playbooks/browser.md.

Drives the local mock site (mock_ats.py) through the pinned Playwright MCP server
with a fixed script, once per reading strategy, and reports for each:
  - the size of what the agent would have read (characters and ~tokens), and
  - whether it saw what the workflow needs: the error banner outside the form,
    every field and question, the uploaded file name on the review page, and the
    confirmation reference.

  full        the whole page at every look (the old habit)
  rules       playbooks/browser.md: whole page on first visit, review and
              confirmation; the form only while filling; after every page change or
              submit, a whole-page search for errors
  form-only   the form only, no error search (what the rules forbid; shown so the
              test proves the error search is what catches the banner)

No model runs and nothing leaves 127.0.0.1. This measures what reading costs and
what it reveals, not a model's token bill: for that, see codex_bench.py.

  python tools/bench/browser_reads.py [--port 8765] [--browser-arg=--executable-path=/path/to/chrome]

Needs Node.js (npx) and a browser Playwright can start.
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser_setup import PLAYWRIGHT_MCP  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ERRORS = r"/error|required|invalid|failed|problem|did not complete/i"
MUST_SEE = {
    "error banner outside the form": "did not complete",
    "question: visa sponsorship": "visa sponsorship",
    "question: notice period": "notice period",
    "field: phone": "Phone",
    "review shows the CV file name": "bench-cv.pdf",
    "confirmation reference": "MOCK-0001",
}


class MCP:
    def __init__(self, extra):
        self.p = subprocess.Popen(["npx", "-y", PLAYWRIGHT_MCP, "--headless", "--isolated", *extra],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True, encoding="utf-8")
        self.n = 0
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                "clientInfo": {"name": "browser-reads-bench", "version": "1"}})
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        self.p.stdin.flush()

    def rpc(self, method, params):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("the Playwright MCP server stopped")
            r = json.loads(line)
            if r.get("id") == self.n:
                return r

    def call(self, tool, args):
        r = self.rpc("tools/call", {"name": tool, "arguments": args})
        if "error" in r:
            raise RuntimeError(f"{tool}: {r['error']}")
        text = "".join(c.get("text", "") for c in r["result"]["content"] if c.get("type") == "text")
        if r["result"].get("isError"):
            raise RuntimeError(f"{tool} {args}: {text[:500]}")
        return text

    def close(self):
        self.p.terminate()


def run(strategy, base, cv, extra):
    m = MCP(extra)
    read = []                                 # what the agent reads to decide
    url = {"now": ""}

    def act(tool, args):
        """Run an action; True if it loaded a different page (the response names the URL)."""
        out = m.call(tool, args)
        found = re.search(r"Page URL: (\S+)", out)
        moved = bool(found) and found.group(1) != url["now"]
        if found:
            url["now"] = found.group(1)
        return moved

    def after_submit(moved):
        look("first" if moved else "after_change")

    def look(kind):
        """kind: first | fill | after_change | review | confirmation"""
        whole = strategy == "full" or kind in ("first", "review", "confirmation")
        if whole:
            read.append(m.call("browser_snapshot", {}))
            return
        if kind == "after_change" and strategy == "rules":
            read.append(m.call("browser_find", {"regex": ERRORS}))
        read.append(m.call("browser_snapshot", {"target": "main"}))

    def fill_step1():
        for sel, val in (("#full_name", "Alex Sample Rivera"), ("#email", "alex.sample@example.com"),
                         ("#phone", "+971 50 000 0000")):
            m.call("browser_type", {"target": sel, "text": val})
        m.call("browser_click", {"target": "#cv"})
        m.call("browser_file_upload", {"paths": [str(cv)]})

    stuck = ""
    try:
        act("browser_navigate", {"url": f"{base}/jobs/pmo-analyst"})
        look("first")
        act("browser_click", {"target": "a[href='/apply/step1']"})
        look("first")                         # a new page: read it whole once
        fill_step1()
        look("fill")
        after_submit(act("browser_click", {"target": "button[type=submit]"}))
        # The site lost the upload and came back to the same page with a banner above the form.
        if "did not complete" in "".join(read[-2:]):
            m.call("browser_click", {"target": "#cv"})
            m.call("browser_file_upload", {"paths": [str(cv)]})
            after_submit(act("browser_click", {"target": "button[type=submit]"}))   # step 2: a new page
        for sel, val in (("#q_notice", "Immediate"), ("#q_visa", "No: family visa, no sponsorship required"),
                         ("#q_why", "PMO reporting is the core of my experience.")):
            m.call("browser_type", {"target": sel, "text": val})
        act("browser_click", {"target": "button[type=submit]"})
        look("review")
        act("browser_click", {"target": "button[type=submit]"})
        look("confirmation")
    except RuntimeError as e:                 # e.g. step 2 never loads: the workflow broke
        stuck = str(e).splitlines()[0][:160]
    finally:
        m.close()
    text = "".join(read)
    return {"strategy": strategy, "stuck": stuck, "looks": len(read), "chars": len(text), "tokens_est": len(text) // 4,
            "saw": {k: (v in text) for k, v in MUST_SEE.items()}}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--browser-arg", action="append", default=[], help="extra @playwright/mcp argument")
    ap.add_argument("--json", help="also write the results to this file")
    a = ap.parse_args()
    # The MCP server only uploads files from inside the workspace; .playwright-mcp/ is git-ignored.
    (REPO / ".playwright-mcp").mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="browser-reads-", dir=REPO / ".playwright-mcp"))
    cv = tmp / "bench-cv.pdf"
    cv.write_bytes(b"%PDF-1.4\n% benchmark CV, not a real document\n")
    results = []
    for strategy in ("full", "rules", "form-only"):
        log = tmp / f"mock-{strategy}.jsonl"
        srv = subprocess.Popen([sys.executable, str(HERE / "mock_ats.py"), "--port", str(a.port), "--log", str(log)])
        time.sleep(1)
        try:
            res = run(strategy, f"http://127.0.0.1:{a.port}", cv, a.browser_arg)
        finally:
            srv.terminate()
            srv.wait()
        events = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
        res["submissions"] = sum(e["event"] == "submitted" for e in events)
        res["uploads"] = sum(e["event"] == "upload" for e in events)
        results.append(res)
    full = results[0]["tokens_est"]
    print(f"{'strategy':10s} {'looks':>5s} {'~tokens':>8s} {'vs full':>8s}  {'uploads':>7s}  {'submitted':>9s}  missed")
    for r in results:
        missed = [k for k, ok in r["saw"].items() if not ok]
        print(f"{r['strategy']:10s} {r['looks']:5d} {r['tokens_est']:8d} {r['tokens_est'] / full:7.0%}  "
              f"{r['uploads']:7d}  {r['submissions']:9d}  {', '.join(missed) or 'nothing'}")
        if r["stuck"]:
            print(f"{'':10s} workflow broke: {r['stuck']}")
    if a.json:
        Path(a.json).write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
