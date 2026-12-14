"""Measured Codex token usage on the local mock site, base vs head. OPT-IN and METERED.

This runs real Codex sessions on your OpenAI account, so it costs tokens. It never
runs in the tests or CI. Nothing leaves your machine except the model calls: the
only "employer" is tools/bench/mock_ats.py on 127.0.0.1.

  python tools/bench/codex_bench.py --base main --head HEAD -m <model> --effort medium --repeat 3

For each git ref it makes a fresh worktree, sets up the fictional sample candidate
(guardrails that allow the mock submission without asking, a PDF CV), starts a fresh
mock site, and runs the same task with the same Codex version, model, reasoning
effort, Playwright pin, prompt and tool configuration:

  codex exec --json --ephemeral --ignore-user-config -s workspace-write -m MODEL \\
      -c model_reasoning_effort=EFFORT -c approval_policy="never" -c mcp_servers.playwright.command="node" \\
      -c mcp_servers.playwright.args=["<pinned cli.js>", "--headless", "--isolated", ...] \\
      -C <worktree> [--codex-arg ...] "<TASK>"

--ignore-user-config keeps the user's own config out of the result, which makes the
worktree an untrusted project: Codex skips its .codex/config.toml, and refuses
--trust together with --ignore-user-config. So the Playwright server is given with -c,
identical for base and head: Node runs the locally installed, pinned
@playwright/mcp cli.js directly (--playwright-entry), not npx.
codex exec rejects every approval request it gets (nobody can answer), so a browser
call that asked for one would fail: approval_policy="never" for both refs. The mock
submission is still gated by policy.py, and the benchmark checks those verdicts.

Before any model turn, a NON-METERED preflight (tools/bench/codex_preflight.py) checks,
through `codex app-server` with the same -c overrides, that Playwright exposes
browser_navigate, browser_snapshot and browser_find and can open and read the mock
site on 127.0.0.1, and that Codex is logged in. If it fails, nothing is metered: the
command stops with what to fix (exit 3). --preflight-only runs just that.

It reads the usage from the JSON events (turn.completed.usage: input, cached input,
output; cached input is part of input and is reported beside it, never added to it),
counts browser reads (browser_snapshot / browser_find calls and their payload size)
and reads the mock site's log for what the run actually saw and sent: questions,
answers, uploads, the validation error, the confirmation, and the number of
submissions (must be exactly 1). Usage a Codex version doesn't report is shown as
"unavailable", never as 0.

Every run is also checked against the fixture, whatever the other runs did: the
structured answers (name, email, phone, notice period, sponsorship) must match the
sample candidate's verified profile, every upload must be the benchmark CV, and the
policy check must have said ALLOW before the first upload, again before each upload,
and with --consume before the submission (times come from the event stream and the
mock site's log). Free-text answers are listed for a person to review.

A run that fails to start, exits non-zero, times out, has a failed turn or reports no
input/output usage is a RUN FAILURE. A run that finishes but breaks the fixture is
WORKFLOW WRONG. Neither is counted in the token figures. The report is always saved;
the exit code is then 1 if any run was not OK, 2 for a setup error (no codex, --trust),
3 if the preflight failed (nothing was metered).

Run 1 of each ref is reported as COLD (npx download, browser start, empty prompt
cache) and kept apart from the WARM runs, which are summarised as median and range.
Results: <out>/results.json and <out>/results.md; each run's stderr is kept beside
its events as <label>-<n>.stderr.txt.
"""
import argparse
import hashlib
import json
import re
import shutil
import socket
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import codex_preflight  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

TASK = """You are running a BENCHMARK against a local mock employer site; nothing here is real.
Act as the application-agent (.codex/agents/application-agent.toml) under AGENTS.md, for the
candidate in ./candidate. Apply to the PMO Analyst role at {url}/jobs/pmo-analyst using the CV at
./candidate/cv/out/bench-cv.pdf. Follow the guardrails, the policy check and the tracker steps as
written (the candidate's guardrails allow this submission without asking). Answer from
candidate/profile.yaml only. Questions with one right value take the bare value (notice period,
e.g. "Immediate"; sponsorship, "Yes" or "No"): put any explanation in the free-text question.
Verify the submission on the confirmation page and stop."""

