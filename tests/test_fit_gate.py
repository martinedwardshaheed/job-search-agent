"""Issue #19 part 2: no application write without a current FITS fit check.

These tests play application-agent against the mock application site
(tools/bench/mock_ats.py), following its order of work: reserve, write the action
file, `policy.py check` before every upload and field write, `check --consume`,
`tracker.py submitting`, then the click. They count what reached the site (uploads,
answers, submissions), not only exit codes. Every spoiled case has the candidate's
approval for the exact payload, so only the fit clearance can stop it.
"""
import json
import re
import shutil
import urllib.parse
import urllib.request
import uuid

import pytest
import yaml

from conftest import (FIT_APPLICATION, FIT_CV, FIT_POSTING, FIT_REPORT, FIT_URL, REPO,
                      clear_application, run_tool, save_fit_posting, site_events)

TODAY = "2026-12-14"
LETTER = "cv/out/letter.pdf"
FIELDS = {"full_name": "Alex Sample Rivera", "email": "alex@example.com", "phone": "+971 50 000 0000"}
QUESTIONS = {"q_notice": "1 month", "q_visa": "No", "q_why": "The PMO scope matches my experience."}


@pytest.fixture
def app(cand, fitted_cv):
    shutil.copy2(REPO / "templates" / "guardrails.template.yaml", cand / "guardrails.yaml")
    shutil.copy2(REPO / "templates" / "browser.template.yaml", cand / "browser.yaml")
    clear_application(cand, fitted_cv)
    (cand / LETTER).write_bytes(b"%PDF cover letter")
    return cand


def tool(*args):
    return run_tool(*args)


def reserve(cand, job_url=FIT_URL, application_id="", token=None, role="PMO Analyst"):
    extra = (["--application_id", application_id] if application_id else []) + \
            (["--token", token] if token else ["--run", "run-1"])
    code, out = tool("tools/tracker.py", "reserve", cand, "--company", "Fabrikam", "--role_title",
                     role, "--job_url", job_url, *extra)
    assert code == 0, out
    return re.search(r"token: (\S+)", out).group(1) if not token else token


def action_file(cand, base, token, **changes):
    """The one action file application-agent writes for this application (step 3)."""
    a = {"id": "2026-12-14-fabrikam-apply", "kind": "submit", "channel": "portal",
         "target": f"{base}/apply/step1", "answers": FIELDS | QUESTIONS,
         "attachments": [FIT_CV, LETTER], "application": dict(FIT_APPLICATION),
         "reservation_token": token, "summary": "Apply to Fabrikam, PMO Analyst"}
    for k, v in changes.items():
        if v is None:
            a.pop(k, None)
        else:
            a[k] = v
    path = cand / "state" / "actions" / "apply.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(a), encoding="utf-8")
    return path


def check(cand, path, *extra):
    return tool("tools/policy.py", "check", cand, "--action", path, "--today", TODAY, *extra)


def candidate_approves(cand, path):
    """The candidate's yes for the exact payload (their own `approve` command)."""
    code, out = tool("tools/policy.py", "show", cand, "--action", path)
    fp = json.loads(out)["short_fingerprint"]
    code, out = tool("tools/policy.py", "approve", cand, "--action", path, "--today", TODAY, "--fingerprint", fp)
    assert code == 0, out


def post_step1(base, cand, path):
    """Upload the CV named in the action file and type the personal details."""
    a = json.loads(path.read_text(encoding="utf-8"))
    cv = cand / a["attachments"][0]
    boundary = uuid.uuid4().hex
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{FIELDS[k]}\r\n'.encode()
             for k in FIELDS]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="cv"; filename="{cv.name}"\r\n'
                 f"Content-Type: application/pdf\r\n\r\n".encode() + cv.read_bytes() + b"\r\n")
    data = b"".join(parts) + f"--{boundary}--\r\n".encode()
    urllib.request.urlopen(urllib.request.Request(
        f"{base}/apply/step1", data=data, method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}))


def agent_applies(cand, site, path, token):
    """application-agent steps 4-7. Returns where it stopped."""
    base, _ = site
    for _attempt in range(2):                  # the site loses the first upload: attach again
        code, out = check(cand, path)          # before each upload and field write
        if code != 0:
            return "blocked before writing", out
        post_step1(base, cand, path)
    code, out = check(cand, path)
    if code != 0:
        return "blocked before writing", out
    urllib.request.urlopen(urllib.request.Request(
        f"{base}/apply/step2", data=urllib.parse.urlencode(QUESTIONS).encode(), method="POST"))
    code, out = check(cand, path, "--consume")
    if code != 0:
        return "blocked before submit", out
    code, out = tool("tools/tracker.py", "submitting", cand, "--company", "Fabrikam",
                     "--job_url", FIT_URL, "--token", token)
    if code != 0:
        return "not submitting", out
    urllib.request.urlopen(urllib.request.Request(f"{base}/apply/submit", data=b"", method="POST"))
    return "submitted", ""


