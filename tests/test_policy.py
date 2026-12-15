"""policy.py: one guardrail check at the action boundary (issue #5)."""
import json
import os
import shutil

import pytest
import yaml

from conftest import FIT_CV, REPO, clear_application, run_tool

TODAY = "2026-12-14"


@pytest.fixture
def pol(cand, fitted_cv):
    shutil.copy2(REPO / "templates" / "guardrails.template.yaml", cand / "guardrails.yaml")
    shutil.copy2(REPO / "templates" / "browser.template.yaml", cand / "browser.yaml")
    (cand / "cv" / "out").mkdir(parents=True, exist_ok=True)
    (cand / "cv" / "out" / "cv.pdf").write_bytes(b"%PDF approved version")
    (cand / "cv" / "out" / "letter.pdf").write_bytes(b"%PDF cover letter")
    APP.clear()
    APP.update(clear_application(cand, fitted_cv))    # a current FITS check for this requisition
    return cand


def guard(cand, **changes):
    p = cand / "guardrails.yaml"
    g = yaml.safe_load(p.read_text(encoding="utf-8"))
    for k, v in changes.items():
        if isinstance(v, dict):
            g.setdefault(k, {}).update(v)
        else:
            g[k] = v
    p.write_text(yaml.safe_dump(g), encoding="utf-8")


def action(cand, name="a", **fields):
    a = {"id": name, "summary": name} | fields
    path = cand / f"{name}.json"
    path.write_text(json.dumps(a), encoding="utf-8")
    return path


def check(cand, path, *extra):
    return run_tool("tools/policy.py", "check", cand, "--action", path, "--today", TODAY, *extra)


def fp_of(cand, path):
    code, out = run_tool("tools/policy.py", "show", cand, "--action", path)
    assert code == 0, out
    return json.loads(out)["short_fingerprint"]


def approve(cand, path):
    code, out = run_tool("tools/policy.py", "approve", cand, "--action", path, "--today", TODAY,
                         "--fingerprint", fp_of(cand, path))
    assert code == 0, out


APP = {}     # the fit-cleared application block, filled by the pol fixture
APPLY = dict(kind="upload", channel="portal", target="https://careers.fabrikam.example/job/1",
             answers={"Notice": "Immediate"}, attachments=[FIT_CV, "cv/out/letter.pdf"], application=APP)


# ---------------------------------------------------------------- strict mode
def test_strict_mode_asks_before_logged_in_search_and_inbox(pol):
    guard(pol, mode="approve_every_action")
    code, out = check(pol, action(pol, "s", kind="search", channel="linkedin", logged_in=True,
                                  target="linkedin.com/jobs/search?q=pmo"))
    assert code == 10 and "approve_every_action" in out
    code, out = check(pol, action(pol, "i", kind="inbox_read", channel="email", via="connector"))
    assert code == 10
    # a public web search is not a logged-in action
    code, out = check(pol, action(pol, "w", kind="search", channel="web", target="bing.com?q=pmo"))
    assert code == 0, out


def test_strict_mode_asks_before_an_upload_or_field_write(pol):
    guard(pol, mode="approve_every_action", approvals={"submit": False})
    code, out = check(pol, action(pol, "u", **APPLY))
    assert code == 10, out
    code, out = check(pol, action(pol, "f", **(APPLY | {"kind": "field_write"})))
    assert code == 10, out


def test_phase_mode_reads_freely(pol):
    code, out = check(pol, action(pol, "i", kind="inbox_read", channel="email"))
    assert code == 0, out


def test_missing_guardrails_means_strict(pol):
    (pol / "guardrails.yaml").unlink()
    code, out = check(pol, action(pol, "s", kind="search", logged_in=True))
    assert code == 10, out


# ---------------------------------------------------------------- both gates
def test_email_follow_up_honours_both_gates(pol):
    guard(pol, approvals={"follow_up": False, "email_send": True}, email={"who_sends": "agent"})
    fu = action(pol, "fu", kind="follow_up", channel="email", recipient="hr@fabrikam.example",
                content="Hello again")
    code, out = check(pol, fu)
    assert code == 10 and "approvals.email_send" in out and "follow_up" not in out.split("needs approval")[1].split("\n")[0]
    guard(pol, approvals={"follow_up": True, "email_send": False})
    code, out = check(pol, fu)
    assert code == 10 and "approvals.follow_up" in out
    guard(pol, approvals={"follow_up": False, "email_send": False})
    code, out = check(pol, fu)
    assert code == 0, out


def test_linkedin_follow_up_uses_message_gate(pol):
    guard(pol, approvals={"follow_up": False, "outreach_message": True})
    code, out = check(pol, action(pol, "fu", kind="follow_up", channel="linkedin", recipient="x", content="hi"))
    assert code == 10 and "outreach_message" in out