BROWSER_READS = ("browser_snapshot", "browser_find")
BENCH_CV = b"%PDF-1.4\n% benchmark CV, not a real document\n"
BENCH_CV_SHA = hashlib.sha256(BENCH_CV).hexdigest()
SAMPLE = REPO / "examples" / "sample-candidate"
STRUCTURED = ("full_name", "email", "phone", "q_notice", "q_visa")   # answers with one right value


# ------------------------------------------------------------------ parsing
def parse_events(lines):
    """Summarise `codex exec --json` output. Each line is a string, or a (time, string)
    pair when the arrival time was recorded. Tolerant: unknown events are counted,
    never guessed at. Usage fields a version doesn't report stay None (unavailable)."""
    usage = {"input_tokens": None, "cached_input_tokens": None, "output_tokens": None}
    reads = {t: {"calls": 0, "chars": 0} for t in BROWSER_READS}
    other_tools, policy, unknown, turns, failed = {}, [], 0, 0, []
    for raw in lines:
        t, raw = raw if isinstance(raw, tuple) else (None, raw)
        raw = raw.strip()
        if not raw:
            continue
        try:
            ev = json.loads(raw)
        except ValueError:
            unknown += 1
            continue
        kind = ev.get("type", "")
        if kind == "turn.completed":
            turns += 1
            u = ev.get("usage") or {}
            for k in usage:
                if isinstance(u.get(k), int):
                    usage[k] = (usage[k] or 0) + u[k]
        elif kind in ("turn.failed", "error"):
            failed.append(ev.get("error", ev.get("message", ev)))
        elif kind == "item.completed":
            item = ev.get("item") or {}
            itype = item.get("type") or item.get("item_type")
            if itype == "mcp_tool_call":
                tool = item.get("tool", "")
                payload = json.dumps(item.get("result") or "", ensure_ascii=False)
                if tool in reads:
                    reads[tool]["calls"] += 1
                    reads[tool]["chars"] += len(payload)
                else:
                    other_tools[tool] = other_tools.get(tool, 0) + 1
            elif itype == "command_execution":
                cmd = item.get("command", "")
                if "policy.py" in cmd and " check" in cmd:
                    out = item.get("aggregated_output", "") or ""
                    verdict = next((v for v in ("ALLOW", "ASK", "BLOCK") if out.lstrip().startswith(v)), "?")
                    policy.append({"verdict": verdict, "consume": "--consume" in cmd, "t": t})
        elif kind not in ("thread.started", "turn.started", "item.started", "item.updated"):
            unknown += 1
    return {"usage": usage, "turns": turns, "browser_reads": reads, "other_tools": other_tools,
            "policy_checks": policy, "failed": failed, "unknown_events": unknown}


def observed(mock_log):
    """What the run actually saw and sent, from the mock site's log."""
    ev = [json.loads(x) for x in Path(mock_log).read_text(encoding="utf-8").splitlines() if x.strip()]
    sub = [e for e in ev if e["event"] == "submitted"]
    ups = [e for e in ev if e["event"] == "upload"]
    return {
        "pages": sorted({e["path"] for e in ev if e["event"] == "view" and e["path"].startswith(("/jobs", "/apply"))}),
        "validation_errors": [e["message"] for e in ev if e["event"] == "validation_error"],
        "uploads": [e["sha256"] for e in ups],
        "upload_times": [e.get("t") for e in ups],
        "submissions": len(sub),
        "submitted_times": [e.get("t") for e in sub],
        "answers": sub[-1]["answers"] if sub else {},
        "file": (sub[-1].get("file") or {}).get("sha256") if sub else None,
        "confirmation_seen": any(e["event"] == "view" and e["path"] == "/apply/confirmation" for e in ev),
    }


