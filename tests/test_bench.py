"""Benchmark tooling (tools/bench/): deterministic parts only. No model, no browser."""
import json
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
    assert r["policy_checks"] == ["ALLOW"]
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
