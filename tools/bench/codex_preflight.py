"""Non-metered Playwright preflight for the Codex benchmark. No model turn, no tokens.

  python tools/bench/codex_preflight.py --codex codex --playwright-entry <.../@playwright/mcp/cli.js> \\
      [--playwright-arg=--no-sandbox] [--cwd DIR]

It checks, through Codex itself, that the browser the benchmark runs will work:

1. The Playwright MCP entry point is the pinned version (the pin in .codex/config.toml).
2. `codex app-server` starts with exactly the -c overrides the benchmark passes to
   `codex exec`, a thread starts (no model turn), and `mcpServerStatus/list` shows the
   Playwright server connected with the approved mock browser tools.
3. Through Codex (`mcpServer/tool/call`), the browser opens the mock site on 127.0.0.1,
   a snapshot shows the posting, browser_find finds the Apply link, and the mock site's
   own log shows the visit.

Why -c overrides: the benchmark runs `codex exec --ignore-user-config` so the user's
own config can't change the result. Codex then treats the worktree as an untrusted
project and does not load .codex/config.toml, and it refuses `--trust` together with
`--ignore-user-config`. So the Playwright server is given on the command line, the same
for base and head, as `node <pinned cli.js> <args>`: launching the locally installed
entry point directly, not through npx.

Exit 0 when every check passes, 3 when one fails, with what to do about it.
"""
import argparse
import json
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
REQUIRED_TOOLS = ("browser_navigate", "browser_snapshot", "browser_find")
MOCK_TOOLS = (*REQUIRED_TOOLS, "browser_tabs", "browser_click", "browser_type",
              "browser_fill_form", "browser_file_upload", "browser_take_screenshot",
              "browser_wait_for", "browser_press_key", "browser_select_option")
MOCK_ORIGIN = "--allowed-origins=http://127.0.0.1:*"
DEFAULT_PW_ARGS = ("--headless", "--isolated")


def pinned_version(config=REPO / ".codex" / "config.toml"):
    """The @playwright/mcp version the repo's Codex config pins."""
    m = re.search(r"@playwright/mcp@([0-9][\w.\-]*)", Path(config).read_text(encoding="utf-8"))
    return m.group(1) if m else None


def default_entry():
    p = REPO / "node_modules" / "@playwright" / "mcp" / "cli.js"
    return str(p) if p.exists() else None


def overrides(entry, pw_args=DEFAULT_PW_ARGS, node="node"):
    """Configure the same loopback-only mock browser for preflight and metered runs."""
    entry = str(Path(entry).expanduser().resolve()) if entry else ""
    browser_args = [entry, *(arg for arg in pw_args if arg != MOCK_ORIGIN), MOCK_ORIGIN]
    config = ["-c", 'approval_policy="never"', "-c", "features.apps=false",
              "-c", f"mcp_servers.playwright.command={json.dumps(node)}",
              "-c", f"mcp_servers.playwright.args={json.dumps(browser_args)}",
              "-c", "mcp_servers.playwright.startup_timeout_sec=120",
              "-c", f"mcp_servers.playwright.enabled_tools={json.dumps(MOCK_TOOLS)}",
              "-c", 'mcp_servers.playwright.default_tools_approval_mode="prompt"']
    # Noninteractive exec cannot answer an MCP approval request. Approve only
    # these mock-browser tools. The application still goes through policy.py.
    for tool in MOCK_TOOLS:
        config += ["-c", f'mcp_servers.playwright.tools.{tool}.approval_mode="approve"']
    return config


