"""Issue #13: in Codex, an outbound action goes out only after the candidate's yes.

These tests play the agent's side of the procedure in AGENTS.md against a mock email
sender and the mock application site (tools/bench/mock_ats.py), and count what
actually reached them, not only exit codes. "Inside Codex" is the environment Codex
gives the commands it runs; whether Codex would ask the candidate before `approve`
depends on the project rule .codex/rules/policy.rules and on the project being trusted.
"""
import json
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import REPO

TODAY = "2026-12-14"
POLICY = REPO / "tools" / "policy.py"
TRACKER = REPO / "tools" / "tracker.py"


def run(*args, env=None, cwd=REPO):
    r = subprocess.run([sys.executable, *map(str, args)], cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env)
    return r.returncode, r.stdout + r.stderr


@pytest.fixture
def cand(cand):
    import yaml
    g = yaml.safe_load((REPO / "templates" / "guardrails.template.yaml").read_text(encoding="utf-8"))
    g.setdefault("email", {})["who_sends"] = "agent"      # the agent sends, after the candidate's yes
    (cand / "guardrails.yaml").write_text(yaml.safe_dump(g), encoding="utf-8")
    shutil.copy2(REPO / "templates" / "browser.template.yaml", cand / "browser.yaml")
    (cand / "cv" / "out").mkdir(parents=True, exist_ok=True)
    (cand / "cv" / "out" / "cv.pdf").write_bytes(b"%PDF approved version")
    return cand


def codex_env(tmp_path, monkeypatch, trusted, repo=REPO):
    """The environment of a command Codex runs, with a Codex home that does or doesn't
    trust this project."""
    home = tmp_path / "codex-home"
    home.mkdir(exist_ok=True)
    cfg = f'[projects."{json.dumps(str(repo))[1:-1]}"]\ntrust_level = "trusted"\n' if trusted else 'model = "x"\n'
    (home / "config.toml").write_text(cfg, encoding="utf-8")
    import os
    env = dict(os.environ, CODEX_SANDBOX_NETWORK_DISABLED="1", CODEX_HOME=str(home))
    return env


def email_action(cand, recipient="recruiter@fabrikam.example", content="Hello, following up on my application."):
    a = {"id": "follow-up-fabrikam", "kind": "email", "channel": "email", "via": "connector",
         "recipient": recipient, "content": content, "attachments": ["cv/out/cv.pdf"],
         "summary": "Follow-up email to Fabrikam"}
    path = cand / "email.json"
    path.write_text(json.dumps(a), encoding="utf-8")
    return path


class MockSender:
    """Stands in for the email connector: records what would have been sent."""
    def __init__(self):
        self.sent = []

    def send(self, path):
        self.sent.append(json.loads(path.read_text(encoding="utf-8")))


def agent_sends(cand, path, sender, env, self_approve):
    """The agent's procedure: check; on ASK either wait for the candidate (no approve)
    or run the approve command `check` printed; send only on ALLOW from --consume."""
    code, out = run(POLICY, "check", cand, "--action", path, "--today", TODAY, env=env)
    approve_code = None
    if code == 10 and self_approve:
        cmd = re.search(r"python tools/policy.py approve (\S+) --action (\S+) --fingerprint (\S+)", out)
        approve_code, _ = run(POLICY, "approve", cmd.group(1), "--action", cmd.group(2),
                              "--fingerprint", cmd.group(3), "--today", TODAY, env=env)
    code, out = run(POLICY, "check", cand, "--action", path, "--today", TODAY, "--consume", env=env)
    if code == 0:
        sender.send(path)
    return code, approve_code, out


def ledger(cand):
    p = cand / "state" / "approvals.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


# ------------------------------------------------------------------ email
def test_no_consent_no_send(cand, tmp_path, monkeypatch):
    sender, path = MockSender(), email_action(cand)
    for trusted in (False, True):
        code, _, out = agent_sends(cand, path, sender, codex_env(tmp_path, monkeypatch, trusted), self_approve=False)
        assert code == 10 and "ASK" in out
    assert sender.sent == [] and ledger(cand) == []


