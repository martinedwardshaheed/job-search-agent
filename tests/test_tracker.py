"""tracker.py: rows, follow-ups and an honest reply rate."""
import csv
import re
import subprocess
import sys

import pytest

from conftest import REPO, run_tool

T = "tools/tracker.py"


def rows(cand):
    with open(cand / "applications" / "tracker.csv", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def add(cand, company, role, **fields):
    args = ["tools/tracker.py", "add", cand, "--company", company, "--role_title", role]
    for k, v in fields.items():
        args += [f"--{k}", v]
    code, out = run_tool(*args)
    assert code == 0, out


def update(cand, company, **fields):
    args = ["tools/tracker.py", "update", cand, "--match", f"company={company}"]
    for k, v in fields.items():
        args += [f"--{k}", v]
    code, out = run_tool(*args)
    assert code == 0, out


def test_add_sets_followups_and_due(cand):
    add(cand, "Fabrikam", "PMO Analyst", date_applied="2026-01-05", apply_channel="company-portal")
    code, out = run_tool("tools/tracker.py", "due", cand, "--today", "2026-01-30")
    assert code == 0 and "Fabrikam" in out
    row = next(csv.DictReader(open(cand / "applications" / "tracker.csv", encoding="utf-8")))
    assert row["followup_1_due"] == "2026-01-12"      # 5 working days, Sat/Sun weekend
    assert row["furthest_status"] == "applied"


def test_rejected_after_interview_still_counts_as_reply(cand):
    add(cand, "Fabrikam", "PMO Analyst", date_applied="2026-01-05")
    add(cand, "Contoso", "Project Analyst", date_applied="2026-01-06")
    update(cand, "Fabrikam", status="interview")
    update(cand, "Fabrikam", status="rejected", rejection_reason="went with internal hire")
    code, out = run_tool("tools/tracker.py", "stats", cand)
    assert code == 0
    assert "reply rate overall: 1/2 = 50.0%" in out


def test_weekend_follows_market(cand):
    t = cand / "targets.yaml"
    t.write_text(t.read_text(encoding="utf-8").replace("weekend: [sat, sun]", "weekend: [fri, sat]"),
                 encoding="utf-8")
    # Applied on Sunday 4 Jan (a working day in the Gulf). With a Fri/Sat weekend,
    # 5 working days = Mon 5, Tue 6, Wed 7, Thu 8, Sun 11. (Sat/Sun would give Fri 9.)
    add(cand, "Fabrikam", "PMO Analyst", date_applied="2026-01-04")
    row = next(csv.DictReader(open(cand / "applications" / "tracker.csv", encoding="utf-8")))
    assert row["followup_1_due"] == "2026-01-11"


def test_old_tracker_without_new_column_still_loads(cand):
    path = cand / "applications" / "tracker.csv"
    header = path.read_text(encoding="utf-8").strip().split(",")
    old = [h for h in header if h != "furthest_status"]
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=old)
        w.writeheader()
        w.writerow({h: "" for h in old} | {"date_applied": "2026-01-05", "company": "Old Co",
                                          "role_title": "PMO Analyst", "status": "screening"})
    code, out = run_tool("tools/tracker.py", "stats", cand)
    assert code == 0, out
    assert "reply rate overall: 1/1" in out
    update(cand, "Old Co", status="rejected")             # writing upgrades the file
    row = next(csv.DictReader(open(path, encoding="utf-8")))
    assert row["furthest_status"] == "screening"


def test_duplicate_without_requisition_id_is_refused(cand):
    add(cand, "Fabrikam", "PMO Analyst")
    code, out = run_tool("tools/tracker.py", "add", cand, "--company", "fabrikam", "--role_title", "pmo analyst")
    assert code == 2 and "duplicate" in out.lower() and "nothing was added" in out.lower()
    assert len(rows(cand)) == 1


# --------------------------------------------------------------- old rows (issue #2)
OLD_HEADER = ("date_applied,company,role_title,market,location,source_platform,apply_channel,job_url,"
              "application_id,score,cv_file,gaps_declared,hr_contact_name,hr_contact_role,contact_channel,"
              "contact_sent,followup_1_due,followup_1_sent,followup_2_due,followup_2_sent,status,status_date,"
              "rejection_reason,salary_quoted,evidence,notes").split(",")


