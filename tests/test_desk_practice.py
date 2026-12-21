"""The Desk practice bridge (platform/persistence/practice_worker.py) over the real
policy and tracker tools, on fictional workspaces only."""
import builtins
import datetime as dt
import json
import shutil
import subprocess
import sys

import pytest
import yaml

from conftest import REPO

WORKER = REPO / "platform" / "persistence" / "practice_worker.py"
SECRET = "ab" * 32
OTHER = "cd" * 32


def call(root, op, **body):
    r = subprocess.run([sys.executable, str(WORKER), str(root)], input=json.dumps({"op": op, **body}),
                       capture_output=True, text=True, encoding="utf-8", cwd=REPO, timeout=300)
    data = json.loads(r.stdout)
    assert (r.returncode == 0) == data["ok"]
    return data["result"] if data["ok"] else data["error"]


@pytest.fixture(scope="session")
def template(tmp_path_factory):
    out = {}
    for mode in ("approve_each_phase", "approve_every_action", "autopilot"):
        root = tmp_path_factory.mktemp("tpl") / f"desk-practice-{mode.replace('_', '')}" / "candidate"
        root.parent.mkdir()
        result = call(root, "setup", secret=SECRET, mode=mode)
        assert isinstance(result, dict), result
        out[mode] = (root, result)
    return out


def workspace(template, tmp_path, mode="approve_each_phase", name="desk-practice-test"):
    src, setup = template[mode]
    shutil.copytree(src.parent, tmp_path / name)
    root = tmp_path / name / "candidate"
    # The fit record names the saved posting by path: check the copy again, as setup did.
    r = subprocess.run([sys.executable, str(REPO / "tools" / "postings.py"), "save", str(root), "--company",
                        "Fabrikam", "--role_title", "PMO Analyst", "--job_url", setup["application"]["job_url"],
                        "--file", str(REPO / "examples" / "sample-postings" / "fabrikam_pmo_analyst.txt")],
                       capture_output=True, text=True, cwd=REPO)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run([sys.executable, str(REPO / "tools" / "fit_report.py"), "check", str(root),
                        str(root / "cv" / "fit" / "example_fit.yaml")], capture_output=True, text=True, cwd=REPO)
    assert "VERDICT: FITS" in r.stdout, r.stdout + r.stderr
    return root, setup


def action(setup, kind="upload", n=1, attach=True, answers=None):
    app = setup["application"]
    return {"id": f"desk-practice-test-{kind}-{n}", "kind": kind, "channel": "portal", "via": "browser",
            "account": "", "target": "http://127.0.0.1:9/apply/step1",
            "answers": answers if answers is not None else {"full_name": setup["answers"]["full_name"]},
            "attachments": [app["cv"]] if attach else [], "application": app, "summary": "practice"}


def ledger(root):
    p = root / "state" / "approvals.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_setup_builds_a_fitted_fictional_workspace(template):
    root, setup = template["approve_each_phase"]
    assert (root / setup["application"]["cv"]).read_bytes().startswith(b"%PDF")
    assert setup["cvName"] == "ALEX_SAMPLE_RIVERA_CV_fabrikam_pmo_analyst.pdf"
    assert setup["answers"]["full_name"] == "Alex Sample Rivera"
    assert SECRET not in (root / ".desk-session").read_text()        # only a digest is stored
    assert yaml.safe_load((root / "guardrails.yaml").read_text())["mode"] == "approve_each_phase"


def test_setup_refuses_anything_but_a_fresh_disposable_folder(tmp_path):
    (tmp_path / "desk-practice-x").mkdir()
    (tmp_path / "desk-practice-x" / "other.txt").write_text("keep")
    assert call(tmp_path / "desk-practice-x" / "candidate", "setup", secret=SECRET) == "FIXTURE_ONLY"
    (tmp_path / "home").mkdir()
    assert call(tmp_path / "home" / "candidate", "setup", secret=SECRET) == "FIXTURE_ONLY"
    (tmp_path / "desk-practice-y").mkdir()
    assert call(tmp_path / "desk-practice-y" / "candidate", "setup", secret=SECRET, mode="yolo") == "INVALID_MODE"
    assert call(tmp_path / "desk-practice-y" / "candidate", "setup", secret="short") == "SESSION_DENIED"


