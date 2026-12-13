"""The application tracker (candidate/applications/tracker.csv).

  python tools/tracker.py add    <candidate_dir> --company X --role_title Y [--field value ...]
  python tools/tracker.py update <candidate_dir> --match "company=X;role_title=Y" --field value ...
  python tools/tracker.py due    <candidate_dir> [--today YYYY-MM-DD]
  python tools/tracker.py stats  <candidate_dir>
  python tools/tracker.py backup <candidate_dir> [--label why]
  python tools/tracker.py backfill <candidate_dir>   (fill an empty furthest_status from the backups)

Follow-up dates use working days. The weekend comes from candidate/targets.yaml
(working_week.weekend, e.g. [sat, sun] or [fri, sat]); default sat+sun.
"""
import argparse
import csv
import datetime as dt
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import REPO, candidate_paths, load_yaml  # noqa: E402

FIELDS = (REPO / "templates" / "tracker.template.csv").read_text(encoding="utf-8").strip().split(",")
REPLIED = {"acknowledged", "recruiter-replied", "assessment", "screening", "interview", "offer"}
# Forward stages, in order. A later rejection/silence never lowers the furthest
# stage reached, so "interviewed, then rejected" still counts as a reply.
STAGES = ["queued", "applied", "acknowledged", "recruiter-replied", "assessment",
          "screening", "interview", "offer"]


def furthest(*statuses):
    ranked = [s for s in statuses if s in STAGES]
    return max(ranked, key=STAGES.index) if ranked else ""


def reached(row):
    """The furthest stage a row ever reached (old tracker files without the
    furthest_status column fall back to the current status)."""
    return furthest(row.get("furthest_status") or "", row.get("status") or "")
DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def weekend(candidate_dir):
    t = candidate_paths(candidate_dir)["targets"]
    if t.exists():
        wk = (load_yaml(t).get("working_week") or {}).get("weekend")
        if wk:
            return {DAYS[d.lower()[:3]] for d in wk}
    return {5, 6}


def add_working_days(start, n, off):
    d = start
    while n > 0:
        d += dt.timedelta(days=1)
        if d.weekday() not in off:
            n -= 1
    return d