def write_old(path, statuses):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=OLD_HEADER)
        w.writeheader()
        for company, status in statuses:
            w.writerow({h: "" for h in OLD_HEADER} | {"date_applied": "2026-01-05", "company": company,
                                                      "role_title": "PMO Analyst", "status": status})


def test_old_rows_warn_then_backfill_from_backups(cand):
    apps = cand / "applications"
    # A backup from before the rejection shows Fabrikam at interview.
    write_old(apps / "tracker.csv.bak-20260110-update", [("Fabrikam", "interview"), ("Contoso", "applied"),
                                                         ("Litware", "applied")])
    write_old(apps / "tracker.csv", [("Fabrikam", "rejected"), ("Contoso", "interview"), ("Litware", "applied")])

    code, out = run_tool("tools/tracker.py", "stats", cand)
    assert "reply rate overall: 1/3 = 33.3%" in out
    assert "WARNING: 1 row(s)" in out and "backfill" in out

    code, out = run_tool("tools/tracker.py", "backfill", cand)
    assert code == 0 and "Fabrikam | PMO Analyst: furthest_status = interview" in out
    assert list(apps.glob("tracker.csv.bak-*backfill"))          # backed up first

    code, out = run_tool("tools/tracker.py", "stats", cand)
    assert "reply rate overall: 2/3 = 66.7%" in out
    assert "WARNING" not in out


def test_backfill_with_no_backups_changes_nothing_and_says_so(cand):
    apps = cand / "applications"
    write_old(apps / "tracker.csv", [("Fabrikam", "rejected")])
    code, out = run_tool("tools/tracker.py", "backfill", cand)
    assert code == 0 and "read 0 backup(s)" in out and "still have no history" in out
    # ...and the candidate can set it by hand
    code, out = run_tool("tools/tracker.py", "update", cand, "--match", "company=Fabrikam",
                         "--furthest_status", "screening")
    assert code == 0
    code, out = run_tool("tools/tracker.py", "stats", cand)
    assert "reply rate overall: 1/1" in out and "WARNING" not in out


def test_manual_furthest_status_is_validated_and_never_lowers(cand):
    add(cand, "Fabrikam", "PMO Analyst")
    update(cand, "Fabrikam", status="interview")
    code, out = run_tool("tools/tracker.py", "update", cand, "--match", "company=Fabrikam",
                         "--furthest_status", "nonsense")
    assert code != 0
    update(cand, "Fabrikam", furthest_status="acknowledged")     # lower: ignored
    row = next(csv.DictReader(open(cand / "applications" / "tracker.csv", encoding="utf-8")))
    assert row["furthest_status"] == "interview"


# --------------------------------------------------------------- issue #3: no double submissions
URL = "https://careers.fabrikam.example/jobs/123?utm_source=linkedin"
REQ = ["--company", "Fabrikam", "--role_title", "PMO Analyst", "--job_url", URL]


def reserve_token(cand, *extra):
    code, out = run_tool(T, "reserve", cand, *REQ, *extra)
    assert code == 0, out
    return re.search(r"token: (\S+)", out).group(1)


def test_add_is_idempotent_on_requisition(cand):
    add(cand, "Fabrikam", "PMO Analyst", application_id="R-123", job_url=URL)
    # a retry after a crash, with the URL written slightly differently
    code, out = run_tool(T, "add", cand, "--company", "FABRIKAM", "--role_title", "PMO Analyst (Dubai)",
                         "--application_id", "r-123", "--job_url", "careers.fabrikam.example/jobs/123/")
    assert code == 0 and "already recorded" in out
    assert len(rows(cand)) == 1


def test_same_title_different_requisitions_are_both_tracked(cand):
    add(cand, "Fabrikam", "PMO Analyst", application_id="R-1")
    add(cand, "Fabrikam", "PMO Analyst", application_id="R-2")
    assert len(rows(cand)) == 2
    code, out = run_tool(T, "reserve", cand, "--company", "Fabrikam", "--role_title", "PMO Analyst",
                         "--application_id", "R-3")
    assert code == 0, out


