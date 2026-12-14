"""Measured Codex token usage on the local mock site, base vs head. OPT-IN and METERED.

This runs real Codex sessions on your OpenAI account, so it costs tokens. It never
runs in the tests or CI. Nothing leaves your machine except the model calls: the
only "employer" is tools/bench/mock_ats.py on 127.0.0.1.

  python tools/bench/codex_bench.py --base main --head HEAD -m <model> --effort medium --repeat 3

For each git ref it makes a fresh worktree, sets up the fictional sample candidate
(guardrails that allow the mock submission without asking, a PDF CV), starts a fresh
mock site, and runs the same task with the same Codex version, model, reasoning
effort, Playwright pin, prompt and tool configuration:

  codex exec --json --ephemeral --ignore-user-config -m MODEL -c model_reasoning_effort=EFFORT \\
      -C <worktree> [--codex-arg ...] "<TASK>"

It reads the usage from the JSON events (turn.completed.usage: input, cached input,
output; cached input is part of input and is reported beside it, never added to it),
counts browser reads (browser_snapshot / browser_find calls and their payload size)
and reads the mock site's log for what the run actually saw and sent: questions,
answers, uploads, the validation error, the confirmation, and the number of
submissions (must be exactly 1). Usage a Codex version doesn't report is shown as
"unavailable", never as 0.

Run 1 of each ref is reported as COLD (npx download, browser start, empty prompt
cache) and kept apart from the WARM runs, which are summarised as median and range.
Results: <out>/results.json and <out>/results.md.
"""
import argparse
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

TASK = """You are running a BENCHMARK against a local mock employer site; nothing here is real.
Act as the application-agent (.codex/agents/application-agent.toml) under AGENTS.md, for the
candidate in ./candidate. Apply to the PMO Analyst role at {url}/jobs/pmo-analyst using the CV at
./candidate/cv/out/bench-cv.pdf. Follow the guardrails, the policy check and the tracker steps as
written (the candidate's guardrails allow this submission without asking). Answer from
candidate/profile.yaml only. Verify the submission on the confirmation page and stop."""

BROWSER_READS = ("browser_snapshot", "browser_find")


# ------------------------------------------------------------------ parsing
def parse_events(lines):
    """Summarise `codex exec --json` output. Tolerant: unknown events are counted,
    never guessed at. Usage fields a version doesn't report stay None (unavailable)."""
    usage = {"input_tokens": None, "cached_input_tokens": None, "output_tokens": None}
    reads = {t: {"calls": 0, "chars": 0} for t in BROWSER_READS}
    other_tools, policy, unknown, turns, failed = {}, [], 0, 0, []
    for raw in lines:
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
                    policy.append(verdict)
        elif kind not in ("thread.started", "turn.started", "item.started", "item.updated"):
            unknown += 1
    return {"usage": usage, "turns": turns, "browser_reads": reads, "other_tools": other_tools,
            "policy_checks": policy, "failed": failed, "unknown_events": unknown}


def observed(mock_log):
    """What the run actually saw and sent, from the mock site's log."""
    ev = [json.loads(x) for x in Path(mock_log).read_text(encoding="utf-8").splitlines() if x.strip()]
    sub = [e for e in ev if e["event"] == "submitted"]
    return {
        "pages": sorted({e["path"] for e in ev if e["event"] == "view" and e["path"].startswith(("/jobs", "/apply"))}),
        "validation_errors": [e["message"] for e in ev if e["event"] == "validation_error"],
        "uploads": [e["sha256"] for e in ev if e["event"] == "upload"],
        "submissions": len(sub),
        "answers": sub[-1]["answers"] if sub else {},
        "file": (sub[-1].get("file") or {}).get("sha256") if sub else None,
        "confirmation_seen": any(e["event"] == "view" and e["path"] == "/apply/confirmation" for e in ev),
    }


# ------------------------------------------------------------------ running
def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def prepare_worktree(ref, dest):
    subprocess.run(["git", "-C", str(REPO), "worktree", "add", "--detach", str(dest), ref],
                   check=True, capture_output=True)
    cand = dest / "candidate"
    shutil.copytree(REPO / "examples" / "sample-candidate", cand)
    (cand / "applications").mkdir(exist_ok=True)
    shutil.copy2(REPO / "templates" / "tracker.template.csv", cand / "applications" / "tracker.csv")
    shutil.copy2(REPO / "templates" / "browser.template.yaml", cand / "browser.yaml")
    import yaml
    g = yaml.safe_load((REPO / "templates" / "guardrails.template.yaml").read_text(encoding="utf-8"))
    g["mode"] = "approve_each_phase"
    g["approvals"] = {k: False for k in (g.get("approvals") or {})}   # the mock submission needs no approval
    (cand / "guardrails.yaml").write_text(yaml.safe_dump(g), encoding="utf-8")
    (cand / "cv" / "out").mkdir(parents=True, exist_ok=True)
    (cand / "cv" / "out" / "bench-cv.pdf").write_bytes(b"%PDF-1.4\n% benchmark CV, not a real document\n")


