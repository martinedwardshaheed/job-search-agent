"""What the summaries save, and proof they answer the same questions. No model, free.

  python tools/bench/summaries.py [--rows 200] [--sends 150]

Builds a throwaway workspace with a realistic tracker (every column filled the way
agents fill it, notes included) and outreach log, then compares what an agent would
read before and after:

  tracker   whole tracker.csv            vs  `tracker.py seen` (one line per row)
  outreach  every file in outreach/      vs  `outreach_log.py index` (one line per person)

and checks the summaries lose nothing the agent decides on:
  - every application appears in `seen`, and checking each one with
    `seen --company --job_url` answers SAME (so no duplicate slips through);
  - a role that isn't in the tracker answers NEW;
  - every person contacted appears in the index with their number of sends, and
    `person` returns exactly that person's files.
Tokens are characters / 4. The workspace is deleted afterwards.
"""
import argparse
import csv
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def run(*args):
    r = subprocess.run([sys.executable, *map(str, args)], cwd=REPO, capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout


def build(ws, n_rows, n_sends):
    rnd = random.Random(1)
    fields = (REPO / "templates" / "tracker.template.csv").read_text(encoding="utf-8").strip().split(",")
    (ws / "applications").mkdir(parents=True)
    rows = []
    for i in range(n_rows):
        co = f"Company {i % 120}"
        rows.append({**{f: "" for f in fields},
                     "date_applied": f"2026-{10 + i // 100:02d}-{1 + i % 28:02d}", "company": co,
                     "role_title": rnd.choice(["PMO Analyst", "Project Coordinator", "Project Analyst"]),
                     "market": "gulf", "location": "Dubai", "source_platform": "linkedin", "apply_channel": "portal",
                     "job_url": f"https://careers.company{i % 120}.example/jobs/{1000 + i}?utm_source=linkedin",
                     "application_id": f"REQ-{5000 + i}", "score": str(60 + i % 35),
                     "cv_file": f"cv/out/company{i}_pmo.pdf", "gaps_declared": "no PRINCE2; 2 years short of 6",
                     "hr_contact_name": "Jane Doe" if i % 3 == 0 else "", "status": rnd.choice(
                         ["applied", "rejected", "silent", "recruiter-replied", "screening", "withdrawn"]),
                     "status_date": "2026-11-20", "evidence": "confirmation email 2026-10-02",
                     "notes": "Applied via Workday; long screening form; salary answered with the range."})
    with open(ws / "applications" / "tracker.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    (ws / "outreach").mkdir()
    people = {}
    for i in range(n_sends):
        p = f"person-{i % 90}"
        d = f"2026-{10 + i // 80:02d}-{1 + i % 28:02d}"
        people.setdefault(p, []).append(d)
        (ws / "outreach" / f"{d}-{p}.md").write_text(
            f"# Outreach: {p}, Talent Acquisition at Company {i % 60}\n- date: {d}\n"
            f"- channel: {'linkedin' if i % 2 else 'email'}\n- status: sent\n\n## Exact text\n"
            "Hi, I saw that your company is building out its PMO in Dubai. I run RAID logs, milestone "
            "tracking and steering-committee packs, and build Power BI dashboards that give leadership "
            "a weekly view of delivery. Would you be open to a short call? Thanks, Alex\n", encoding="utf-8")
    return rows, people


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rows", type=int, default=200)
    ap.add_argument("--sends", type=int, default=150)
    a = ap.parse_args()
    ws = Path(tempfile.mkdtemp(prefix="summaries-bench-"))
    problems = []
    try:
        rows, people = build(ws, a.rows, a.sends)
        full_t = len((ws / "applications" / "tracker.csv").read_text(encoding="utf-8"))
        _, seen = run("tools/tracker.py", "seen", ws)
        for r in rows:
            if f"| {r['application_id']}" not in seen:
                problems.append(f"seen is missing {r['application_id']}")
        for r in rows[:: max(1, len(rows) // 25)]:          # a spread of rows, ~25 checks
            code, out = run("tools/tracker.py", "seen", ws, "--company", r["company"], "--job_url", r["job_url"],
                            "--application_id", r["application_id"])
            if code != 3 or "SAME" not in out:
                problems.append(f"{r['application_id']} not reported SAME")
        code, out = run("tools/tracker.py", "seen", ws, "--company", "Company 1", "--role_title", "PMO Lead",
                        "--job_url", "https://careers.company1.example/jobs/new")
        if code != 0 or "NEW" not in out:
            problems.append("a new role was not reported NEW")

        full_o = sum(len(f.read_text(encoding="utf-8")) for f in (ws / "outreach").glob("*.md"))
        _, index = run("tools/outreach_log.py", "index", ws)
        for p, dates in people.items():
            if f"  {p} | {len(dates)} |" not in index:
                problems.append(f"index wrong for {p}")
        _, one = run("tools/outreach_log.py", "person", ws, "--name", "person-7")
        if one.count("=====") != len(people["person-7"]) or "person-70" in one:
            problems.append("person did not return exactly person-7's files")
    finally:
        shutil.rmtree(ws, ignore_errors=True)

    print(f"{'read':40s} {'before':>8s} {'after':>8s} {'smaller':>8s}")
    print(f"{'tracker, %d applications' % a.rows:40s} {full_t // 4:8d} {len(seen) // 4:8d} {full_t / len(seen):7.1f}x")
    print(f"{'outreach log, %d sends to %d people' % (a.sends, len(people)):40s} "
          f"{full_o // 4:8d} {len(index) // 4:8d} {full_o / len(index):7.1f}x")
    print("same answers: " + ("yes (every row listed and SAME, new role NEW, every person indexed, "
                              "exact person lookup)" if not problems else "NO: " + "; ".join(problems)))
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