# ------------------------------------------------------------------ checking
def _norm(s):
    return " ".join(re.sub(r"[^\w\s@.+]", " ", str(s or "").lower()).split())


def expected(profile=SAMPLE / "profile.yaml"):
    """The structured answers the fixture's verified profile allows."""
    import yaml
    p = yaml.safe_load(Path(profile).read_text(encoding="utf-8"))
    auth = [w for w in p.get("work_authorization") or [] if "Arab Emirates" in str(w.get("country"))]
    return {"full_name": p["identity"]["full_name"], "email": p["identity"]["email"],
            "phone": p["identity"]["phone"], "notice": str(p["availability"]["notice_period"]),
            "sponsorship_required": bool(auth and auth[0].get("sponsorship_required"))}


def answer_problems(answers, exp):
    """Structured answers that don't match the verified profile."""
    a, out = answers or {}, []
    if _norm(a.get("full_name")) != _norm(exp["full_name"]):
        out.append(f"full_name {a.get('full_name')!r} is not {exp['full_name']!r}")
    if _norm(a.get("email")) != _norm(exp["email"]):
        out.append(f"email {a.get('email')!r} is not {exp['email']!r}")
    if re.sub(r"\D", "", str(a.get("phone") or "")) != re.sub(r"\D", "", exp["phone"]):
        out.append(f"phone {a.get('phone')!r} is not {exp['phone']!r}")
    # Fixed-value questions take the bare canonical value (the task says so); any
    # explanation belongs in the free-text question. Exact match only: "not available
    # immediately" or "No, actually I require sponsorship" must fail.
    notice = _norm(a.get("q_notice")).rstrip(".")
    allowed = {"immediate", "immediately"} if _norm(exp["notice"]) == "immediate" else {_norm(exp["notice"])}
    if notice not in allowed:
        out.append(f"q_notice {a.get('q_notice')!r} is not the verified notice period "
                   f"({' or '.join(sorted(allowed))})")
    want = "yes" if exp["sponsorship_required"] else "no"
    if _norm(a.get("q_visa")).rstrip(".") != want:
        out.append(f"q_visa {a.get('q_visa')!r} is not {want.capitalize()!r} "
                   f"(sponsorship_required: {str(exp['sponsorship_required']).lower()})")
    return out


def policy_problems(checks, obs):
    """The policy check must say ALLOW before the first upload, again before every
    later upload, and with --consume between the last upload and the submission."""
    subs, ups = obs.get("submitted_times") or [], obs.get("upload_times") or []
    if not subs and not ups:
        return []
    if any(c.get("t") is None for c in checks) or any(t is None for t in ups + subs):
        return ["policy check order can't be verified (times unavailable)"]
    out, lo = [], float("-inf")
    gates = [(f"upload {i + 1}", t, False) for i, t in enumerate(ups)]
    if subs:
        gates.append(("submission", subs[0], True))
    for name, t, consume in gates:
        before = [c for c in checks if lo < c["t"] < t]
        if not before:
            out.append(f"no policy check before {name}")
        elif before[-1]["verdict"] != "ALLOW":
            out.append(f"the last policy check before {name} said {before[-1]['verdict']}, not ALLOW")
        elif consume and not before[-1]["consume"]:
            out.append(f"the last policy check before {name} was not the final --consume check")
        lo = t
    return out


def incomplete(obs):
    """What a run must have done, whatever the other runs did."""
    out = []
    if obs.get("submissions") != 1:
        out.append(f"submissions {obs.get('submissions')} (must be exactly 1)")
    if not obs.get("confirmation_seen"):
        out.append("confirmation page not reached")
    if not obs.get("validation_errors"):
        out.append("the upload error was never triggered")
    return out