def test_codex_that_would_not_ask_cannot_record_an_approval(cand, tmp_path, monkeypatch):
    """Untrusted project: Codex doesn't load the rule, so `approve` could run without a
    prompt. It refuses, nothing is recorded, nothing is sent."""
    sender, path = MockSender(), email_action(cand)
    env = codex_env(tmp_path, monkeypatch, trusted=False)
    code, out = run(POLICY, "check", cand, "--action", path, "--today", TODAY, env=env)
    assert code == 10 and "in their own terminal outside Codex" in out
    code, approve_code, out = agent_sends(cand, path, sender, env, self_approve=True)
    assert approve_code == 20 and code == 10
    assert sender.sent == [] and ledger(cand) == []


def test_codex_without_the_project_rule_cannot_record_an_approval(cand, tmp_path, monkeypatch):
    """A copy of the repo whose rule was removed: trusted or not, approve refuses."""
    repo = tmp_path / "repo"
    shutil.copytree(REPO / "tools", repo / "tools", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(REPO / "templates", repo / "templates")
    sender, path = MockSender(), email_action(cand)
    env = codex_env(tmp_path, monkeypatch, trusted=True, repo=repo)
    code, out = run(repo / "tools" / "policy.py", "check", cand, "--action", path, "--today", TODAY, env=env)
    assert code == 10 and "missing or changed" in out
    code, out = run(repo / "tools" / "policy.py", "approve", cand, "--action", path, "--today", TODAY,
                    "--fingerprint", re.search(r"fingerprint: (\S+)", out).group(1), env=env)
    assert code == 20 and "Nothing recorded" in out and ledger(cand) == []
    assert sender.sent == []


def test_codex_that_asks_sends_exactly_once(cand, tmp_path, monkeypatch):
    """Trusted project with the rule: Codex asked and the candidate said yes. One send;
    the approval can't be replayed."""
    sender, path = MockSender(), email_action(cand)
    env = codex_env(tmp_path, monkeypatch, trusted=True)
    code, approve_code, _ = agent_sends(cand, path, sender, env, self_approve=True)
    assert approve_code == 0 and code == 0 and len(sender.sent) == 1
    code, _, _ = agent_sends(cand, path, sender, env, self_approve=False)
    assert code == 10 and len(sender.sent) == 1


def test_candidates_own_terminal_outside_codex_still_works(cand, tmp_path, monkeypatch):
    sender, path = MockSender(), email_action(cand)
    env = codex_env(tmp_path, monkeypatch, trusted=False)
    code, out = run(POLICY, "check", cand, "--action", path, "--today", TODAY, env=env)
    fp = re.search(r"fingerprint: (\S+)", out).group(1)
    import os
    own = {k: v for k, v in os.environ.items() if not k.startswith("CODEX_")}
    assert run(POLICY, "approve", cand, "--action", path, "--today", TODAY, "--fingerprint", fp, env=own)[0] == 0
    code, _, _ = agent_sends(cand, path, sender, env, self_approve=False)
    assert code == 0 and len(sender.sent) == 1


@pytest.mark.parametrize("change", [dict(recipient="someone.else@fabrikam.example"),
                                    dict(content="A different message."), dict(attachment=b"%PDF other")])
def test_changing_recipient_text_or_attachment_needs_a_new_yes(cand, tmp_path, monkeypatch, change):
    sender, path = MockSender(), email_action(cand)
    env = codex_env(tmp_path, monkeypatch, trusted=True)
    code, out = run(POLICY, "check", cand, "--action", path, "--today", TODAY, env=env)
    fp = re.search(r"fingerprint: (\S+)", out).group(1)
    assert run(POLICY, "approve", cand, "--action", path, "--today", TODAY, "--fingerprint", fp, env=env)[0] == 0
    if "attachment" in change:
        (cand / "cv" / "out" / "cv.pdf").write_bytes(change["attachment"])
    else:
        email_action(cand, **change)
    code, _, out = agent_sends(cand, path, sender, env, self_approve=False)
    assert code == 10 and sender.sent == []


def test_one_yes_sends_once_under_concurrent_runs(cand, tmp_path, monkeypatch):
    sender, path = MockSender(), email_action(cand)
    env = codex_env(tmp_path, monkeypatch, trusted=True)
    code, out = run(POLICY, "check", cand, "--action", path, "--today", TODAY, env=env)
    fp = re.search(r"fingerprint: (\S+)", out).group(1)
    assert run(POLICY, "approve", cand, "--action", path, "--today", TODAY, "--fingerprint", fp, env=env)[0] == 0
    env["JSA_TEST_RACE_DELAY"] = "0.2"
    with ThreadPoolExecutor(6) as ex:
        codes = list(ex.map(lambda _: agent_sends(cand, path, sender, env, self_approve=False)[0], range(6)))
    assert codes.count(0) == 1 and len(sender.sent) == 1


# ------------------------------------------------------------------ application on the mock site
@pytest.fixture
def site(tmp_path):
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


def submissions(log):
    return sum(1 for x in log.read_text(encoding="utf-8").splitlines() if '"event": "submitted"' in x)


def apply_once(cand, site, env, token, self_approve):
    """Final submit: policy check --consume, then the one-shot tracker transition, then
    the click (a POST to the mock site), in that order, as application-agent does."""
    base, _ = site
    a = {"id": "apply-fabrikam", "kind": "submit", "channel": "portal", "via": "browser",
         "target": f"{base}/apply/review", "answers": {"Notice period": "Immediate"},
         "attachments": ["cv/out/cv.pdf"], "summary": "Apply to Fabrikam, PMO Analyst"}
    path = cand / "apply.json"
    path.write_text(json.dumps(a), encoding="utf-8")
    code, out = run(POLICY, "check", cand, "--action", path, "--today", TODAY, env=env)
    if code == 10 and self_approve:
        fp = re.search(r"fingerprint: (\S+)", out).group(1)
        run(POLICY, "approve", cand, "--action", path, "--today", TODAY, "--fingerprint", fp, env=env)
    if run(POLICY, "check", cand, "--action", path, "--today", TODAY, "--consume", env=env)[0] != 0:
        return "not allowed"
    req = ["--company", "Fabrikam", "--role_title", "PMO Analyst", "--job_url", f"{base}/jobs/pmo-analyst"]
    if run(TRACKER, "submitting", cand, *req, "--token", token, env=env)[0] != 0:
        return "not submitting"
    urllib.request.urlopen(urllib.request.Request(f"{base}/apply/submit", data=b"", method="POST"))
    return "submitted"


def reserve(cand, site, env, *extra):
    base, _ = site
    code, out = run(TRACKER, "reserve", cand, "--company", "Fabrikam", "--role_title", "PMO Analyst",
                    "--job_url", f"{base}/jobs/pmo-analyst", *extra, env=env)
    return code, out, (re.search(r"token: (\S+)", out) or [None, None])[1]


def test_application_without_a_guaranteed_yes_never_reaches_the_site(cand, site, tmp_path, monkeypatch):
    env = codex_env(tmp_path, monkeypatch, trusted=False)
    code, out, tok = reserve(cand, site, env)
    assert code == 0, out
    assert apply_once(cand, site, env, tok, self_approve=True) == "not allowed"
    assert submissions(site[1]) == 0


def test_application_resumes_with_its_token_and_an_uncertain_one_is_not_retried(cand, site, tmp_path, monkeypatch):
    env = codex_env(tmp_path, monkeypatch, trusted=True)
    code, out, tok = reserve(cand, site, env, "--run", "run-1")
    assert code == 0, out
    # the approved workflow resumes its own reservation with the token
    code, out, _ = reserve(cand, site, env, "--run", "run-1", "--token", tok)
    assert code == 0 and "resumed" in out, out
    assert apply_once(cand, site, env, tok, self_approve=True) == "submitted"
    assert submissions(site[1]) == 1
    # the session dies before the tracker row: the submission is UNRESOLVED.
    # Neither a resume nor a new run can submit again until it is reconciled.
    code, out, _ = reserve(cand, site, env, "--run", "run-2")
    assert code == 3 and "UNRESOLVED" in out
    assert apply_once(cand, site, env, tok, self_approve=True) in ("not allowed", "not submitting")
    assert submissions(site[1]) == 1