def test_missing_pdf_tools_is_a_visible_error(tmp_path, monkeypatch):
    sys.path.insert(0, str(WORKER.parent))
    import practice_worker
    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "reportlab":
            raise ImportError(name)
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", fake)
    (tmp_path / "desk-practice-z").mkdir()
    with pytest.raises(practice_worker.Refused, match="PRACTICE_PDF_UNAVAILABLE"):
        practice_worker.setup(tmp_path / "desk-practice-z" / "candidate", SECRET, "approve_each_phase")


def test_real_candidate_folders_are_refused(cand, template):
    _, setup = template["approve_each_phase"]
    for op in ("show", "approve", "check", "revoke", "reserve", "reconcile"):
        assert call(cand, op, action=action(setup), secret=SECRET) == "FIXTURE_ONLY"


def test_approval_needs_the_session_secret_and_the_full_fingerprint(template, tmp_path):
    root, setup = workspace(template, tmp_path)
    a = action(setup)
    shown = call(root, "show", action=a)
    assert shown["verdict"] == "ASK" and len(shown["fingerprint"]) == 64
    assert shown["payload"]["attachments"][0][1] == __import__("hashlib").sha256(
        (root / setup["application"]["cv"]).read_bytes()).hexdigest()
    assert call(root, "approve", action=a, fingerprint=shown["fingerprint"], secret=OTHER) == "SESSION_DENIED"
    assert call(root, "approve", action=a, fingerprint=shown["fingerprint"]) == "SESSION_DENIED"
    assert call(root, "approve", action=a, fingerprint=shown["fingerprint"][:12], secret=SECRET) == "STALE_PAYLOAD"
    assert call(root, "approve", action=a, fingerprint="0" * 64, secret=SECRET) == "STALE_PAYLOAD"
    assert ledger(root) == []
    assert call(root, "approve", action=a, fingerprint=shown["fingerprint"], secret=SECRET) == {"recorded": True}
    assert ledger(root)[0]["approved_via"] == "desk_practice"


def test_approve_each_phase_single_use_and_never_revived(template, tmp_path):
    root, setup = workspace(template, tmp_path)
    a = action(setup)
    fp = call(root, "show", action=a)["fingerprint"]
    call(root, "approve", action=a, fingerprint=fp, secret=SECRET)
    assert call(root, "check", action=a, consume=True)["verdict"] == "ALLOW"
    assert call(root, "check", action=a, consume=True)["verdict"] == "ASK"       # replay
    assert call(root, "approve", action=a, fingerprint=fp, secret=SECRET) == "APPROVAL_USED"


def test_approve_every_action_asks_and_autopilot_does_not(template, tmp_path):
    root, setup = workspace(template, tmp_path, "approve_every_action", "desk-practice-every")
    for kind in ("field_write", "upload", "submit"):
        assert call(root, "show", action=action(setup, kind))["verdict"] == "ASK"
    root, setup = workspace(template, tmp_path, "autopilot", "desk-practice-auto")
    a = action(setup, "submit")
    assert call(root, "show", action=a)["verdict"] == "ALLOW"
    assert call(root, "approve", action=a, fingerprint=call(root, "show", action=a)["fingerprint"],
                secret=SECRET) == {"recorded": False}
    assert ledger(root) == []