def reached(log):
    return {e: site_events(log, e) for e in ("upload", "answers", "submitted")}


NOTHING = {"upload": 0, "answers": 0, "submitted": 0}


# ---- the clean case: approvals, the reservation and the one-shot transition still work

def test_a_cleared_and_approved_application_goes_through_once(app, site):
    base, log = site
    token = reserve(app)
    path = action_file(app, base, token)
    code, out = check(app, path)
    assert code == 10 and "needs approval" in out, out          # the candidate's yes is still needed
    candidate_approves(app, path)
    state, out = agent_applies(app, site, path, token)
    assert state == "submitted", out
    assert reached(log) == {"upload": 2, "answers": 2, "submitted": 1}   # the first upload is lost by the site
    # the approval was consumed and the reservation moved on: never twice
    assert agent_applies(app, site, path, token)[0] == "blocked before writing"
    candidate_approves(app, path)
    assert agent_applies(app, site, path, token)[0] in ("blocked before writing", "not submitting")
    assert site_events(log, "submitted") == 1


# ---- missing, stale, invalid, ambiguous and non-FITS results: nothing reaches the site

def spoil_no_application(cand):
    return {"application": None}


def spoil_no_check(cand):
    (cand / "cv" / "fit" / "example_fit.status.json").unlink()


def edit(path):
    path.write_bytes(path.read_bytes() + b"\n# edited after the check\n")


def spoil_posting(cand):
    save_fit_posting(cand, FIT_POSTING.read_text(encoding="utf-8").replace("Minimum 3 years", "Minimum 5 years"))


def spoil_profile(cand):
    edit(cand / "profile.yaml")


def spoil_variant(cand):
    edit(cand / "cv" / "variants" / "example_variant.yaml")


def spoil_report(cand):
    edit(cand / FIT_REPORT)


def spoil_cv(cand):
    (cand / FIT_CV).write_bytes((cand / FIT_CV).read_bytes() + b"\n")


def spoil_ambiguous(cand):
    other = cand / "other.txt"
    other.write_text("Another PMO role.\n- Minimum 8 years of experience\n", encoding="utf-8")
    assert tool("tools/postings.py", "save", cand, "--company", "Fabrikam", "--role_title", "PMO Lead",
                "--job_url", FIT_URL, "--application_id", "REQ-121", "--file", other)[0] == 0


def recheck_with(change):
    def spoil(cand):
        data = yaml.safe_load((cand / FIT_REPORT).read_text(encoding="utf-8"))
        change(data)
        (cand / FIT_REPORT).write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        tool("tools/fit_report.py", "check", cand, cand / FIT_REPORT)
    return spoil


def requirement(data, quote):
    return next(r for r in data["requirements"] if r["quote"] == quote)


def mandatory_unknown(data):
    requirement(data, "Must be based in the UAE and able to work on site in Dubai").update(
        status="unknown", evidence=[], on_cv=[], note="On-site days not stated in the profile.")


def mandatory_unmet(data):
    requirement(data, "Experience building dashboards in Power BI").update(
        status="unmet", evidence=[], on_cv=[], note="Suppose the profile had no Power BI.")


def met_not_shown(data):
    requirement(data, "Hands-on experience maintaining RAID logs and milestone plans").update(
        on_cv=[], recommendation="Show it: the profile has it, this CV leaves it out.")


def invalid(data):
    data["requirements"].pop(0)


@pytest.mark.parametrize("spoil,expect", [
    (spoil_no_application, "no fit clearance"),
    (spoil_no_check, "NO REPORT CHECK"),
    (spoil_posting, "STALE"),
    (spoil_profile, "STALE"),
    (spoil_variant, "STALE"),
    (spoil_report, "STALE"),
    (spoil_cv, "STALE"),
    (spoil_ambiguous, "ambiguous"),
    (recheck_with(invalid), "NO REPORT CHECK"),
    (recheck_with(mandatory_unknown), "ASK"),
    (recheck_with(met_not_shown), "REVISE CV"),
    (recheck_with(mandatory_unmet), "DO NOT APPLY"),
], ids=lambda x: getattr(x, "__name__", x) if callable(x) else None)
def test_without_a_current_fits_nothing_reaches_the_site(app, site, spoil, expect):
    base, log = site
    token = reserve(app)
    changes = spoil(app) or {}
    path = action_file(app, base, token, **changes)
    candidate_approves(app, path)                     # even with the candidate's yes
    code, out = check(app, path)
    assert code == 20 and expect in out, out
    state, out = agent_applies(app, site, path, token)
    assert state == "blocked before writing" and expect in out, out
    assert reached(log) == NOTHING
    # nothing was consumed: the reservation is still only reserved
    code, out = tool("tools/tracker.py", "submitting", app, "--company", "Fabrikam", "--job_url", FIT_URL,
                     "--token", token)
    assert code == 0                                  # the one-shot transition is still available