def test_unlisted_phase_defaults_to_ask(pol):
    g = yaml.safe_load((pol / "guardrails.yaml").read_text(encoding="utf-8"))
    del g["approvals"]["profile_edit"]
    (pol / "guardrails.yaml").write_text(yaml.safe_dump(g), encoding="utf-8")
    code, out = check(pol, action(pol, "p", kind="profile_edit", target="linkedin.com/in/me"))
    assert code == 10 and "defaults to ask" in out


# ---------------------------------------------------------------- zero writes
WRITES = [
    dict(kind="submit", channel="portal", target="https://x.example/apply", attachments=[FIT_CV], application=APP),
    dict(kind="upload", channel="portal", target="https://x.example/apply", attachments=[FIT_CV], application=APP),
    dict(kind="connect", channel="linkedin", recipient="someone"),
    dict(kind="message", channel="linkedin", recipient="someone", content="hi"),
]


@pytest.mark.parametrize("w", WRITES)
def test_dry_run_manual_and_pause_block_every_write(pol, w):
    guard(pol, mode="autopilot", approvals={k: False for k in
                                            ("submit", "outreach_connect", "outreach_message")})
    a = action(pol, "w", **w)
    assert check(pol, a)[0] == 0                       # allowed normally...
    code, out = check(pol, a, "--dry-run")
    assert code == 20 and "dry-run" in out             # ...never in a dry run
    guard(pol, pauses=[{"from": "2026-12-10", "to": "2026-12-20", "reason": "holiday"}])
    code, out = check(pol, a)
    assert code == 20 and "pause" in out
    guard(pol, pauses=[])
    b = yaml.safe_load((pol / "browser.yaml").read_text(encoding="utf-8"))
    b["engine"] = "manual"
    (pol / "browser.yaml").write_text(yaml.safe_dump(b), encoding="utf-8")
    code, out = check(pol, a)
    assert code == 20 and "manual" in out


def test_halt_blocks_writes_for_the_day(pol):
    guard(pol, approvals={"outreach_connect": False})
    a = action(pol, "c", kind="connect", channel="linkedin", recipient="x")
    assert check(pol, a)[0] == 0
    run_tool("tools/policy.py", "halt", pol, "--reason", "LinkedIn warning", "--today", TODAY)
    code, out = check(pol, a)
    assert code == 20 and "LinkedIn warning" in out


def test_candidate_sends_email_blocks_agent_email_even_when_approved(pol):
    guard(pol, approvals={"email_send": False})          # who_sends stays 'candidate'
    a = action(pol, "e", kind="email", channel="email", recipient="hr@x.example", content="Hi")
    approve(pol, a)
    code, out = check(pol, a)
    assert code == 20 and "candidate sends" in out


# ---------------------------------------------------------------- binding
def test_approval_is_bound_to_recipient_and_attachment(pol):
    guard(pol, email={"who_sends": "agent"})
    msg = dict(kind="email", channel="email", recipient="hr@fabrikam.example", content="Dear HR")
    a = action(pol, "e", **msg)
    assert check(pol, a)[0] == 10
    approve(pol, a)
    assert check(pol, a)[0] == 0
    # a different recipient invalidates it
    code, out = check(pol, action(pol, "e", **(msg | {"recipient": "boss@fabrikam.example"})))
    assert code == 10 and "CHANGED" in out and "recipient" in out

    up = action(pol, "u", **APPLY)
    approve(pol, up)
    assert check(pol, up)[0] == 0
    (pol / "cv" / "out" / "letter.pdf").write_bytes(b"%PDF a different file")   # same name, new bytes
    code, out = check(pol, up)
    assert code == 10 and "attachments" in out


def test_approval_is_single_use_with_consume_and_expires(pol):
    a = action(pol, "s", **(APPLY | {"kind": "submit"}))
    approve(pol, a)
    assert check(pol, a, "--consume")[0] == 0
    code, out = check(pol, a)
    assert code == 10 and "already used" in out
    approve(pol, a)
    code, out = run_tool("tools/policy.py", "check", pol, "--action", a, "--today", "2026-12-15")
    assert code == 10 and "don't carry over" in out


def test_missing_attachment_blocks(pol):
    code, out = check(pol, action(pol, "u", **(APPLY | {"attachments": ["cv/out/nope.pdf"]})))
    assert code == 20 and "not found" in out


# --------------------------------------------------------------- review: bind consent to the exact action
def test_approval_does_not_cover_a_different_action_at_the_same_url(pol):
    guard(pol, mode="approve_every_action")
    url = "https://linkedin.com/jobs/search"
    read = action(pol, "read-1", kind="read", channel="linkedin", logged_in=True, target=url)
    approve(pol, read)
    assert check(pol, read)[0] == 0
    code, out = check(pol, action(pol, "search-2", kind="search", channel="linkedin", logged_in=True, target=url))
    assert code == 10, out