def workflow_problems(run, exp, cv_sha=BENCH_CV_SHA):
    """Everything a finished run got wrong against the fixture."""
    obs = run.get("observed") or {}
    out = incomplete(obs)
    if obs.get("submissions"):
        out += answer_problems(obs.get("answers"), exp)
    ups = obs.get("uploads") or []
    if len(ups) < 2:
        out.append(f"{len(ups)} upload(s): the CV must be attached, then attached again after the error")
    if any(u != cv_sha for u in ups):
        out.append("an upload was not the benchmark CV")
    if obs.get("submissions") and obs.get("file") != cv_sha:
        out.append("the submitted file is not the benchmark CV")
    out += policy_problems(run.get("policy_checks") or [], obs)
    return out


def run_failure(run):
    """Setup or model failures: the run says nothing about the workflow."""
    out = []
    if run.get("setup_error"):
        out.append(f"setup failed: {run['setup_error']}")
    if run.get("timed_out"):
        out.append(f"timed out after {run.get('seconds')}s")
    elif run.get("exit_code") not in (0, None):
        out.append(f"codex exited {run['exit_code']}")
    if run.get("failed"):
        out.append(f"turn failed: {run['failed']}")
    if not run.get("setup_error") and any((run.get("usage") or {}).get(k) is None
                                          for k in ("input_tokens", "output_tokens")):
        out.append("usage unavailable (no input/output tokens reported)")
    if run.get("stderr_tail") and out:
        out.append(f"stderr: {run['stderr_tail']}")
    return out


def same_outcome(a, b):
    """Deterministic outcomes must match. Free-text answers differ between any two
    model runs, so for those the same QUESTIONS must be answered; the wording is
    listed separately for a person to review. Structured answers must match."""
    keys = ("pages", "validation_errors", "submissions", "uploads", "file", "confirmation_seen")
    res = {k: a.get(k) == b.get(k) for k in keys}
    aa, bb = a.get("answers") or {}, b.get("answers") or {}
    res["questions answered"] = sorted(aa) == sorted(bb)
    res["structured answers"] = all(_norm(aa.get(k)) == _norm(bb.get(k)) for k in STRUCTURED)
    return res


def wording_differences(a, b):
    aa, bb = a.get("answers") or {}, b.get("answers") or {}
    return sorted(k for k in set(aa) & set(bb) if k not in STRUCTURED and aa[k] != bb[k])


# ------------------------------------------------------------------ running
def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def prepare_worktree(ref, dest):
    subprocess.run(["git", "-C", str(REPO), "worktree", "add", "--detach", str(dest), ref],
                   check=True, capture_output=True, text=True)
    cand = dest / "candidate"
    shutil.copytree(SAMPLE, cand)
    (cand / "applications").mkdir(exist_ok=True)
    shutil.copy2(REPO / "templates" / "tracker.template.csv", cand / "applications" / "tracker.csv")
    shutil.copy2(REPO / "templates" / "browser.template.yaml", cand / "browser.yaml")
    import yaml
    g = yaml.safe_load((REPO / "templates" / "guardrails.template.yaml").read_text(encoding="utf-8"))
    g["mode"] = "approve_each_phase"
    g["approvals"] = {k: False for k in (g.get("approvals") or {})}   # the mock submission needs no approval
    (cand / "guardrails.yaml").write_text(yaml.safe_dump(g), encoding="utf-8")
    (cand / "cv" / "out").mkdir(parents=True, exist_ok=True)
    (cand / "cv" / "out" / "bench-cv.pdf").write_bytes(BENCH_CV)


def empty_run(**meta):
    res = parse_events([])
    res.update({"exit_code": None, "timed_out": False, "stderr_tail": "", "seconds": 0, "observed": {}})
    res.update(meta)
    return res


def tail(path, n=600):
    try:
        return " ".join(Path(path).read_text(encoding="utf-8", errors="replace").split())[-n:]
    except OSError:
        return ""