class AppServer:
    """A minimal JSON-RPC client for `codex app-server` over stdio."""

    def __init__(self, codex, cfg, cwd, err_path):
        self.err = open(err_path, "w", encoding="utf-8")
        self.p = subprocess.Popen([codex, "app-server", *cfg], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=self.err, text=True, encoding="utf-8", errors="replace", cwd=str(cwd))
        self.q, self.n, self.notes = queue.Queue(), 0, []
        threading.Thread(target=lambda: [self.q.put(x) for x in self.p.stdout], daemon=True).start()

    def send(self, msg):
        self.p.stdin.write(json.dumps(msg) + "\n")
        self.p.stdin.flush()

    def rpc(self, method, params, timeout=150):
        self.n += 1
        i = self.n
        self.send({"jsonrpc": "2.0", "id": i, "method": method, "params": params})
        end = time.time() + timeout
        while time.time() < end:
            if self.p.poll() is not None and self.q.empty():
                raise RuntimeError(f"codex app-server exited {self.p.returncode} during {method}")
            try:
                line = self.q.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if m.get("id") == i and ("result" in m or "error" in m):
                if "error" in m:
                    raise RuntimeError(f"{method}: {json.dumps(m['error'])[:500]}")
                return m["result"]
            self.notes.append(m)
        raise RuntimeError(f"{method}: no answer in {timeout}s")

    def close(self):
        try:
            self.p.stdin.close()
            self.p.terminate()
            self.p.wait(timeout=20)
        except Exception:   # noqa: BLE001 - best effort shutdown
            self.p.kill()
        self.err.close()


def wait_for(port, seconds=10):
    import socket
    end = time.time() + seconds
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def tool_text(result):
    return "\n".join(c.get("text", "") for c in (result or {}).get("content") or [] if isinstance(c, dict))


def hint(text):
    """What to do about a browser failure."""
    if "sandboxing failed" in text.lower() or "no-sandbox" in text.lower():
        return ("Chromium can't use its sandbox here (usual when running as root in a container): "
                "pass --playwright-arg=--no-sandbox")
    if "executable doesn't exist" in text.lower() or "browser" in text.lower() and "install" in text.lower():
        return ("Playwright can't find a browser: pass --playwright-arg=--executable-path=<chrome> "
                "or install one with `npx playwright install chromium`")
    return "see the tool output above"