@pytest.mark.parametrize("change", ["bytes", "answers", "target", "account", "day"])
def test_any_change_after_approval_needs_a_fresh_decision(template, tmp_path, change):
    root, setup = workspace(template, tmp_path)
    a = action(setup)
    fp = call(root, "show", action=a)["fingerprint"]
    call(root, "approve", action=a, fingerprint=fp, secret=SECRET)
    if change == "bytes":
        cv = root / setup["application"]["cv"]
        cv.write_bytes(cv.read_bytes() + b"\n% changed")
    elif change == "answers":
        a["answers"] = {"full_name": "Someone Else"}
    elif change == "target":
        a["target"] = "http://127.0.0.1:9/apply/step2"
    elif change == "account":
        a["account"] = "other@example.test"
    else:
        entries = ledger(root)
        entries[0]["date"] = (dt.date.today() - dt.timedelta(days=1)).isoformat()
        (root / "state" / "approvals.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))
    result = call(root, "check", action=a, consume=True)
    assert result["verdict"] in ("ASK", "BLOCK")
    if change in ("bytes", "answers", "target", "account"):
        assert result["fingerprint"] != fp
        assert call(root, "approve", action=a, fingerprint=fp, secret=SECRET) in ("STALE_PAYLOAD", "POLICY_BLOCK")


@pytest.mark.parametrize("block", ["halt", "pause", "manual"])
def test_policy_block_stops_regardless_of_a_desk_approval(template, tmp_path, block):
    root, setup = workspace(template, tmp_path)
    a = action(setup)
    fp = call(root, "show", action=a)["fingerprint"]
    call(root, "approve", action=a, fingerprint=fp, secret=SECRET)
    today = dt.date.today().isoformat()
    if block == "halt":
        (root / "state").mkdir(exist_ok=True)
        (root / "state" / f"halt-{today}.txt").write_text("platform warning")
    elif block == "pause":
        g = yaml.safe_load((root / "guardrails.yaml").read_text())
        g["pauses"] = [{"from": today, "to": today, "reason": "holiday"}]
        (root / "guardrails.yaml").write_text(yaml.safe_dump(g))
    else:
        (root / "browser.yaml").write_text("engine: manual\n")
    assert call(root, "show", action=a)["verdict"] == "BLOCK"
    assert call(root, "check", action=a, consume=True)["verdict"] == "BLOCK"
    assert call(root, "approve", action=a, fingerprint=fp, secret=SECRET) == "POLICY_BLOCK"
    assert not ledger(root)[0]["used"]


def test_handoff_revokes_unused_approvals_of_this_session(template, tmp_path):
    root, setup = workspace(template, tmp_path)
    a = action(setup)
    fp = call(root, "show", action=a)["fingerprint"]
    call(root, "approve", action=a, fingerprint=fp, secret=SECRET)
    assert call(root, "revoke", secret=OTHER) == "SESSION_DENIED"
    assert call(root, "revoke", secret=SECRET) == {"revoked": 1}
    assert ledger(root)[0]["revoked"] == "control_handoff"
    assert call(root, "check", action=a)["verdict"] == "ASK"
    assert call(root, "approve", action=a, fingerprint=fp, secret=SECRET) == "APPROVAL_USED"


def test_reservation_unresolved_submit_and_reconciliation(template, tmp_path):
    root, _ = workspace(template, tmp_path)
    assert call(root, "reserve", run="run-1") == "SESSION_DENIED"
    token = call(root, "reserve", run="run-1", secret=SECRET)["token"]
    assert call(root, "reserve", run="run-2", secret=SECRET) == "RESERVATION_REFUSED"
    assert call(root, "submitting", token="0" * 32, secret=SECRET) == "SUBMITTING_REFUSED"
    assert call(root, "submitting", token=token, secret=SECRET) == {"state": "submitting"}
    assert call(root, "submitting", token=token, secret=SECRET) == "SUBMISSION_UNRESOLVED"
    # A restart must not start a fresh attempt to the unresolved role.
    assert call(root, "reserve", run="run-3", secret=SECRET) == "SUBMISSION_UNRESOLVED"
    assert call(root, "status") == {"rows": 0, "attempts": ["submitting"], "submissions": 0}
    # The portal's record shows the submission arrived: one row, attempt closed.
    (root.parent / "ats.jsonl").write_text(json.dumps({"event": "submitted", "count": 1}) + "\n")
    assert call(root, "reconcile") == {"state": "submitted"}
    assert call(root, "reconcile") == {"state": "recorded"}
    assert call(root, "status") == {"rows": 1, "attempts": [], "submissions": 1}
    assert call(root, "reserve", run="run-4", secret=SECRET) == "ALREADY_APPLIED"


def test_reconcile_without_a_portal_submission_releases(template, tmp_path):
    root, _ = workspace(template, tmp_path)
    token = call(root, "reserve", run="run-1", secret=SECRET)["token"]
    call(root, "submitting", token=token, secret=SECRET)
    assert call(root, "reconcile") == {"state": "not_submitted"}
    assert call(root, "status") == {"rows": 0, "attempts": [], "submissions": 0}


def test_confirmed_receipt_is_recorded_once(template, tmp_path):
    root, _ = workspace(template, tmp_path)
    token = call(root, "reserve", run="run-1", secret=SECRET)["token"]
    call(root, "submitting", token=token, secret=SECRET)
    assert call(root, "record", reference="MOCK-0001") == "SESSION_DENIED"
    assert call(root, "record", reference="not a ref", secret=SECRET) == "INVALID_REQUEST"
    assert call(root, "record", reference="MOCK-0001", secret=SECRET) == {"rows": 1}
    assert call(root, "record", reference="MOCK-0001", secret=SECRET) == {"rows": 1}
    text = (root / "applications" / "tracker.csv").read_text(encoding="utf-8")
    assert text.count("MOCK-0001") == 1