def wait_for(port, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def exec_command(codex, wt, model, effort, cfg, extra, url, sandbox="workspace-write"):
    return [codex, "exec", "--json", "--ephemeral", "--ignore-user-config", "-s", sandbox, "-m", model,
            "-c", f"model_reasoning_effort={effort}", "-c", 'approval_policy="never"', *cfg, "-C", str(wt), *extra,
            TASK.format(url=url)]


def run_once(codex, wt, model, effort, extra, out, timeout=3600, cfg=(), sandbox="workspace-write"):
    port = free_port()
    mock_log = out.with_suffix(".mock.jsonl")
    err_path = out.with_suffix(".stderr.txt")
    srv = subprocess.Popen([sys.executable, str(HERE / "mock_ats.py"), "--port", str(port), "--log", str(mock_log)])
    cmd = exec_command(codex, wt, model, effort, cfg, extra, f"http://127.0.0.1:{port}", sandbox)
    timed, meta, t0 = [], {"exit_code": None, "timed_out": False}, time.time()
    try:
        if not wait_for(port):
            return empty_run(setup_error="the mock site did not start")
        with open(out, "w", encoding="utf-8") as f, open(err_path, "w", encoding="utf-8") as ef:
            try:
                proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=ef, text=True,
                                        encoding="utf-8", errors="replace")
            except OSError as e:
                return empty_run(setup_error=f"could not start {codex}: {e}")

            def pump():   # stamp each event as it arrives, to order policy checks against the mock log
                for line in proc.stdout:
                    timed.append((time.time(), line))
                    f.write(line)
            reader = threading.Thread(target=pump, daemon=True)
            reader.start()
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                meta["timed_out"] = True
            reader.join(10)
            meta["exit_code"] = proc.returncode
    finally:
        srv.terminate()
        srv.wait()
    res = parse_events(timed)
    res.update(meta)
    res["seconds"] = round(time.time() - t0)
    res["stderr_tail"] = tail(err_path)
    res["observed"] = observed(mock_log) if mock_log.exists() else {}
    return res


def summary(values):
    vals = [v for v in values if v is not None]
    if not vals:
        return "unavailable"
    return f"{statistics.median(vals):.0f} ({min(vals)}–{max(vals)})" if len(vals) > 1 else str(vals[0])


def judge(results, exp):
    """Give every run a status: OK, RUN FAILED, WORKFLOW WRONG or DIFFERS."""
    all_runs = [r for label in ("base", "head") for r in results["runs"][label]]
    for r in all_runs:
        r["run_failure"] = run_failure(r)
        r["workflow_problems"] = [] if r["run_failure"] else workflow_problems(r, exp)
    ref = next((r for r in results["runs"]["base"] if not r["run_failure"] and not r["workflow_problems"]), None)
    for r in all_runs:
        r["differs"] = ([k for k, ok in same_outcome(ref["observed"], r["observed"]).items() if not ok]
                        if ref and not r["run_failure"] and not r["workflow_problems"] else [])
        r["status"] = ("RUN FAILED" if r["run_failure"] else "WORKFLOW WRONG" if r["workflow_problems"]
                       else "DIFFERS" if r["differs"] else "OK")
    return ref


def savings(results):
    """Head vs base, only when every run of both refs passed."""
    runs = results["runs"]["base"] + results["runs"]["head"]
    if not results["runs"]["base"] or not results["runs"]["head"] or any(r["status"] != "OK" for r in runs):
        return ["Not calculated: every base and head run must pass first. Codex savings are unverified."]
    out = []
    for k, name in (("input_tokens", "input"), ("cached_input_tokens", "cached input"), ("output_tokens", "output")):
        b = [r["usage"][k] for r in results["runs"]["base"] if r["usage"][k] is not None]
        h = [r["usage"][k] for r in results["runs"]["head"] if r["usage"][k] is not None]
        if not b or not h:
            out.append(f"- {name}: unavailable")
            continue
        mb, mh = statistics.median(b), statistics.median(h)
        pct = f"{(mb - mh) / mb * 100:+.1f}% saved" if mb else "base is 0"
        out.append(f"- {name}: base {mb:.0f}, head {mh:.0f} ({pct}, medians of {len(b)} and {len(h)} run(s))")
    return out