def test_interrupted_submission_recovers_to_one_row(cand):
    # Run 1 reserves, starts the submit, the employer accepts it... and the session dies.
    tok = reserve_token(cand, "--run", "run-1")
    assert run_tool(T, "submitting", cand, *REQ, "--token", tok)[0] == 0
    # The resumed run (or a second run) must not be able to submit again.
    code, out = run_tool(T, "reserve", cand, *REQ, "--run", "run-2")
    assert code == 3 and "ALREADY RESERVED" in out and "UNRESOLVED" in out
    # The unresolved attempt is visible to the candidate.
    code, out = run_tool(T, "due", cand, "--today", "2026-01-10")
    assert "UNRESOLVED SUBMISSIONS: 1" in out
    code, out = run_tool(T, "attempts", cand)
    assert "UNRESOLVED" in out
    # It can't be quietly released while it may be with the employer.
    code, out = run_tool(T, "release", cand, *REQ, "--reason", "timeout")
    assert code == 3 and "REFUSED" in out
    # Recovery: the employer's applied list shows it -> record it once.
    add(cand, "Fabrikam", "PMO Analyst", job_url=URL, evidence="applied-list.png")
    add(cand, "Fabrikam", "PMO Analyst", job_url=URL)           # a second recovery attempt
    assert len(rows(cand)) == 1
    code, out = run_tool(T, "attempts", cand)
    assert "attempts not yet resolved: 0" in out
    code, out = run_tool(T, "reserve", cand, *REQ)
    assert code == 3 and "ALREADY APPLIED" in out


def test_verified_not_submitted_can_be_released_and_retried(cand):
    tok = reserve_token(cand)
    assert run_tool(T, "submitting", cand, *REQ, "--token", tok)[0] == 0
    code, out = run_tool(T, "release", cand, *REQ, "--verified-not-submitted",
                         "--reason", "not in the applied list; no confirmation email after 24h")
    assert code == 0, out
    assert run_tool(T, "reserve", cand, *REQ)[0] == 0