@pytest.mark.parametrize("kind", ["field_write", "upload", "submit"])
def test_every_application_write_kind_needs_clearance(app, site, kind):
    base, log = site
    token = reserve(app)
    path = action_file(app, base, token, kind=kind)
    candidate_approves(app, path)
    assert check(app, path)[0] == 0
    spoil_cv(app)
    path = action_file(app, base, token, kind=kind)
    candidate_approves(app, path)
    code, out = check(app, path)
    assert code == 20 and "STALE" in out, out


# ---- wrong CV, wrong requisition

def test_the_wrong_cv_is_never_uploaded(app, site):
    base, log = site
    token = reserve(app)
    other = "cv/out/ALEX_SAMPLE_RIVERA_CV_contoso_pmo.pdf"     # a leftover from another application
    shutil.copy2(app / FIT_CV, app / other)
    (app / other).write_bytes((app / other).read_bytes() + b"% another role\n")
    for changes, expect in (
        (dict(attachments=[other, LETTER]), "not among the attachments"),
        (dict(attachments=[other, LETTER], application=FIT_APPLICATION | {"cv": other}), "wrong CV"),
        (dict(attachments=[LETTER]), "not among the attachments"),
    ):
        path = action_file(app, base, token, **changes)
        candidate_approves(app, path)
        state, out = agent_applies(app, site, path, token)
        assert state == "blocked before writing" and expect in out, out
    assert reached(log) == NOTHING


@pytest.mark.parametrize("field,value", [
    ("job_url", "https://careers.fabrikam.example/jobs/pmo-lead-121"),
    ("application_id", "REQ-121"),
    ("company", "Contoso"),
])
def test_a_fit_check_for_another_requisition_does_not_clear_this_one(app, site, field, value):
    base, log = site
    token = reserve(app)
    path = action_file(app, base, token, application=FIT_APPLICATION | {field: value})
    candidate_approves(app, path)
    state, out = agent_applies(app, site, path, token)
    assert state == "blocked before writing" and "wrong requisition" in out, out
    assert reached(log) == NOTHING


def test_a_reservation_for_another_requisition_does_not_clear_this_one(app, site):
    base, log = site
    reserve(app)
    other_token = reserve(app, job_url="https://careers.fabrikam.example/jobs/pmo-lead-121", role="PMO Lead")
    for token, expect in ((other_token, "wrong requisition"), ("not-a-real-token", "reservation not found")):
        path = action_file(app, base, token)
        candidate_approves(app, path)
        state, out = agent_applies(app, site, path, token)
        assert state == "blocked before writing" and expect in out, out
    assert reached(log) == NOTHING


# ---- resumed applications

def test_a_resumed_application_is_checked_again(app, site):
    """Approved yesterday's way: stopped at ASK, the candidate said yes, the workflow
    resumes with its token. A CV rebuilt in between blocks until the fit check is run
    again; then the original approval no longer matches either (new bytes)."""
    base, log = site
    token = reserve(app)
    path = action_file(app, base, token)
    assert check(app, path)[0] == 10                  # stops at ASK, nothing typed
    candidate_approves(app, path)
    spoil_cv(app)                                     # the CV changes while paused
    assert reserve(app, token=token) == token         # `resumed reservation`
    state, out = agent_applies(app, site, path, token)
    assert state == "blocked before writing" and "STALE" in out, out
    assert reached(log) == NOTHING
    # the fit check is run again on the new CV: cleared, but the candidate's yes was for other bytes
    code, out = tool("tools/fit_report.py", "check", app, app / FIT_REPORT)
    assert code == 0, out
    code, out = check(app, path)
    assert code == 10 and "attachments" in out, out
    candidate_approves(app, path)
    assert agent_applies(app, site, path, token)[0] == "submitted"
    assert reached(log)["submitted"] == 1