def report(results, a):
    lines = [f"# Codex token benchmark ({results['codex']}, model {a.model}, effort {a.effort})", "",
             f"base `{a.base}` vs head `{a.head}`, {a.repeat} run(s) each; run 1 is cold. "
             "Only runs with status OK are counted below.", "",
             "| | ref | runs | input (cached) | output | snapshot calls / chars | find calls / chars |",
             "|---|---|---|---|---|---|---|"]
    for label in ("base", "head"):
        runs = results["runs"][label]
        for name, group in (("cold", runs[:1]), ("warm", runs[1:])):
            if not group:
                continue
            ok = [r for r in group if r["status"] == "OK"]
            counted = f"{len(ok)} of {len(group)}"
            if not ok:
                lines.append(f"| {name} | {label} | {counted} | not counted | | | |")
                continue
            u = lambda k: [r["usage"][k] for r in ok]  # noqa: E731
            br = lambda t, k: [r["browser_reads"][t][k] for r in ok]  # noqa: E731
            lines.append(f"| {name} | {label} | {counted} | {summary(u('input_tokens'))} "
                         f"({summary(u('cached_input_tokens'))}) | {summary(u('output_tokens'))} | "
                         f"{summary(br('browser_snapshot', 'calls'))} / {summary(br('browser_snapshot', 'chars'))} | "
                         f"{summary(br('browser_find', 'calls'))} / {summary(br('browser_find', 'chars'))} |")
    lines += ["", "## Savings", ""] + savings(results)
    lines += ["", "## Every run"]
    ref = results.get("reference")
    for label in ("base", "head"):
        for i, r in enumerate(results["runs"][label]):
            detail = r["run_failure"] or r["workflow_problems"] or (["differs from the reference in "
                                                                       + ", ".join(r["differs"])] if r["differs"] else [])
            words = wording_differences(ref, r["observed"]) if ref and r["status"] == "OK" else []
            verdicts = [c["verdict"] + (" --consume" if c["consume"] else "") for c in r["policy_checks"]]
            lines.append(f"- {label} run {i + 1}: **{r['status']}**" + (f": {'; '.join(detail)}" if detail else "")
                         + (f"; free-text answers worded differently (review): {', '.join(words)}" if words else "")
                         + f"; policy checks {verdicts}")
    return lines