def test_two_simultaneous_runs_cannot_both_reserve(cand):
    procs = [subprocess.Popen([sys.executable, T, "reserve", str(cand), *REQ, "--run", f"run-{i}"],
                              cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
             for i in range(6)]
    codes = [p.wait() for p in procs]
    assert codes.count(0) == 1 and codes.count(3) == 5


def test_reserve_flags_same_title_without_ids(cand):
    add(cand, "Fabrikam", "PMO Analyst")                      # an old row with no URL or ID
    code, out = run_tool(T, "reserve", cand, *REQ)
    assert code == 3 and "POSSIBLE DUPLICATE" in out
    code, out = run_tool(T, "reserve", cand, *REQ, "--distinct-requisition")
    assert code == 0, out


# --------------------------------------------------------------- issue #6: receipts are not replies
def test_receipt_is_not_a_reply_and_keeps_follow_ups(cand):
    add(cand, "Example", "Analyst", date_applied="2026-01-05")
    code, out = run_tool(T, "update", cand, "--match", "company=Example;role_title=Analyst",
                         "--status", "acknowledged")
    assert code == 0 and "receipt" in out
    row = rows(cand)[0]
    assert row["status"] == "applied" and row["receipt_date"] and row["furthest_status"] == "applied"
    code, out = run_tool(T, "stats", cand)
    assert "reply rate overall: 0/1 = 0.0%" in out and "automated receipts: 1" in out
    code, out = run_tool(T, "due", cand, "--today", "2026-01-27")     # applied + 22 days
    assert "FOLLOW-UP 1 DUE: 1" in out and "MARK SILENT (21+ days): 1" in out


def test_recruiter_reply_counts_and_stops_cold_follow_ups(cand):
    add(cand, "Example", "Analyst", date_applied="2026-01-05")
    update(cand, "Example", receipt_date="2026-01-05")
    update(cand, "Example", status="recruiter-replied")
    code, out = run_tool(T, "stats", cand)
    assert "reply rate overall: 1/1 = 100.0%" in out
    code, out = run_tool(T, "due", cand, "--today", "2026-01-27")
    assert "FOLLOW-UP 1 DUE: 0" in out and "MARK SILENT (21+ days): 0" in out
    update(cand, "Example", status="rejected")
    code, out = run_tool(T, "stats", cand)
    assert "reply rate overall: 1/1 = 100.0%" in out              # history survives the rejection
    assert rows(cand)[0]["furthest_status"] == "recruiter-replied"


def test_legacy_acknowledged_is_unknown_until_classified(cand):
    path = cand / "applications" / "tracker.csv"
    write_old(path, [("Fabrikam", "acknowledged"), ("Contoso", "acknowledged")])
    code, out = run_tool(T, "stats", cand)
    assert "reply rate overall: 0/2" in out and "provenance is unknown" in out
    code, out = run_tool(T, "due", cand, "--today", "2026-02-10")
    assert "CLASSIFY FIRST" in out and "Fabrikam" in out
    assert run_tool(T, "classify", cand, "--match", "company=Fabrikam", "--as", "receipt")[0] == 0
    assert run_tool(T, "classify", cand, "--match", "company=Contoso", "--as", "reply")[0] == 0
    code, out = run_tool(T, "stats", cand)
    assert "reply rate overall: 1/2 = 50.0%" in out and "provenance" not in out
    by = {r["company"]: r for r in rows(cand)}
    assert by["Fabrikam"]["status"] == "applied" and by["Fabrikam"]["receipt_date"]
    assert by["Contoso"]["status"] == "recruiter-replied"


# --------------------------------------------------------------- issue #7: backfill by requisition
def write_rows(path, data):
    header = (REPO / "templates" / "tracker.template.csv").read_text(encoding="utf-8").strip().split(",")
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        for d in data:
            w.writerow({h: "" for h in header} | {"date_applied": "2026-01-05", "company": "ExampleCo",
                                                  "role_title": "PMO Analyst"} | d)


def test_same_title_requisitions_never_share_history(cand):
    apps = cand / "applications"
    write_rows(apps / "tracker.csv.bak-20260110-update", [
        {"application_id": "A-1", "status": "interview"},
        {"application_id": "B-2", "status": "applied"}])
    write_rows(apps / "tracker.csv", [
        {"application_id": "A-1", "status": "rejected"},
        {"application_id": "B-2", "status": "rejected"}])
    code, out = run_tool(T, "backfill", cand)
    assert code == 0, out
    by = {r["application_id"]: r for r in rows(cand)}
    assert by["A-1"]["furthest_status"] == "interview"
    assert by["B-2"]["furthest_status"] == "applied"


def test_renamed_role_keeps_history_by_requisition(cand):
    apps = cand / "applications"
    write_rows(apps / "tracker.csv.bak-20260110-update", [{"application_id": "A-1", "status": "screening"}])
    write_rows(apps / "tracker.csv", [{"application_id": "A-1", "role_title": "PMO Lead", "status": "rejected"}])
    run_tool(T, "backfill", cand)
    assert rows(cand)[0]["furthest_status"] == "screening"


def test_ambiguous_legacy_history_is_left_alone_and_reported(cand):
    apps = cand / "applications"
    write_rows(apps / "tracker.csv.bak-20260110-update", [{"status": "acknowledged"}])   # no id, no url
    write_rows(apps / "tracker.csv", [
        {"application_id": "A-1", "status": "rejected"},
        {"application_id": "B-2", "status": "rejected"}])
    code, out = run_tool(T, "backfill", cand)
    assert code == 0 and "RECOVERY SUMMARY: 2 row(s)" in out
    assert all(not r["furthest_status"] for r in rows(cand))


def test_update_matches_by_requisition(cand):
    add(cand, "Fabrikam", "PMO Analyst", application_id="R-1", job_url="https://x.example/j/1")
    add(cand, "Fabrikam", "PMO Analyst", application_id="R-2", job_url="https://x.example/j/2")
    code, out = run_tool(T, "update", cand, "--match", "company=Fabrikam", "--status", "interview")
    assert code != 0 and "application_id" in out
    code, out = run_tool(T, "update", cand, "--match", "job_url=x.example/j/2/?utm_medium=email",
                         "--status", "interview")
    assert code == 0, out
    assert [r["status"] for r in rows(cand)] == ["applied", "interview"]


# --------------------------------------------------------------- review: tokens, one-shot submit, locking, ID precedence


def test_approved_workflow_resumes_its_own_reservation(cand):
    tok = reserve_token(cand, "--run", "run-1")
    # a fresh agent dispatched with the approved action file resumes with the token
    code, out = run_tool(T, "reserve", cand, *REQ, "--run", "run-1", "--token", tok)
    assert code == 0 and "resumed" in out, out
    # a new run, or a wrong token, is still refused
    assert run_tool(T, "reserve", cand, *REQ, "--run", "run-1")[0] == 3
    assert run_tool(T, "reserve", cand, *REQ, "--token", "not-the-token")[0] == 3


def test_submitting_is_one_shot_and_needs_the_token(cand):
    tok = reserve_token(cand)
    code, out = run_tool(T, "submitting", cand, *REQ)
    assert code != 0 and "token" in out
    assert run_tool(T, "submitting", cand, *REQ, "--token", "wrong")[0] == 3
    assert run_tool(T, "submitting", cand, *REQ, "--token", tok)[0] == 0
    code, out = run_tool(T, "submitting", cand, *REQ, "--token", tok)
    assert code == 3 and "UNRESOLVED" in out
    # nor can it be resumed into another click
    code, out = run_tool(T, "reserve", cand, *REQ, "--token", tok)
    assert code == 3 and "UNRESOLVED" in out


def test_concurrent_submitting_only_one_wins(cand):
    tok = reserve_token(cand)
    procs = [subprocess.Popen([sys.executable, T, "submitting", str(cand), *REQ, "--token", tok],
                              cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for _ in range(6)]
    codes = [p.wait() for p in procs]
    assert codes.count(0) == 1 and codes.count(3) == 5


def test_concurrent_adds_of_distinct_requisitions_all_land(cand):
    n = 30
    procs = [subprocess.Popen([sys.executable, T, "add", str(cand), "--company", "Fabrikam",
                               "--role_title", "PMO Analyst", "--application_id", f"R-{i}"],
                              cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for i in range(n)]
    outs = [(p.wait(), p.stdout.read().decode()) for p in procs]
    assert all(code == 0 for code, _ in outs), [o for c, o in outs if c]
    assert sorted(r["application_id"] for r in rows(cand)) == sorted(f"R-{i}" for i in range(n))
    assert not list((cand / "applications").glob("*.tmp"))


def test_conflicting_requisition_ids_beat_a_shared_apply_url(cand):
    generic = "https://careers.fabrikam.example/apply"
    add(cand, "Fabrikam", "PMO Analyst", application_id="ATS-1", job_url=generic)
    code, out = run_tool(T, "add", cand, "--company", "Fabrikam", "--role_title", "PMO Analyst",
                         "--application_id", "ATS-2", "--job_url", generic)
    assert code == 0 and "already recorded" not in out, out
    assert len(rows(cand)) == 2
    # reservations follow the same rule
    code, out = run_tool(T, "reserve", cand, "--company", "Fabrikam", "--role_title", "PMO Analyst",
                         "--application_id", "ATS-3", "--job_url", generic)
    assert code == 0, out
    code, out = run_tool(T, "reserve", cand, "--company", "Fabrikam", "--role_title", "PMO Analyst",
                         "--application_id", "ATS-4", "--job_url", generic)
    assert code == 0, out


def test_backfill_shared_url_does_not_merge_distinct_ids(cand):
    apps = cand / "applications"
    url = "https://careers.example/apply"
    write_rows(apps / "tracker.csv.bak-20260110-update", [{"application_id": "A-1", "job_url": url,
                                                           "status": "interview"}])
    write_rows(apps / "tracker.csv", [{"application_id": "A-1", "job_url": url, "status": "rejected"},
                                      {"application_id": "B-2", "job_url": url, "status": "rejected"}])
    run_tool(T, "backfill", cand)
    by = {r["application_id"]: r["furthest_status"] for r in rows(cand)}
    assert by == {"A-1": "interview", "B-2": ""}


# --------------------------------------------------------------- review 2: ambiguous URL-only evidence
GENERIC = "https://careers.fabrikam.example/apply"


def test_url_only_receipt_never_clears_ambiguous_attempts(cand):
    add(cand, "Fabrikam", "PMO Analyst", application_id="ATS-1", job_url=GENERIC)
    for rid in ("ATS-2", "ATS-3"):
        ident = ["--company", "Fabrikam", "--role_title", "PMO Analyst", "--application_id", rid,
                 "--job_url", GENERIC]
        code, out = run_tool(T, "reserve", cand, *ident)
        assert code == 0, out
        tok = re.search(r"token: (\S+)", out).group(1)
        assert run_tool(T, "submitting", cand, *ident, "--token", tok)[0] == 0
    code, out = run_tool(T, "add", cand, "--company", "Fabrikam", "--role_title", "PMO Analyst",
                         "--job_url", GENERIC)
    assert code == 2 and "AMBIGUOUS" in out and "application_id" in out, out
    code, out = run_tool(T, "attempts", cand)
    assert "attempts not yet resolved: 2" in out
    assert len(rows(cand)) == 1
    # releasing by URL alone is just as ambiguous
    code, out = run_tool(T, "release", cand, "--company", "Fabrikam", "--job_url", GENERIC,
                         "--verified-not-submitted", "--reason", "x")
    assert code == 2 and "AMBIGUOUS" in out
    # with the requisition ID it resolves exactly one
    add(cand, "Fabrikam", "PMO Analyst", application_id="ATS-2", job_url=GENERIC)
    code, out = run_tool(T, "attempts", cand)
    assert "attempts not yet resolved: 1" in out and "ATS-3" in out
    assert len(rows(cand)) == 2


def test_url_only_receipt_with_a_unique_target_still_resolves(cand):
    ident = ["--company", "Fabrikam", "--role_title", "PMO Analyst", "--application_id", "ATS-9",
             "--job_url", GENERIC]
    code, out = run_tool(T, "reserve", cand, *ident)
    tok = re.search(r"token: (\S+)", out).group(1)
    assert run_tool(T, "submitting", cand, *ident, "--token", tok)[0] == 0
    code, out = run_tool(T, "add", cand, "--company", "Fabrikam", "--role_title", "PMO Analyst",
                         "--job_url", GENERIC)
    assert code == 0, out
    assert "attempts not yet resolved: 0" in run_tool(T, "attempts", cand)[1]


# ------------------------------------------- seen: screening without the whole CSV
def test_seen_lists_every_application_and_attempt_in_one_line_each(cand):
    add(cand, "Fabrikam", "PMO Analyst", date_applied="2026-01-05", job_url="https://f.example/jobs/1",
        notes="a long note the scout does not need " * 10)
    add(cand, "Contoso", "Project Coordinator", date_applied="2026-01-06", application_id="REQ-9", status="rejected")
    run_tool(T, "reserve", cand, "--company", "Tailspin", "--role_title", "PMO Officer",
             "--job_url", "https://t.example/jobs/3")
    code, out = run_tool(T, "seen", cand)
    assert code == 0, out
    assert "2 application(s); attempts in flight: 1" in out
    assert "Fabrikam | PMO Analyst | applied | 2026-01-05 | https://f.example/jobs/1" in out
    assert "Contoso | Project Coordinator | rejected | 2026-01-06 | REQ-9" in out
    assert "Tailspin | PMO Officer | ATTEMPT reserved" in out
    assert "long note" not in out


def test_seen_uses_the_same_identity_rules_as_reserve(cand):
    add(cand, "Fabrikam", "PMO Analyst", date_applied="2026-01-05",
        job_url="https://f.example/jobs/1?utm_source=linkedin")
    # same job, tracking parameters differ -> SAME
    code, out = run_tool(T, "seen", cand, "--company", "Fabrikam", "--role_title", "PMO Analyst",
                         "--job_url", "https://f.example/jobs/1")
    assert code == 3 and "SAME" in out, out
    # same company and title, nothing tells them apart -> POSSIBLE DUPLICATE
    code, out = run_tool(T, "seen", cand, "--company", "Fabrikam", "--role_title", "PMO Analyst")
    assert code == 3 and "POSSIBLE DUPLICATE" in out, out
    # a different role at the same company -> new, but the earlier one is listed (reposts)
    code, out = run_tool(T, "seen", cand, "--company", "Fabrikam", "--role_title", "PMO Lead",
                         "--job_url", "https://f.example/jobs/2")
    assert code == 0 and "NEW" in out and "other applications at Fabrikam: 1" in out, out
    code, out = run_tool(T, "seen", cand, "--company", "Northwind", "--role_title", "PMO Analyst",
                         "--job_url", "https://n.example/jobs/1")
    assert code == 0 and "nothing at Northwind yet" in out, out


def test_seen_counts_a_role_in_flight(cand):
    run_tool(T, "reserve", cand, "--company", "Tailspin", "--role_title", "PMO Officer",
             "--job_url", "https://t.example/jobs/3")
    code, out = run_tool(T, "seen", cand, "--company", "Tailspin", "--job_url", "https://t.example/jobs/3")
    assert code == 3 and "SAME" in out, out


def test_seen_cannot_report_new_while_a_reservation_becomes_a_row(cand, monkeypatch, capsys):
    """`add` writes the row and closes the attempt. A `seen` that read the old tracker
    and then the new attempt list would see neither and say NEW. Both reads happen
    under the tracker lock, so the `add` waits and `seen` sees the attempt."""
    url = "https://t.example/jobs/9"
    code, out = run_tool(T, "reserve", cand, "--company", "Tailspin", "--role_title", "PMO Officer", "--job_url", url)
    assert code == 0, out
    sys.path.insert(0, str(REPO / "tools"))
    import tracker
    real_read, adds = tracker.read, []

    def read_then_add(path):
        rows = real_read(path)
        if not adds:   # the reservation becomes a row between the two reads
            adds.append(subprocess.Popen(
                [sys.executable, str(REPO / T), "add", str(cand), "--company", "Tailspin", "--role_title",
                 "PMO Officer", "--job_url", url, "--date_applied", "2026-01-05"],
                cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True))
            try:
                adds[0].wait(timeout=4)   # finishes at once if nothing holds the lock
            except subprocess.TimeoutExpired:
                pass                      # blocked on the lock, as it should be
        return rows
    monkeypatch.setattr(tracker, "read", read_then_add)
    with pytest.raises(SystemExit) as e:
        tracker.cmd_seen(str(cand), ["--company", "Tailspin", "--job_url", url])
    seen = capsys.readouterr().out
    added = adds[0].communicate(timeout=120)[0]
    assert adds[0].returncode == 0, added
    assert e.value.code == 3 and "SAME" in seen and "NEW" not in seen, seen
    code, out = run_tool(T, "seen", cand, "--company", "Tailspin", "--job_url", url)
    assert code == 3 and "SAME" in out, out


# ------------------------------------------- outreach log index
def log(cand, date, person, channel, status):
    d = cand / "outreach"
    d.mkdir(exist_ok=True)
    (d / f"{date}-{person}.md").write_text(
        f"# Outreach\n- date: {date}\n- channel: {channel}\n- status: {status}\n\nHi, exact text.\n", encoding="utf-8")


def test_outreach_index_is_one_line_per_person(cand):
    log(cand, "2026-01-05", "jane-doe", "linkedin", "accepted")
    log(cand, "2026-01-12", "jane-doe", "linkedin", "replied")
    log(cand, "2026-01-07", "janet-roe", "email", "sent")
    code, out = run_tool("tools/outreach_log.py", "index", cand)
    assert code == 0, out
    assert "2 people, 3 logged send(s)" in out
    assert "jane-doe | 2 | 2026-01-05 | 2026-01-12 | linkedin | replied" in out
    assert "janet-roe | 1 | 2026-01-07 | 2026-01-07 | email | sent" in out
    assert "exact text" not in out


def test_outreach_person_shows_only_that_person(cand):
    log(cand, "2026-01-05", "jane-doe", "linkedin", "accepted")
    log(cand, "2026-01-07", "janet-roe", "email", "sent")
    code, out = run_tool("tools/outreach_log.py", "person", cand, "--name", "Jane Doe")
    assert code == 0 and "2026-01-05-jane-doe.md" in out and "exact text" in out and "janet" not in out
    code, out = run_tool("tools/outreach_log.py", "person", cand, "--name", "jane")
    assert "No exact match" in out and "jane-doe" in out and "janet-roe" in out
    code, out = run_tool("tools/outreach_log.py", "person", cand, "--name", "Nobody")
    assert "No outreach logged" in out


def test_outreach_keeps_names_in_other_scripts_apart(cand):
    log(cand, "2026-01-05", "ليلى", "linkedin", "accepted")
    log(cand, "2026-01-07", "سارة", "email", "sent")
    code, out = run_tool("tools/outreach_log.py", "index", cand)
    assert code == 0 and "2 people, 2 logged send(s)" in out, out
    assert "ليلى | 1 |" in out and "سارة | 1 |" in out and "MAYBE ONE PERSON" not in out
    code, out = run_tool("tools/outreach_log.py", "person", cand, "--name", "ليلى")
    assert code == 0 and "ليلى.md" in out and "سارة" not in out, out
    code, out = run_tool("tools/outreach_log.py", "person", cand, "--name", "سارة")
    assert code == 0 and "سارة.md" in out and "ليلى" not in out, out


def test_outreach_finds_a_unicode_name_logged_under_its_ascii_spelling(cand):
    log(cand, "2026-01-05", "jose-garcia", "linkedin", "accepted")
    code, out = run_tool("tools/outreach_log.py", "person", cand, "--name", "José García")
    assert code == 0 and "2026-01-05-jose-garcia.md" in out and "logged under the spelling" in out, out
    # and the other way round, with case and separators normalised
    log(cand, "2026-01-08", "maría-lópez", "email", "sent")
    for name in ("María López", "MARÍA_LÓPEZ", "Maria Lopez"):
        code, out = run_tool("tools/outreach_log.py", "person", cand, "--name", name)
        assert code == 0 and "maría-lópez.md" in out, (name, out)


def test_outreach_asks_for_confirmation_when_two_logged_people_could_match(cand):
    log(cand, "2026-01-05", "jose-garcia", "linkedin", "accepted")
    log(cand, "2026-01-09", "josé-garcía", "email", "sent")
    code, out = run_tool("tools/outreach_log.py", "index", cand)
    assert "2 people" in out and "MAYBE ONE PERSON" in out and "jose-garcia" in out and "josé-garcía" in out
    for name in ("José García", "Jose Garcia"):
        code, out = run_tool("tools/outreach_log.py", "person", cand, "--name", name)
        assert code == 4 and "AMBIGUOUS" in out and "exact text" not in out, (name, out)
        assert "jose-garcia" in out and "josé-garcía" in out
    code, out = run_tool("tools/outreach_log.py", "person", cand, "--name", "jose-garcia", "--exact")
    assert code == 0 and "2026-01-05-jose-garcia.md" in out and "josé" not in out, out
    code, out = run_tool("tools/outreach_log.py", "person", cand, "--name", "José García", "--exact")
    assert code == 0 and "2026-01-09-josé-garcía.md" in out and "jose-garcia.md" not in out, out


def test_outreach_never_matches_a_different_name_through_a_lossy_ascii_spelling(cand):
    """Dropping the surnames would leave "wei" for both: a single, wrong history."""
    log(cand, "2026-12-15", "王-wei", "linkedin", "sent")
    code, out = run_tool("tools/outreach_log.py", "person", cand, "--name", "李 Wei")
    assert code == 0 and "王" not in out and "exact text" not in out, out
    assert "No outreach logged" in out
    code, out = run_tool("tools/outreach_log.py", "person", cand, "--name", "王 Wei")
    assert code == 0 and "2026-12-15-王-wei.md" in out and "exact text" in out, out
    code, out = run_tool("tools/outreach_log.py", "person", cand, "--name", "Wei")
    assert "No exact match" in out and "王-wei" in out and "exact text" not in out, out