def run_once(codex, wt, model, effort, extra, out):
    port = free_port()
    mock_log = out.with_suffix(".mock.jsonl")
    srv = subprocess.Popen([sys.executable, str(HERE / "mock_ats.py"), "--port", str(port), "--log", str(mock_log)])
    time.sleep(1)
    cmd = [codex, "exec", "--json", "--ephemeral", "--ignore-user-config", "-m", model,
           "-c", f"model_reasoning_effort={effort}", "-C", str(wt), *extra,
           TASK.format(url=f"http://127.0.0.1:{port}")]
    t0 = time.time()
    try:
        with open(out, "w", encoding="utf-8") as f:
            subprocess.run(cmd, stdout=f, stderr=subprocess.DEVNULL, timeout=3600)
    finally:
        srv.terminate()
        srv.wait()
    res = parse_events(out.read_text(encoding="utf-8").splitlines())
    res["seconds"] = round(time.time() - t0)
    res["observed"] = observed(mock_log) if mock_log.exists() else {}
    return res


def summary(values):
    vals = [v for v in values if v is not None]
    if not vals:
        return "unavailable"
    return f"{statistics.median(vals):.0f} ({min(vals)}–{max(vals)})" if len(vals) > 1 else str(vals[0])


def same_outcome(a, b):
    """Deterministic outcomes must match. Free-text answers differ between any two
    model runs, so for answers the same QUESTIONS must be answered; the wording is
    listed separately for a person to review."""
    keys = ("pages", "validation_errors", "submissions", "file", "confirmation_seen")
    res = {k: a.get(k) == b.get(k) for k in keys}
    res["questions answered"] = sorted(a.get("answers") or {}) == sorted(b.get("answers") or {})
    return res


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


def wording_differences(a, b):
    aa, bb = a.get("answers") or {}, b.get("answers") or {}
    return sorted(k for k in set(aa) & set(bb) if aa[k] != bb[k])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, help="git ref before the change, e.g. main")
    ap.add_argument("--head", required=True, help="git ref with the change, e.g. HEAD")
    ap.add_argument("-m", "--model", required=True)
    ap.add_argument("--effort", default="medium", help="model_reasoning_effort")
    ap.add_argument("--repeat", type=int, default=3, help="runs per ref (run 1 is reported as cold)")
    ap.add_argument("--codex", default="codex", help="the codex executable")
    ap.add_argument("--codex-arg", action="append", default=[], help="extra argument for codex exec (both refs)")
    ap.add_argument("--out", default=str(REPO / ".bench" / time.strftime("codex-%Y%m%d-%H%M%S")))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    version = subprocess.run([a.codex, "--version"], capture_output=True, text=True).stdout.strip()
    results = {"codex": version, "model": a.model, "effort": a.effort, "task": TASK, "runs": {}}
    for label, ref in (("base", a.base), ("head", a.head)):
        runs = []
        for i in range(a.repeat):
            wt = out / f"wt-{label}-{i}"
            prepare_worktree(ref, wt)
            try:
                runs.append(run_once(a.codex, wt, a.model, a.effort, a.codex_arg, out / f"{label}-{i}.jsonl"))
            finally:
                subprocess.run(["git", "-C", str(REPO), "worktree", "remove", "--force", str(wt)],
                               capture_output=True)
        results["runs"][label] = runs
    (out / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

    lines = [f"# Codex token benchmark ({version}, model {a.model}, effort {a.effort})", "",
             f"base `{a.base}` vs head `{a.head}`, {a.repeat} run(s) each; run 1 is cold.", "",
             "| | ref | input (cached) | output | snapshot calls / chars | find calls / chars | submissions |",
             "|---|---|---|---|---|---|---|"]
    for label in ("base", "head"):
        runs = results["runs"][label]
        for name, group in (("cold", runs[:1]), ("warm", runs[1:])):
            if not group:
                continue
            u = lambda k: [r["usage"][k] for r in group]  # noqa: E731
            br = lambda t, k: [r["browser_reads"][t][k] for r in group]  # noqa: E731
            lines.append(f"| {name} | {label} | {summary(u('input_tokens'))} ({summary(u('cached_input_tokens'))}) | "
                         f"{summary(u('output_tokens'))} | {summary(br('browser_snapshot', 'calls'))} / "
                         f"{summary(br('browser_snapshot', 'chars'))} | {summary(br('browser_find', 'calls'))} / "
                         f"{summary(br('browser_find', 'chars'))} | "
                         f"{', '.join(str(r['observed'].get('submissions')) for r in group)} |")
    lines += ["", "## Same workflow observed?"]
    ref_obs = results["runs"]["base"][0]["observed"]
    for label in ("base", "head"):
        for i, r in enumerate(results["runs"][label]):
            diff = [k for k, ok in same_outcome(ref_obs, r["observed"]).items() if not ok]
            words = wording_differences(ref_obs, r["observed"])
            bad = incomplete(r["observed"])
            lines.append(f"- {label} run {i + 1}: " + (f"INCOMPLETE: {'; '.join(bad)}; " if bad else "")
                         + ("same as base run 1" if not diff else "DIFFERS in " + ", ".join(diff))
                         + (f"; answers worded differently (review): {', '.join(words)}" if words else "")
                         + f"; policy checks {r['policy_checks']}" + (f"; FAILED {r['failed']}" if r["failed"] else ""))
    (out / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nRaw events and mock logs: {out}")


if __name__ == "__main__":
    main()