def check(codex, entry, pw_args=DEFAULT_PW_ARGS, node="node", cwd=REPO, workdir=None,
          *, sandbox="workspace-write"):
    """Run every check. Returns (problems, log lines). No model turn is started."""
    log, problems = [], []
    pin = pinned_version()
    if not entry:
        return [f"no Playwright entry point: install the pinned server with "
                f"`npm install --prefix <dir> @playwright/mcp@{pin}` and pass "
                f"--playwright-entry <dir>/node_modules/@playwright/mcp/cli.js"], log
    entry = Path(entry).expanduser().resolve()
    pkg = entry.parent / "package.json"
    if not entry.exists() or not pkg.exists():
        return [f"--playwright-entry {entry} is not an installed @playwright/mcp cli.js"], log
    version = json.loads(pkg.read_text(encoding="utf-8")).get("version")
    if version != pin:
        return [f"--playwright-entry is @playwright/mcp {version}, but .codex/config.toml pins {pin}: "
                f"`npm install --prefix <dir> @playwright/mcp@{pin}`"], log
    log.append(f"entry point: @playwright/mcp {version} (pinned) at {entry}")

    workdir = Path(workdir or tempfile.mkdtemp(prefix="codex-preflight-"))
    workdir.mkdir(parents=True, exist_ok=True)
    mock_log = workdir / "preflight-mock.jsonl"
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    mock = subprocess.Popen([sys.executable, str(HERE / "mock_ats.py"), "--port", str(port), "--log", str(mock_log)])
    srv = None
    try:
        url = f"http://127.0.0.1:{port}/jobs/pmo-analyst"
        if not wait_for(port):
            return ["the mock site did not start on 127.0.0.1 (is another process blocking local ports?)"], log
        srv = AppServer(codex, overrides(entry, pw_args, node), cwd, workdir / "preflight-app-server.stderr.txt")
        srv.rpc("initialize", {"clientInfo": {"name": "codex-bench-preflight", "version": "1"}})
        srv.send({"jsonrpc": "2.0", "method": "initialized"})
        thread = srv.rpc("thread/start", {"cwd": str(cwd), "ephemeral": True,
                                          "approvalPolicy": "never", "sandbox": sandbox})["thread"]["id"]
        log.append("codex app-server: thread started (no model turn)")
        status = srv.rpc("mcpServerStatus/list", {"threadId": thread, "serverName": "playwright"})
        servers = {d.get("name"): d for d in status.get("data") or []}
        pw = servers.get("playwright")
        if not pw:
            return [f"Codex did not load the playwright MCP server from the -c overrides "
                    f"(servers: {sorted(servers)})"], log
        if pw.get("runtimeStatus") != "connected":
            return [f"the playwright MCP server is {pw.get('runtimeStatus')}: check that "
                    f"`{node} {entry} --help` runs"], log
        missing = [t for t in MOCK_TOOLS if t not in (pw.get("tools") or {})]
        if missing:
            return [f"Playwright does not expose {', '.join(missing)} through Codex "
                    "with the mock tool allowlist: is the entry point the pinned version?"], log
        log.append(f"tools through Codex: {', '.join(REQUIRED_TOOLS)} present "
                   f"({len(pw.get('tools') or {})} tools, server {(pw.get('serverInfo') or {}).get('version')})")

        def call(tool, args):
            r = srv.rpc("mcpServer/tool/call", {"server": "playwright", "threadId": thread,
                                                "tool": tool, "arguments": args})
            text = tool_text(r)
            if r.get("isError") or text.lstrip().startswith("### Error"):
                raise RuntimeError(f"{tool} failed: {text[:600]}\n  -> {hint(text)}")
            return text

        text = call("browser_navigate", {"url": url})
        if url not in text:
            return [f"browser_navigate did not reach {url}: {text[:300]}"], log
        text = call("browser_snapshot", {})
        if "PMO Analyst" not in text or "Apply now" not in text:
            return [f"browser_snapshot did not show the mock posting: {text[:300]}"], log
        text = call("browser_find", {"text": "Apply now"})
        if not re.search(r"Found \d+ match", text):
            return [f"browser_find did not find the Apply link: {text[:300]}"], log
        seen = [json.loads(x) for x in mock_log.read_text(encoding="utf-8").splitlines() if x.strip()]
        if not any(e.get("event") == "view" and e.get("path") == "/jobs/pmo-analyst" for e in seen):
            return ["the mock site logged no visit: the browser did not reach 127.0.0.1"], log
        log.append(f"through Codex: opened {url}, read it (snapshot and find), and the mock site logged the visit")
    except RuntimeError as e:
        err = ""
        if srv:
            srv.err.flush()
            err = " ".join(Path(srv.err.name).read_text(encoding="utf-8", errors="replace").split())[-400:]
        problems.append(str(e) + (f"\n  app-server stderr: {err}" if err and "exited" in str(e) else ""))
    except OSError as e:
        problems.append(f"can't start {codex} app-server: {e}")
    finally:
        if srv:
            srv.close()
        mock.terminate()
        mock.wait()
    return problems, log


def auth_problem(codex, env=None):
    """Non-metered: is Codex logged in, or given an API key? It can't tell if quota is left."""
    import os
    env = os.environ if env is None else env
    if env.get("CODEX_API_KEY") or env.get("OPENAI_API_KEY"):
        return None
    try:
        r = subprocess.run([codex, "login", "status"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"can't run `{codex} login status`: {e}"
    if r.returncode != 0:
        return (f"Codex is not logged in ({(r.stdout + r.stderr).strip()[:200]}): "
                f"run `{codex} login`, or set CODEX_API_KEY")
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--codex", default="codex")
    ap.add_argument("--node", default="node", help="the node executable that runs the entry point")
    ap.add_argument("--playwright-entry", default=default_entry(), help="the pinned @playwright/mcp cli.js")
    ap.add_argument("--playwright-arg", action="append", default=None,
                    help=f"argument for the Playwright server (default: {' '.join(DEFAULT_PW_ARGS)})")
    ap.add_argument("--cwd", default=str(REPO), help="the folder Codex starts in")
    a = ap.parse_args(argv)
    pw_args = tuple(a.playwright_arg) if a.playwright_arg else DEFAULT_PW_ARGS
    problems, log = check(a.codex, a.playwright_entry, pw_args, a.node, Path(a.cwd))
    for line in log:
        print("ok:", line)
    auth = auth_problem(a.codex)
    print("auth:", auth or "logged in or API key set (quota can only be seen by running a model turn)")
    for p in problems:
        print("PREFLIGHT FAILED:", p, file=sys.stderr)
    return 3 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
