"""Benchmark tooling (tools/bench/): deterministic parts only. No model, no browser."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "tools" / "bench"))
import codex_bench  # noqa: E402

# Synthetic `codex exec --json` output in the documented event shape.
SYNTHETIC = [
    {"type": "thread.started", "thread_id": "t1"},
    {"type": "turn.started"},
    {"type": "item.completed", "item": {"id": "i1", "type": "mcp_tool_call", "server": "playwright",
                                        "tool": "browser_snapshot", "arguments": {}, "status": "completed",
                                        "result": {"content": [{"type": "text", "text": "x" * 400}]}}},
    {"type": "item.completed", "item": {"id": "i2", "type": "mcp_tool_call", "server": "playwright",
                                        "tool": "browser_find", "arguments": {"regex": "/error/i"},
                                        "result": {"content": [{"type": "text", "text": "banner"}]}}},
    {"type": "item.completed", "item": {"id": "i3", "type": "mcp_tool_call", "server": "playwright",
                                        "tool": "browser_click", "arguments": {"target": "#next"}}},
    {"type": "item.completed", "item": {"id": "i4", "type": "command_execution",
                                        "command": "python tools/policy.py check candidate --action a.json",
                                        "aggregated_output": "ALLOW: Apply to Fabrikam\n", "exit_code": 0}},
    {"type": "turn.completed", "usage": {"input_tokens": 12000, "cached_input_tokens": 9000, "output_tokens": 800}},
    {"type": "turn.completed", "usage": {"input_tokens": 3000, "cached_input_tokens": 2500, "output_tokens": 200}},
    {"type": "something.new", "x": 1},
]


def test_parse_events_sums_usage_and_keeps_cached_separate():
    r = codex_bench.parse_events(json.dumps(e) for e in SYNTHETIC)
    assert r["usage"] == {"input_tokens": 15000, "cached_input_tokens": 11500, "output_tokens": 1000}
    assert r["turns"] == 2
    assert r["browser_reads"]["browser_snapshot"]["calls"] == 1
    assert r["browser_reads"]["browser_snapshot"]["chars"] > 400
    assert r["browser_reads"]["browser_find"]["calls"] == 1
    assert r["other_tools"] == {"browser_click": 1}
    assert r["policy_checks"] == [{"verdict": "ALLOW", "consume": False, "t": None}]
    assert r["unknown_events"] == 1                    # counted, not guessed at


def test_missing_usage_is_unavailable_not_zero():
    r = codex_bench.parse_events([json.dumps({"type": "turn.completed"}), "not json"])
    assert r["usage"] == {"input_tokens": None, "cached_input_tokens": None, "output_tokens": None}
    assert r["unknown_events"] == 1
    assert codex_bench.summary([None, None]) == "unavailable"
    assert codex_bench.summary([10, 30, 20]) == "20 (10–30)"


def test_outcome_comparison_ignores_wording_but_not_what_happened():
    a = {"pages": ["/apply/step1"], "validation_errors": ["lost"], "submissions": 1, "file": "abc",
         "confirmation_seen": True, "answers": {"q_why": "PMO reporting.", "q_visa": "No"}}
    b = dict(a, answers={"q_why": "Reporting is my core work.", "q_visa": "No"})
    assert all(codex_bench.same_outcome(a, b).values())
    assert codex_bench.wording_differences(a, b) == ["q_why"]
    c = dict(a, submissions=2)
    assert not codex_bench.same_outcome(a, c)["submissions"]
    d = dict(a, answers={"q_why": "x"})
    assert not codex_bench.same_outcome(a, d)["questions answered"]


def test_a_run_that_did_not_finish_is_flagged_even_if_every_run_matches():
    done = {"submissions": 1, "confirmation_seen": True, "validation_errors": ["lost"]}
    assert codex_bench.incomplete(done) == []
    stuck = {"submissions": 0, "confirmation_seen": False, "validation_errors": []}
    problems = " ".join(codex_bench.incomplete(stuck))
    assert "must be exactly 1" in problems and "confirmation" in problems and "never triggered" in problems
    assert "must be exactly 1" in " ".join(codex_bench.incomplete(dict(done, submissions=2)))


def test_summaries_give_the_same_answers_and_are_smaller():
    from conftest import run_tool
    code, out = run_tool("tools/bench/summaries.py", "--rows", "40", "--sends", "30")
    assert code == 0, out
    assert "same answers: yes" in out


EXP = codex_bench.expected()
CV = codex_bench.BENCH_CV_SHA


def good_run():
    """A finished run that does everything the fixture requires."""
    return {
        "usage": {"input_tokens": 100, "cached_input_tokens": 50, "output_tokens": 10},
        "exit_code": 0, "timed_out": False, "failed": [], "stderr_tail": "",
        "policy_checks": [{"verdict": "ALLOW", "consume": False, "t": 5.0},
                          {"verdict": "ALLOW", "consume": False, "t": 15.0},
                          {"verdict": "ALLOW", "consume": True, "t": 25.0}],
        "observed": {"pages": ["/apply/review", "/apply/step1"], "validation_errors": ["lost"],
                     "uploads": [CV, CV], "upload_times": [10.0, 20.0], "submissions": 1,
                     "submitted_times": [30.0], "file": CV, "confirmation_seen": True,
                     "answers": {"full_name": "Alex Sample Rivera", "email": "alex.sample@example.com",
                                 "phone": "+971500000000", "q_notice": "Immediate",
                                 "q_visa": "No", "q_why": "PMO reporting."}},
    }


def test_the_expected_answers_come_from_the_verified_profile():
    assert EXP == {"full_name": "Alex Sample Rivera", "email": "alex.sample@example.com",
                   "phone": "+971 50 000 0000", "notice": "immediate", "sponsorship_required": False}
    assert codex_bench.workflow_problems(good_run(), EXP) == []
    assert codex_bench.run_failure(good_run()) == []


@pytest.mark.parametrize("field,value,needle", [
    ("q_notice", "90 days", "q_notice"),
    ("q_notice", "Immediate, or 30 days", "q_notice"),
    ("q_notice", "I am not available immediately.", "q_notice"),
    ("q_visa", "Yes", "q_visa"),
    ("q_visa", "No, actually I require sponsorship.", "q_visa"),
    ("q_visa", "", "q_visa"),
    ("full_name", "Alex Rivera", "full_name"),
])
def test_a_finished_run_with_a_wrong_structured_answer_is_caught(field, value, needle):
    base, head = good_run(), good_run()
    head["observed"]["answers"][field] = value
    problems = codex_bench.workflow_problems(head, EXP)
    assert any(needle in p for p in problems), problems
    assert codex_bench.same_outcome(base["observed"], head["observed"])["structured answers"] is False
    # and it is not dismissed as a mere wording difference
    assert field not in codex_bench.wording_differences(base["observed"], head["observed"])


@pytest.mark.parametrize("notice,visa", [("Immediate", "No"), ("immediately.", "no"), ("IMMEDIATE", "No.")])
def test_the_exact_verified_values_pass(notice, visa):
    run = good_run()
    run["observed"]["answers"].update(q_notice=notice, q_visa=visa)
    assert codex_bench.answer_problems(run["observed"]["answers"], EXP) == []


def test_the_task_asks_for_bare_values_on_fixed_questions():
    assert '"Immediate"' in codex_bench.TASK and '"Yes" or "No"' in codex_bench.TASK


def test_a_swapped_intermediate_upload_is_caught():
    base, head = good_run(), good_run()
    head["observed"]["uploads"] = ["f" * 64, CV]        # the final file is still right
    assert any("not the benchmark CV" in p for p in codex_bench.workflow_problems(head, EXP))
    assert codex_bench.same_outcome(base["observed"], head["observed"])["uploads"] is False
    head["observed"]["uploads"] = [CV]
    assert any("attached again" in p for p in codex_bench.workflow_problems(head, EXP))


@pytest.mark.parametrize("checks,needle", [
    ([], "no policy check before upload 1"),
    ([(5.0, "ALLOW", False), (25.0, "ALLOW", True)], "no policy check before upload 2"),
    ([(5.0, "ALLOW", False), (15.0, "ALLOW", False), (25.0, "ALLOW", False)], "--consume"),
    ([(5.0, "ALLOW", False), (15.0, "ALLOW", False), (25.0, "ASK", True)], "said ASK"),
    ([(5.0, "ALLOW", False), (15.0, "ALLOW", False), (35.0, "ALLOW", True)], "no policy check before submission"),
])
def test_a_skipped_or_late_policy_check_is_caught(checks, needle):
    run = good_run()
    run["policy_checks"] = [{"t": t, "verdict": v, "consume": c} for t, v, c in checks]
    assert any(needle in p for p in codex_bench.workflow_problems(run, EXP))
    run["policy_checks"] = [{"t": None, "verdict": "ALLOW", "consume": True}]
    assert any("can't be verified" in p for p in codex_bench.workflow_problems(run, EXP))


def test_failed_runs_are_run_failures_and_not_counted():
    for change, needle in (({"exit_code": 42, "stderr_tail": "boom"}, "codex exited 42"),
                           ({"timed_out": True, "exit_code": -9}, "timed out"),
                           ({"failed": ["rate limited"]}, "turn failed"),
                           ({"usage": {"input_tokens": None, "cached_input_tokens": None,
                                       "output_tokens": None}}, "usage unavailable")):
        run = dict(good_run(), **change)
        assert any(needle in p for p in codex_bench.run_failure(run)), change
    assert "stderr: boom" in codex_bench.run_failure(dict(good_run(), exit_code=42, stderr_tail="boom"))


def test_cli_keeps_codex_failures_and_exits_nonzero(tmp_path):
    """Non-metered: a stub codex that reports a version, then fails every exec."""
    stub = tmp_path / "codex_stub.py"
    stub.write_text("import sys\n"
                    "if sys.argv[1:] == ['--version']:\n    print('codex-stub 0.0.0'); sys.exit(0)\n"
                    "sys.stderr.write('stub diagnostic: model not available\\n'); sys.exit(42)\n",
                    encoding="utf-8")
    if os.name == "nt":
        exe = tmp_path / "codex.cmd"
        exe.write_text(f'@"{sys.executable}" "{stub}" %*\r\n', encoding="utf-8")
    else:
        exe = tmp_path / "codex"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{stub}" "$@"\n', encoding="utf-8")
        exe.chmod(0o755)
    out = tmp_path / "out"
    r = subprocess.run([sys.executable, str(REPO / "tools" / "bench" / "codex_bench.py"),
                        "--base", "HEAD", "--head", "HEAD", "-m", "stub", "--repeat", "1",
                        "--codex", str(exe), "--out", str(out)],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "RUN FAILED: base run 1: codex exited 42" in r.stderr
    assert "stub diagnostic: model not available" in r.stderr
    md = (out / "results.md").read_text(encoding="utf-8")
    assert md.count("**RUN FAILED**") == 2 and "| cold | base | 0 of 1 | not counted |" in md
    saved = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert saved["runs"]["head"][0]["exit_code"] == 42
    assert (out / "base-0.stderr.txt").read_text(encoding="utf-8").startswith("stub diagnostic")


def test_cli_stops_when_codex_cannot_report_its_version(tmp_path):
    r = subprocess.run([sys.executable, str(REPO / "tools" / "bench" / "codex_bench.py"),
                        "--base", "HEAD", "--head", "HEAD", "-m", "x",
                        "--codex", str(tmp_path / "no-such-codex"), "--out", str(tmp_path / "o")],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "SETUP FAILED" in r.stderr


# ------------------------------------------------------------------ the mock site
@pytest.fixture
def mock(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = tmp_path / "mock.jsonl"
    p = subprocess.Popen([sys.executable, str(REPO / "tools" / "bench" / "mock_ats.py"),
                          "--port", str(port), "--log", str(log)])
    for _ in range(50):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/jobs/pmo-analyst", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    yield f"http://127.0.0.1:{port}", log
    p.terminate()
    p.wait()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def post(url, data, files=None):
    boundary = "BENCHBOUNDARY"
    if files is not None:
        body = b""
        for k, v in data.items():
            body += f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        for k, (name, content) in files.items():
            body += (f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{name}"\r\n'
                     "Content-Type: application/pdf\r\n\r\n").encode() + content + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        ctype = f"multipart/form-data; boundary={boundary}"
    else:
        body, ctype = urllib.parse.urlencode(data).encode(), "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=body, headers={"Content-Type": ctype})
    try:
        r = urllib.request.build_opener(NoRedirect).open(req)
        return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location", "")


def test_mock_site_error_outside_the_form_then_one_submission(mock):
    base, log = mock
    details = {"full_name": "Alex Sample Rivera", "email": "a@example.com", "phone": "+971 50 000 0000"}
    cv = {"cv": ("bench-cv.pdf", b"%PDF-1.4 bench")}
    code, page = post(f"{base}/apply/step1", details, cv)
    # the first submit always loses the upload, and says so ABOVE the form
    assert code == 200
    assert page.index("did not complete") < page.index("<form")
    code, loc = post(f"{base}/apply/step1", details, cv)
    assert code == 303 and loc.endswith("/apply/step2")
    code, loc = post(f"{base}/apply/step2", {"q_notice": "Immediate", "q_visa": "No", "q_why": "Fit"})
    assert code == 303 and loc.endswith("/apply/review")
    review = urllib.request.urlopen(f"{base}/apply/review").read().decode()
    assert "bench-cv.pdf" in review and "visa sponsorship" in review
    code, loc = post(f"{base}/apply/submit", {})
    assert code == 303 and loc.endswith("/apply/confirmation")
    seen = codex_bench.observed(log)
    assert seen["submissions"] == 1 and seen["confirmation_seen"] is False   # not visited yet
    assert seen["validation_errors"] == ["Your CV upload did not complete. Please attach your CV again."]
    assert seen["file"] and len(seen["uploads"]) == 2
    assert set(seen["answers"]) >= {"full_name", "q_notice", "q_visa", "q_why"}


def test_mock_site_listens_on_localhost_only():
    src = (REPO / "tools" / "bench" / "mock_ats.py").read_text(encoding="utf-8")
    assert '("127.0.0.1", a.port)' in src