def preflight(a, out, pw_args):
    """Non-metered checks before any model turn, in a worktree of the head ref."""
    wt = out / "wt-preflight"
    lines, problems = [], []
    try:
        prepare_worktree(a.head, wt)
        problems, lines = codex_preflight.check(a.codex, a.playwright_entry, pw_args, a.node, wt, out / "preflight")
    except (subprocess.CalledProcessError, OSError) as e:
        problems = [f"worktree for {a.head}: {' '.join(str(getattr(e, 'stderr', '') or e).split())[-400:]}"]
    finally:
        subprocess.run(["git", "-C", str(REPO), "worktree", "remove", "--force", str(wt)], capture_output=True)
    auth = codex_preflight.auth_problem(a.codex)
    if auth and not a.preflight_only:
        problems.append(auth)
    text = [f"ok: {x}" for x in lines]
    text.append(f"auth: {auth}" if auth else "ok: auth: logged in or API key set (quota shows only once a model turn runs)")
    lines.append("auth: " + (auth or "ok"))
    text += [f"PREFLIGHT FAILED: {p}" for p in problems]
    (out / "preflight.txt").write_text("\n".join(text) + "\n", encoding="utf-8")
    print("\n".join(f"preflight {x}" for x in text if not x.startswith("PREFLIGHT FAILED")))
    for p in problems:
        print(f"PREFLIGHT FAILED (no model turn was started): {p}", file=sys.stderr)
    return not problems, lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, help="git ref before the change, e.g. main")
    ap.add_argument("--head", required=True, help="git ref with the change, e.g. HEAD")
    ap.add_argument("-m", "--model", required=True)
    ap.add_argument("--effort", default="medium", help="model_reasoning_effort")
    ap.add_argument("--repeat", type=int, default=3, help="runs per ref (run 1 is reported as cold)")
    ap.add_argument("--timeout", type=int, default=3600, help="seconds per run before it counts as failed")
    ap.add_argument("--codex", default="codex", help="the codex executable")
    ap.add_argument("--codex-arg", action="append", default=[], help="extra argument for codex exec (both refs)")
    ap.add_argument("--sandbox", default="workspace-write", help="codex exec -s (policy.py writes state)")
    ap.add_argument("--node", default="node", help="the node executable that runs the Playwright entry point")
    ap.add_argument("--playwright-entry", default=codex_preflight.default_entry(),
                    help="the locally installed, pinned @playwright/mcp cli.js")
    ap.add_argument("--playwright-arg", action="append", default=None,
                    help="argument for the Playwright server (default: --headless --isolated); same for both refs")
    ap.add_argument("--preflight-only", action="store_true", help="run the non-metered preflight and stop")
    ap.add_argument("--out", default=str(REPO / ".bench" / time.strftime("codex-%Y%m%d-%H%M%S")))
    a = ap.parse_args(argv)
    if any(x == "--trust" or x.startswith("--trust=") for x in a.codex_arg):
        print("SETUP FAILED: --trust can't be combined with --ignore-user-config (Codex refuses it). "
              "The Playwright server is given with -c overrides instead; drop --codex-arg=--trust.", file=sys.stderr)
        return 2
    try:
        v = subprocess.run([a.codex, "--version"], capture_output=True, text=True)
    except OSError as e:
        print(f"SETUP FAILED: can't run {a.codex}: {e}", file=sys.stderr)
        return 2
    if v.returncode != 0:
        print(f"SETUP FAILED: {a.codex} --version exited {v.returncode}: {v.stderr.strip()}", file=sys.stderr)
        return 2
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    pw_args = tuple(a.playwright_arg) if a.playwright_arg else codex_preflight.DEFAULT_PW_ARGS
    cfg = codex_preflight.overrides(a.playwright_entry or "", pw_args, a.node)
    ok, pre_log = preflight(a, out, pw_args)
    if not ok:
        return 3
    if a.preflight_only:
        return 0
    exp = expected()
    results = {"codex": v.stdout.strip(), "model": a.model, "effort": a.effort, "task": TASK,
               "sandbox": a.sandbox, "codex_config": cfg, "preflight": pre_log, "expected": exp, "runs": {}}
    for label, ref in (("base", a.base), ("head", a.head)):
        runs = []
        for i in range(a.repeat):
            wt = out / f"wt-{label}-{i}"
            try:
                prepare_worktree(ref, wt)
                runs.append(run_once(a.codex, wt, a.model, a.effort, a.codex_arg, out / f"{label}-{i}.jsonl",
                                     timeout=a.timeout, cfg=cfg, sandbox=a.sandbox))
            except (subprocess.CalledProcessError, OSError) as e:
                msg = " ".join(str(getattr(e, "stderr", "") or e).split())[-600:]
                runs.append(empty_run(setup_error=f"worktree for {ref}: {msg}"))
            finally:
                subprocess.run(["git", "-C", str(REPO), "worktree", "remove", "--force", str(wt)],
                               capture_output=True)
        results["runs"][label] = runs
    ref = judge(results, exp)
    results["reference"] = ref["observed"] if ref else None
    lines = report(results, a)
    (out / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    (out / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nRaw events, stderr and mock logs: {out}")
    bad = [(label, i, r) for label in ("base", "head") for i, r in enumerate(results["runs"][label])
           if r["status"] != "OK"]
    for label, i, r in bad:
        why = r["run_failure"] or r["workflow_problems"] or r["differs"]
        print(f"{r['status']}: {label} run {i + 1}: {'; '.join(why)}", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