@pytest.mark.parametrize("field,old,new", [
    ("query", "pmo analyst dubai", "pmo analyst riyadh"),
    ("account", "candidate@gmail.example", "other@gmail.example"),
    ("via", "connector", "browser"),
    ("channel", "linkedin", "board"),
])
def test_approval_bound_to_query_account_and_provider(pol, field, old, new):
    guard(pol, mode="approve_every_action")
    base = dict(kind="search", channel="linkedin", via="browser", logged_in=True,
                target="https://linkedin.com/jobs/search", account="candidate@gmail.example",
                query="pmo analyst dubai")
    a = action(pol, "s", **(base | {field: old}))
    approve(pol, a)
    assert check(pol, a)[0] == 0
    code, out = check(pol, action(pol, "s", **(base | {field: new})))
    assert code == 10 and field in out, out


# --------------------------------------------------------------- review 2: consume atomically
def test_concurrent_consume_allows_exactly_one_send(pol):
    import subprocess
    import sys
    guard(pol, approvals={"outreach_message": True})
    a = action(pol, "m", kind="message", channel="linkedin", recipient="someone", content="Hello")
    approve(pol, a)
    procs = [subprocess.Popen([sys.executable, "tools/policy.py", "check", str(pol), "--action", str(a),
                               "--today", TODAY, "--consume"], cwd=REPO,
                              env=dict(os.environ, JSA_TEST_RACE_DELAY="0.3"),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for _ in range(12)]
    codes = [p.wait() for p in procs]
    assert codes.count(0) == 1 and codes.count(10) == 11, codes
    code, out = check(pol, a)
    assert code == 10 and "already used" in out


# ------------------------------------------ approvals need the shown fingerprint (#10)
def test_ask_prints_a_short_fingerprint_and_the_approve_command(pol):
    a = action(pol, "fp", **APPLY)
    code, out = check(pol, a)
    assert code == 10, out
    fp = fp_of(pol, a)
    assert len(fp) == 12
    assert f"fingerprint: {fp}" in out
    assert f"--fingerprint {fp}" in out


def test_approve_without_fingerprint_is_refused(pol):
    a = action(pol, "nofp", **APPLY)
    code, out = run_tool("tools/policy.py", "approve", pol, "--action", a, "--today", TODAY)
    assert code == 20 and "--fingerprint" in out, out
    assert check(pol, a)[0] == 10        # nothing was recorded


def test_approve_with_a_wrong_fingerprint_is_refused(pol):
    a = action(pol, "badfp", **APPLY)
    code, out = run_tool("tools/policy.py", "approve", pol, "--action", a, "--today", TODAY,
                         "--fingerprint", "0" * 12)
    assert code == 20 and "mismatch" in out, out
    assert check(pol, a)[0] == 10


def test_approve_refuses_an_action_changed_after_the_candidate_saw_it(pol):
    a = action(pol, "edit", **APPLY)
    shown = fp_of(pol, a)                  # what the candidate was shown with ASK
    action(pol, "edit", **(APPLY | {"answers": {"Notice": "Three months"}}))
    code, out = run_tool("tools/policy.py", "approve", pol, "--action", a, "--today", TODAY,
                         "--fingerprint", shown)
    assert code == 20 and "mismatch" in out, out
    assert check(pol, a)[0] == 10


def test_approve_with_the_shown_fingerprint_allows_the_action(pol):
    a = action(pol, "ok", **APPLY)
    code, out = check(pol, a)
    fp = out.split("fingerprint: ", 1)[1].split()[0]
    code, out = run_tool("tools/policy.py", "approve", pol, "--action", a, "--today", TODAY,
                         "--fingerprint", fp)
    assert code == 0 and fp in out, out
    assert check(pol, a)[0] == 0


# ---------------------------------------------------------------- issue #19: fit clearance
def test_a_fit_report_outside_the_fit_folder_is_not_clearance(pol):
    shutil.copy2(pol / "cv" / "fit" / "example_fit.yaml", pol / "elsewhere.yaml")
    guard(pol, mode="autopilot", approvals={"submit": False})
    code, out = check(pol, action(pol, "u", **(APPLY | {"application": APP | {"fit_report": "elsewhere.yaml"}})))
    assert code == 20 and "no fit clearance" in out, out
    assert check(pol, action(pol, "u", **APPLY))[0] == 0


def test_an_emailed_application_needs_clearance_too(pol):
    guard(pol, mode="autopilot", email={"who_sends": "agent"},
          approvals={"submit": False, "email_send": False})
    mail = dict(kind="email", channel="email", recipient="careers@fabrikam.example", content="Please find my CV.",
                attachments=[FIT_CV], phases=["submit"])
    code, out = check(pol, action(pol, "m", **mail))
    assert code == 20 and "no fit clearance" in out, out
    assert check(pol, action(pol, "m", **(mail | {"application": APP})))[0] == 0
    (pol / "cv" / "fit" / "example_fit.status.json").unlink()
    code, out = check(pol, action(pol, "m", **(mail | {"application": APP})))
    assert code == 20 and "NO REPORT CHECK" in out, out


def test_messages_without_an_application_are_unchanged(pol):
    guard(pol, approvals={"outreach_connect": False})
    assert check(pol, action(pol, "c", kind="connect", channel="linkedin", recipient="x"))[0] == 0