def read(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:  # files created before a column existed still load
        for k in FIELDS:
            r.setdefault(k, "")
            if r[k] is None:
                r[k] = ""
    return rows


def write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def backup(path, label=""):
    if path.exists():
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = path.with_name(f"tracker.csv.bak-{stamp}{'-' + label if label else ''}")
        shutil.copy2(path, dest)
        return dest


def parse_fields(extra):
    out, key = {}, None
    for tok in extra:
        if tok.startswith("--"):
            key = tok[2:]
            if key not in FIELDS:
                sys.exit(f"Unknown field {key}. Fields: {', '.join(FIELDS)}")
            out[key] = ""
        elif key:
            out[key] = (out[key] + " " + tok).strip()
    return out


def cmd_add(c, extra):
    p = candidate_paths(c)["tracker"]
    rows = read(p)
    row = {f: "" for f in FIELDS}
    row.update(parse_fields(extra))
    if not row["company"] or not row["role_title"]:
        sys.exit("--company and --role_title are required")
    row["date_applied"] = row["date_applied"] or dt.date.today().isoformat()
    row["status"] = row["status"] or "applied"
    row["status_date"] = row["status_date"] or row["date_applied"]
    row["furthest_status"] = furthest(row["furthest_status"], row["status"])
    if row["status"] == "applied":
        off = weekend(c)
        d0 = dt.date.fromisoformat(row["date_applied"])
        f1 = add_working_days(d0, 5, off)
        row["followup_1_due"] = row["followup_1_due"] or f1.isoformat()
        row["followup_2_due"] = row["followup_2_due"] or add_working_days(f1, 7, off).isoformat()
    dupes = [r for r in rows if r["company"].lower() == row["company"].lower()
             and r["role_title"].lower() == row["role_title"].lower()]
    if dupes:
        print(f"WARNING: {len(dupes)} existing row(s) for this company + role. Check for a duplicate.")
    backup(p, "add")
    rows.append(row)
    write(p, rows)
    print(f"added row {len(rows)}: {row['company']} | {row['role_title']} | {row['status']}")


def cmd_update(c, match, extra):
    p = candidate_paths(c)["tracker"]
    rows = read(p)
    cond = dict(kv.split("=", 1) for kv in match.split(";") if kv)
    hits = [r for r in rows if all(r.get(k, "").lower() == v.lower() for k, v in cond.items())]
    if len(hits) != 1:
        sys.exit(f"--match must select exactly one row; it selected {len(hits)}")
    changes = parse_fields(extra)
    if "notes" in changes and hits[0]["notes"]:
        changes["notes"] = hits[0]["notes"] + " | " + changes["notes"]
    if "furthest_status" in changes and changes["furthest_status"] not in STAGES:
        sys.exit(f"--furthest_status must be one of: {', '.join(STAGES)}")
    if "status" in changes or "furthest_status" in changes:
        if "status" in changes:
            changes.setdefault("status_date", dt.date.today().isoformat())
        # Never lowers the stage; a manual --furthest_status can raise it (e.g. for old rows).
        changes["furthest_status"] = furthest(reached(hits[0]), changes.get("status", ""),
                                              changes.get("furthest_status", ""))
    backup(p, "update")
    hits[0].update(changes)
    write(p, rows)
    print("updated:", {k: v for k, v in changes.items()})


def cmd_due(c, today):
    rows = read(candidate_paths(c)["tracker"])
    today = dt.date.fromisoformat(today) if today else dt.date.today()
    due1, due2, silent = [], [], []
    for r in rows:
        if r["status"] != "applied":
            continue
        if r["followup_1_due"] and not r["followup_1_sent"] and dt.date.fromisoformat(r["followup_1_due"]) <= today:
            due1.append(r)
        elif r["followup_2_due"] and r["followup_1_sent"] and not r["followup_2_sent"] \
                and dt.date.fromisoformat(r["followup_2_due"]) <= today:
            due2.append(r)
        if r["date_applied"] and (today - dt.date.fromisoformat(r["date_applied"])).days >= 21:
            silent.append(r)
    for label, group in (("FOLLOW-UP 1 DUE", due1), ("FOLLOW-UP 2 DUE", due2), ("MARK SILENT (21+ days)", silent)):
        print(f"\n{label}: {len(group)}")
        for r in group:
            contact = r["hr_contact_name"] or "no named contact"
            print(f"  {r['date_applied']}  {r['company']} | {r['role_title']} | {contact} | {r['apply_channel']}")


def cmd_stats(c):
    rows = read(candidate_paths(c)["tracker"])
    applied = [r for r in rows if r["status"] not in ("queued", "withdrawn", "")]
    n = len(applied)
    print(f"rows: {len(rows)}  submitted: {n}")
    print("by status:", dict(Counter(r["status"] for r in rows)))
    if not n:
        return
    rate = lambda rs: f"{sum(reached(r) in REPLIED for r in rs)}/{len(rs)} = {100 * sum(reached(r) in REPLIED for r in rs) / len(rs):.1f}%"
    print("reply rate overall:", rate(applied))
    for key in ("apply_channel", "market", "source_platform"):
        groups = defaultdict(list)
        for r in applied:
            groups[r[key] or "(blank)"].append(r)
        print(f"reply rate by {key}:")
        for k, rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            print(f"  {k}: {rate(rs)}")
    with_c = [r for r in applied if r["hr_contact_name"]]
    without = [r for r in applied if not r["hr_contact_name"]]
    if with_c:
        print("with named contact:", rate(with_c))
    if without:
        print("without named contact:", rate(without))
    blank = [r for r in rows if not r["status"]]
    if blank:
        print(f"WARNING: {len(blank)} rows have a blank status. That corrupts the ratios.")
    unknown = unknown_history(rows)
    if unknown:
        print(f"WARNING: {len(unknown)} row(s) are {'/'.join(CLOSED)} with no furthest_status, so any "
              "earlier reply, screening or interview isn't counted (rows from before this column existed). "
              f"Run: python tools/tracker.py backfill {c}   or set one by hand: "
              f"python tools/tracker.py update {c} --match \"company=X;role_title=Y\" --furthest_status interview")
    if n >= 100 and sum(reached(r) in REPLIED for r in applied) / n < 0.02:
        print("HONEST-MATH TEST FAILED: under 2% replies after 100+ applications. Fix the positioning, not the volume.")


CLOSED = ("rejected", "silent", "withdrawn")


def unknown_history(rows):
    """Closed rows whose furthest stage was never recorded."""
    return [r for r in rows if r["status"] in CLOSED and not r.get("furthest_status")]


def key(row):
    return (row.get("company", "").strip().lower(), row.get("role_title", "").strip().lower())


def cmd_backfill(c):
    """Fill an empty furthest_status from the backups tracker.py writes before
    every change: the furthest stage any backup shows for that company + role."""
    p = candidate_paths(c)["tracker"]
    rows = read(p)
    backups = sorted(p.parent.glob("tracker.csv.bak*"))
    seen = defaultdict(set)
    for b in backups:
        try:
            for r in read(b):
                seen[key(r)].update(x for x in (r.get("status"), r.get("furthest_status")) if x)
        except (csv.Error, UnicodeDecodeError) as e:
            print(f"skipped unreadable backup {b.name}: {e}")
    changed = []
    for r in rows:
        if r.get("furthest_status"):
            continue
        best = furthest(r["status"], *seen.get(key(r), ()))
        if best:
            changed.append((r, best))
    print(f"read {len(backups)} backup(s)")
    if not changed:
        print("nothing to backfill")
    else:
        print("backup:", backup(p, "backfill"))
        for r, best in changed:
            print(f"  {r['company']} | {r['role_title']}: furthest_status = {best}  (status now: {r['status']})")
            r["furthest_status"] = best
        write(p, rows)
        print(f"backfilled {len(changed)} row(s)")
    left = unknown_history(rows)
    if left:
        print(f"{len(left)} closed row(s) still have no history in any backup. If one of them got a "
              "reply or interview, set it by hand: tracker.py update ... --furthest_status <stage>")
        for r in left:
            print(f"  {r['company']} | {r['role_title']} ({r['status']})")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["add", "update", "due", "stats", "backup", "backfill"])
    ap.add_argument("candidate_dir")
    ap.add_argument("--match")
    ap.add_argument("--today")
    ap.add_argument("--label", default="")
    a, extra = ap.parse_known_args()
    if a.command == "add":
        cmd_add(a.candidate_dir, extra)
    elif a.command == "update":
        if not a.match:
            sys.exit("--match is required")
        cmd_update(a.candidate_dir, a.match, extra)
    elif a.command == "due":
        cmd_due(a.candidate_dir, a.today)
    elif a.command == "stats":
        cmd_stats(a.candidate_dir)
    elif a.command == "backfill":
        cmd_backfill(a.candidate_dir)
    else:
        print("backup:", backup(candidate_paths(a.candidate_dir)["tracker"], a.label))


if __name__ == "__main__":
    main()
