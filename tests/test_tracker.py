"""tracker.py: rows, follow-ups and an honest reply rate."""
import csv

from conftest import run_tool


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


def test_duplicate_warning(cand):
    add(cand, "Fabrikam", "PMO Analyst")
    code, out = run_tool("tools/tracker.py", "add", cand, "--company", "fabrikam", "--role_title", "pmo analyst")
    assert code == 0 and "duplicate" in out.lower()
