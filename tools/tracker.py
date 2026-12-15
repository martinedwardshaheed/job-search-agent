"""The application tracker (candidate/applications/tracker.csv).

  python tools/tracker.py reserve  <candidate_dir> --company X --role_title Y --job_url URL [--application_id ID] [--run R]
  python tools/tracker.py reserve  <candidate_dir> ... --token T       (the same paused workflow resumes)
  python tools/tracker.py submitting <candidate_dir> --company X --job_url URL [--application_id ID] --token T
  python tools/tracker.py release  <candidate_dir> --job_url URL ... --reason "..." [--verified-not-submitted]
  python tools/tracker.py attempts <candidate_dir>          (reservations not yet resolved)
  python tools/tracker.py add    <candidate_dir> --company X --role_title Y [--field value ...]
  python tools/tracker.py update <candidate_dir> --match "company=X;role_title=Y" --field value ...
  python tools/tracker.py classify <candidate_dir> --match "..." --as receipt|reply   (legacy 'acknowledged' rows)
  python tools/tracker.py due    <candidate_dir> [--today YYYY-MM-DD]
  python tools/tracker.py stats  <candidate_dir>
  python tools/tracker.py seen   <candidate_dir>                 (one short line per application: for screening)
  python tools/tracker.py seen   <candidate_dir> --company X [--role_title Y] [--job_url URL] [--application_id ID]
  python tools/tracker.py backup <candidate_dir> [--label why]
  python tools/tracker.py backfill <candidate_dir>   (fill an empty furthest_status from the backups)

Identity. A row is the same application as another when they share an
employer-scoped application/requisition ID or a canonical job URL. When both rows
carry an ID, the IDs decide, even if they share a generic apply URL. Company +
title is only a fallback for rows that have neither, so two requisitions with the
same title stay separate. `add` is idempotent on that identity. Every change to
the tracker or an attempt holds one cross-process lock.

Attempts. Before the final submit, `reserve` claims the role atomically and prints
a token (a second run gets "already reserved"; the same paused workflow resumes
with --token). `submitting --token` moves it from reserved to submitting exactly
once: the moment after which the employer may have it. A crash after that leaves
an UNRESOLVED attempt: check the employer's applied list or confirmation email,
then either `add` (submitted) or `release --verified-not-submitted`. Never retry
a submit while it is unresolved.

Receipts. An automated "we received your application" is evidence, not a reply.
Record it with --receipt_date (or --status acknowledged, which does the same). The
row stays `applied`: follow-ups and the 21-day silence still apply, and it adds
nothing to the recruiter reply rate.

Follow-up dates use working days. The weekend comes from candidate/targets.yaml
(working_week.weekend, e.g. [sat, sun] or [fri, sat]); default sat+sun.
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import uuid
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import REPO, candidate_paths, file_lock, load_yaml, norm  # noqa: E402

FIELDS = (REPO / "templates" / "tracker.template.csv").read_text(encoding="utf-8").strip().split(",")
# A recruiter reply or real progression. An automated receipt is NOT a reply.
REPLIED = {"recruiter-replied", "assessment", "screening", "interview", "offer"}
# Forward stages, in order. A later rejection/silence never lowers the furthest
# stage reached, so "interviewed, then rejected" still counts as a reply.
# "acknowledged" stays only so old rows still sort; it means "unknown: a receipt
# or a reply?" until `classify` settles it from the evidence.
LEGACY_ACK = "acknowledged"
STAGES = ["queued", "applied", LEGACY_ACK, "recruiter-replied", "assessment",
          "screening", "interview", "offer"]
CLOSED = ("rejected", "silent", "withdrawn")
DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def furthest(*statuses):
    ranked = [s for s in statuses if s in STAGES]
    return max(ranked, key=STAGES.index) if ranked else ""


def reached(row):
    """The furthest stage a row ever reached (old tracker files without the
    furthest_status column fall back to the current status)."""
    return furthest(row.get("furthest_status") or "", row.get("status") or "")


# ---------------------------------------------------------------- identity
# Query parameters that only track where a click came from. Everything else in
# the query is kept: on many boards it IS the job id (?jk=..., ?gh_jid=..., ?currentJobId=...).
TRACKING = {"ref", "refid", "src", "source", "trk", "trackingid", "lipi", "origin", "from", "gclid",
            "fbclid", "mc_cid", "mc_eid", "sid", "share", "shared", "campaign", "medium", "feed"}


def canonical_url(url):
    u = (url or "").strip()
    if not u:
        return ""
    if "://" not in u:
        u = "https://" + u
    parts = urlsplit(u)
    host = parts.netloc.lower()
    host = host[4:] if host.startswith("www.") else host
    q = sorted((k, v) for k, v in parse_qsl(parts.query)
               if not (k.lower().startswith("utm_") or k.lower() in TRACKING))
    return urlunsplit(("https", host, parts.path.rstrip("/"), urlencode(q), ""))


def app_id_key(row):
    """Employer-scoped requisition/application ID, or ''."""
    if (row.get("application_id") or "").strip():
        return f"id:{norm(row.get('company'))}:{norm(row['application_id'])}"
    return ""


def url_key(row):
    u = canonical_url(row.get("job_url"))
    return "url:" + u if u else ""


def strong_keys(row):
    """Employer-scoped application/requisition ID and canonical job URL."""
    return {k for k in (app_id_key(row), url_key(row)) if k}


def reservation_key(row):
    """The one key a reservation is filed under: the requisition ID when there is
    one (a generic apply URL can be shared by several requisitions), else the URL."""
    return app_id_key(row) or url_key(row)


def title_key(row):
    return norm(row.get("company")), norm(row.get("role_title"))


def relation(a, b):
    """'same' application, 'distinct', or 'ambiguous' (same company + title and
    nothing that tells them apart for sure).

    Requisition IDs win: two rows that both carry one are the same application only
    if the employer-scoped IDs match, even when they share an apply URL (some
    portals use one generic URL for every job). The URL decides only when at least
    one side has no ID."""
    ida, idb = app_id_key(a), app_id_key(b)
    if ida and idb:
        return "same" if ida == idb else "distinct"
    if url_key(a) and url_key(a) == url_key(b):
        return "same"
    if title_key(a) != title_key(b):
        return "distinct"
    return "ambiguous"               # no IDs, or only URLs (one job can have several)


def describe(row, i=None):
    ident = row.get("application_id") or canonical_url(row.get("job_url")) or "no id/url"
    where = f"row {i + 1}: " if i is not None else ""
    return f"{where}{row.get('company')} | {row.get('role_title')} | {ident} | {row.get('status', '')}"


# ---------------------------------------------------------------- files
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
    """Replace the tracker atomically. Callers hold tracker_lock(), so no other
    writer can read-modify-write in between; the temp file is unique anyway."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        for attempt in range(50):        # Windows: a reader may hold the file for a moment
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 49:
                    raise
                time.sleep(0.05)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def tracker_lock(c, timeout=120):
    """One writer at a time for the tracker AND its attempts, across processes."""
    p = candidate_paths(c)["tracker"]
    return file_lock(p.parent / ".tracker.lock", timeout, "The tracker")


def backup(path, label=""):
    if path.exists():
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        dest = path.with_name(f"tracker.csv.bak-{stamp}{'-' + label if label else ''}")
        shutil.copy2(path, dest)
        return dest


def parse_fields(extra, allowed=FIELDS):
    out, key = {}, None
    for tok in extra:
        if tok.startswith("--"):
            key = tok[2:]
            if key not in allowed:
                sys.exit(f"Unknown field {key}. Fields: {', '.join(allowed)}")
            out[key] = ""
        elif key:
            out[key] = (out[key] + " " + tok).strip()
    return out


# ---------------------------------------------------------------- attempts
def attempts_dir(c):
    return candidate_paths(c)["tracker"].parent / "attempts"


def key_file(c, key):
    return attempts_dir(c) / (hashlib.sha256(key.encode("utf-8")).hexdigest()[:24] + ".json")


def live_attempts(c):
    d = attempts_dir(c)
    out = []
    for f in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return out


def find_attempt(c, row):
    return [a for a in live_attempts(c) if relation(row, a) == "same"]


def save_attempt(c, rec):
    f = key_file(c, rec["key"])
    tmp = f.with_name(f.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)


def close_attempt(c, rec, resolution):
    rec = dict(rec, resolution=resolution, resolved_at=dt.datetime.now().isoformat(timespec="seconds"))
    done = attempts_dir(c) / "resolved"
    done.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    (done / f"{stamp}-{key_file(c, rec['key']).stem}.json").write_text(
        json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        key_file(c, rec["key"]).unlink()
    except FileNotFoundError:
        pass


def identity(x):
    return app_id_key(x) or url_key(x) or "title:%s:%s" % title_key(x)


def evidence_targets(c, row, rows):
    """Tracker rows and live attempts this evidence matches, and how many distinct
    applications they are. Evidence with only a URL can match several requisitions
    that share one generic apply URL: then it identifies none of them."""
    hit_rows = [(i, r) for i, r in enumerate(rows) if relation(row, r) == "same"]
    hit_att = find_attempt(c, row)
    idents = {identity(r) for _, r in hit_rows} | {identity(a) for a in hit_att}
    return hit_rows, hit_att, idents


def refuse_ambiguous(hit_rows, hit_att, what):
    print(f"AMBIGUOUS: this {what} has no requisition ID and its URL matches more than one application:")
    for i, r in hit_rows:
        print("  tracker " + describe(r, i))
    for a in hit_att:
        print(f"  attempt ({a.get('state')}) " + describe(a))
    print("Nothing was changed; every attempt is kept. Find the requisition ID (confirmation email, "
          "applied list) and run again with --application_id, or ask the candidate.")
    sys.exit(2)


def ident_row(fields, need_strong=True):
    row = {f: "" for f in FIELDS}
    row.update(fields)
    if need_strong and not strong_keys(row):
        sys.exit("--job_url or --application_id (with --company) is required to identify the requisition")
    return row


UNRESOLVED_MSG = ("UNRESOLVED: that attempt reached the submit step and may be with the employer. "
                  "Never click Submit again. Check the employer's applied list or the confirmation "
                  "email first.")


def cmd_reserve(c, extra, distinct=False, run="", token=""):
    """Claim a requisition for one workflow. Prints a token: the paused workflow
    keeps it (in its action file) and resumes with --token. Anyone else is refused."""
    row = ident_row(parse_fields(extra))
    if not row["company"] or not row["role_title"]:
        sys.exit("--company and --role_title are required")
    with tracker_lock(c):
        mine = [a for a in find_attempt(c, row)]
        if token:
            match = [a for a in mine if a.get("token") == token]
            if not match:
                print("REFUSED: no reservation with that token for this requisition.")
                for a in mine:
                    print(f"ALREADY RESERVED ({a.get('state')}) by run {a.get('run') or '?'}: {describe(a)}")
                sys.exit(3)
            if match[0].get("state") != "reserved":
                print(UNRESOLVED_MSG)
                sys.exit(3)
            print(f"resumed reservation: {describe(match[0])}\ntoken: {token}")
            return

        rows = read(candidate_paths(c)["tracker"])
        same = [(i, r) for i, r in enumerate(rows) if relation(row, r) == "same"]
        if same:
            print("ALREADY APPLIED: " + "; ".join(describe(r, i) for i, r in same))
            print("Do not submit again.")
            sys.exit(3)
        if mine:
            other = mine[0]
            print(f"ALREADY RESERVED ({other.get('state', '?')}) by run {other.get('run') or '?'} "
                  f"at {other.get('reserved_at', '?')}: {describe(other)}")
            if other.get("state") == "submitting":
                print(UNRESOLVED_MSG)
            else:
                print("If this is the same paused workflow, resume it with --token <its token>.")
            sys.exit(3)
        amb = [(i, r) for i, r in enumerate(rows) if relation(row, r) == "ambiguous"]
        amb_att = [a for a in live_attempts(c) if relation(row, a) == "ambiguous"]
        if (amb or amb_att) and not distinct:
            for i, r in amb:
                print("POSSIBLE DUPLICATE in tracker: " + describe(r, i))
            for a in amb_att:
                print(f"POSSIBLE DUPLICATE attempt ({a.get('state')}): " + describe(a))
            print("Same company and title, and nothing proves they are different requisitions. Compare the "
                  "requisition IDs. Only if they differ, run again with --distinct-requisition.")
            sys.exit(3)

        key = reservation_key(row)
        attempts_dir(c).mkdir(parents=True, exist_ok=True)
        rec = {"key": key, "token": uuid.uuid4().hex, "company": row["company"],
               "role_title": row["role_title"], "job_url": row["job_url"],
               "application_id": row["application_id"], "run": run, "state": "reserved",
               "reserved_at": dt.datetime.now().isoformat(timespec="seconds")}
        try:  # O_EXCL as well as the lock: never two files for one key
            fd = os.open(key_file(c, key), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            print(f"ALREADY RESERVED: {describe(row)}")
            sys.exit(3)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(rec, indent=2, ensure_ascii=False))
    print(f"reserved: {describe(row)}")
    print(f"token: {rec['token']}")
    print("Keep the token with the action (reservation_token in the action file). Resume with --token; "
          "`submitting` needs it too.")


def cmd_submitting(c, extra, token):
    """reserved -> submitting, exactly once, by the holder of the token. This is
    the last step before the Submit click; any other state forces reconciliation."""
    row = ident_row(parse_fields(extra))
    if not token:
        sys.exit("--token is required: the reservation token printed by `reserve`.")
    with tracker_lock(c):
        match = [a for a in find_attempt(c, row) if a.get("token") == token]
        if not match:
            print("REFUSED: no reservation with that token for this requisition. Do not click Submit.")
            sys.exit(3)
        rec = match[0]
        if rec.get("state") != "reserved":
            print(UNRESOLVED_MSG)
            sys.exit(3)
        rec = dict(rec, state="submitting", submitting_at=dt.datetime.now().isoformat(timespec="seconds"))
        save_attempt(c, rec)
    print(f"submitting: {describe(rec)}. Click Submit ONCE. If this run stops before `add`, "
          "the attempt stays UNRESOLVED.")


def cmd_release(c, extra, reason, verified):
    row = ident_row(parse_fields(extra))
    found = find_attempt(c, row)
    if not found:
        sys.exit("No reservation for this requisition.")
    if len({identity(a) for a in found}) > 1:
        refuse_ambiguous([], found, "release")
    rec = found[0]
    if rec.get("state") == "submitting" and not verified:
        print("REFUSED: this attempt reached the submit step and may be with the employer. Check the "
              "employer's applied list or the confirmation email. Submitted: run `tracker.py add`. "
              "Verified NOT submitted: run release again with --verified-not-submitted and the evidence "
              "in --reason. Still unclear: leave it for the candidate.")
        sys.exit(3)
    if not reason:
        sys.exit("--reason is required (what was checked)")
    close_attempt(c, rec, f"released: {reason}")
    print(f"released: {describe(rec)}")


def cmd_attempts(c):
    live = live_attempts(c)
    print(f"attempts not yet resolved: {len(live)}")
    for a in live:
        flag = "UNRESOLVED (may be with the employer) " if a.get("state") == "submitting" else ""
        print(f"  {flag}{a.get('state')}: {describe(a)}  run {a.get('run') or '?'} since {a.get('reserved_at')}")


def unresolved_banner(c):
    bad = [a for a in live_attempts(c) if a.get("state") == "submitting"]
    if bad:
        print(f"UNRESOLVED SUBMISSIONS: {len(bad)}. Check the employer's applied list or confirmation email "
              "before any retry, then `tracker.py add` or `release --verified-not-submitted`:")
        for a in bad:
            print(f"  {describe(a)}  (submit started {a.get('submitting_at')})")


# ---------------------------------------------------------------- screening
def short(row):
    ident = row.get("application_id") or canonical_url(row.get("job_url")) or "no id/url"
    when = row.get("date_applied") or row.get("status_date") or ""
    return f"{row.get('company')} | {row.get('role_title')} | {row.get('status') or '?'} | {when} | {ident}"


def cmd_seen(c, extra):
    """What the scout needs to never re-surface a role, without reading every column
    of the tracker. Without --company: every application and live attempt, one short
    line each. With --company (and a URL, ID or title): the same identity rules as
    `reserve`, so SAME and POSSIBLE DUPLICATE mean exactly what they mean there.
    Exit 3 when the role is SAME or POSSIBLE DUPLICATE, else 0."""
    # One consistent view: `add` writes the row and closes the attempt under this lock,
    # so reading them apart could see neither and say NEW. Released before any output.
    with tracker_lock(c):
        rows = read(candidate_paths(c)["tracker"])
        live = live_attempts(c)
    want = parse_fields(extra) if extra else {}
    if not want:
        print(f"tracker: {len(rows)} application(s); attempts in flight: {len(live)}")
        print("company | role | status | date | requisition id or job URL")
        for r in sorted(rows, key=lambda r: (norm(r.get("company", "")), r.get("date_applied", ""))):
            print("  " + short(r))
        for a in live:
            print(f"  {a.get('company')} | {a.get('role_title')} | ATTEMPT {a.get('state')} | "
                  f"{a.get('reserved_at', '')[:10]} | {a.get('application_id') or canonical_url(a.get('job_url'))}")
        return
    if not want.get("company"):
        sys.exit("--company is required (add --job_url, --application_id or --role_title to check one role)")
    row = ident_row(want, need_strong=False)
    company = [r for r in rows if norm(r.get("company", "")) == norm(row["company"])]
    same = [r for r in rows if relation(row, r) == "same"] + [a for a in live if relation(row, a) == "same"]
    amb = [] if not row["role_title"] else \
        [r for r in rows if relation(row, r) == "ambiguous"] + [a for a in live if relation(row, a) == "ambiguous"]
    if not (row["job_url"] or row["application_id"] or row["role_title"]):
        same, amb = [], []                     # company only: just list what we have there
    for r in same:
        print("SAME: " + short(r))
    for r in amb:
        print("POSSIBLE DUPLICATE (same company and title, nothing tells them apart): " + short(r))
    others = [r for r in company if r not in same and r not in amb]
    if others:
        print(f"other applications at {row['company']}: {len(others)}")
        for r in others:
            print("  " + short(r))
    if not (same or amb):
        print("NEW: not in the tracker or in flight" + ("" if company else f" (nothing at {row['company']} yet)"))
    sys.exit(3 if same or amb else 0)


# ---------------------------------------------------------------- rows
def cmd_add(c, extra, distinct=False):
    p = candidate_paths(c)["tracker"]
    rows = read(p)
    row = {f: "" for f in FIELDS}
    row.update(parse_fields(extra))
    if not row["company"] or not row["role_title"]:
        sys.exit("--company and --role_title are required")

    same, attempts, idents = evidence_targets(c, row, rows)
    if not app_id_key(row) and len(idents) > 1:
        refuse_ambiguous(same, attempts, "record")
    if same:   # idempotent: a retried `add` after a crash never makes a second row
        for a in attempts:            # a single identity: these are attempts at that same row
            close_attempt(c, a, f"recorded in tracker (existing {describe(*same[0][::-1])})")
        print(f"already recorded, nothing added: {describe(same[0][1], same[0][0])}")
        return
    if not row["application_id"] and len(attempts) == 1 and attempts[0].get("application_id"):
        row["application_id"] = attempts[0]["application_id"]   # the evidence settles that attempt
    amb = [(i, r) for i, r in enumerate(rows) if relation(row, r) == "ambiguous"]
    if amb and not distinct:
        for i, r in amb:
            print("POSSIBLE DUPLICATE: " + describe(r, i))
        print("Same company and title with no requisition ID to tell them apart. Add --application_id "
              "(the requisition ID), or, if you checked that this is a different requisition, "
              "--distinct-requisition. Nothing was added.")
        sys.exit(2)
    for i, r in enumerate(rows):
        if title_key(r) == title_key(row):
            print(f"note: same title, different requisition, tracked separately from {describe(r, i)}")

    row["date_applied"] = row["date_applied"] or dt.date.today().isoformat()
    if row["status"] == LEGACY_ACK:
        row["status"], row["receipt_date"] = "applied", row["receipt_date"] or row["date_applied"]
    row["status"] = row["status"] or "applied"
    row["status_date"] = row["status_date"] or row["date_applied"]
    row["furthest_status"] = furthest(row["furthest_status"], row["status"])
    if row["status"] == "applied":
        off = weekend(c)
        d0 = dt.date.fromisoformat(row["date_applied"])
        f1 = add_working_days(d0, 5, off)
        row["followup_1_due"] = row["followup_1_due"] or f1.isoformat()
        row["followup_2_due"] = row["followup_2_due"] or add_working_days(f1, 7, off).isoformat()
    backup(p, "add")
    rows.append(row)
    write(p, rows)
    for a in find_attempt(c, row):
        close_attempt(c, a, "recorded in tracker")
    print(f"added row {len(rows)}: {row['company']} | {row['role_title']} | {row['status']}")


def matches(row, cond):
    for k, v in cond.items():
        if k == "job_url":
            if canonical_url(row.get(k)) != canonical_url(v):
                return False
        elif norm(row.get(k, "")) != norm(v):
            return False
    return True


def select_one(rows, match):
    cond = dict(kv.split("=", 1) for kv in match.split(";") if kv)
    hits = [r for r in rows if matches(r, cond)]
    if len(hits) != 1:
        sys.exit(f"--match must select exactly one row; it selected {len(hits)}"
                 + (". Add application_id=... or job_url=... to tell them apart." if hits else ""))
    return hits[0]


def cmd_update(c, match, extra):
    p = candidate_paths(c)["tracker"]
    rows = read(p)
    row = select_one(rows, match)
    changes = parse_fields(extra)
    today = dt.date.today().isoformat()
    if changes.get("status") == LEGACY_ACK:
        # An automated receipt is evidence of submission, not a reply.
        del changes["status"]
        changes["receipt_date"] = changes.get("receipt_date") or changes.pop("status_date", "") or today
        print("recorded as an automated receipt (receipt_date). Status stays "
              f"{row['status']!r}: follow-ups still apply and it is not counted as a reply. "
              "If a person actually replied, use --status recruiter-replied.")
    if "notes" in changes and row["notes"]:
        changes["notes"] = row["notes"] + " | " + changes["notes"]
    if "furthest_status" in changes and changes["furthest_status"] not in STAGES:
        sys.exit(f"--furthest_status must be one of: {', '.join(STAGES)}")
    if "status" in changes or "furthest_status" in changes:
        if "status" in changes:
            changes.setdefault("status_date", today)
        # Never lowers the stage; a manual --furthest_status can raise it (e.g. for old rows).
        changes["furthest_status"] = furthest(reached(row), changes.get("status", ""),
                                              changes.get("furthest_status", ""))
    backup(p, "update")
    row.update(changes)
    write(p, rows)
    print("updated:", {k: v for k, v in changes.items()})


def cmd_classify(c, match, as_what):
    """Settle a legacy 'acknowledged' from the evidence: a receipt or a reply."""
    p = candidate_paths(c)["tracker"]
    rows = read(p)
    row = select_one(rows, match)
    if reached(row) != LEGACY_ACK:
        sys.exit(f"nothing to classify: furthest stage is {reached(row)!r}, not {LEGACY_ACK!r}")
    backup(p, "classify")
    if as_what == "receipt":
        row["receipt_date"] = row["receipt_date"] or row["status_date"] or row["date_applied"]
        if row["status"] == LEGACY_ACK:
            row["status"] = "applied"
        row["furthest_status"] = furthest(row["status"], "applied")
    else:
        if row["status"] == LEGACY_ACK:
            row["status"] = "recruiter-replied"
        row["furthest_status"] = furthest(row["status"], "recruiter-replied")
    write(p, rows)
    print(f"classified as {as_what}: {describe(row)} (furthest: {row['furthest_status']})")


def cmd_due(c, today):
    rows = read(candidate_paths(c)["tracker"])
    today = dt.date.fromisoformat(today) if today else dt.date.today()
    unresolved_banner(c)
    due1, due2, silent = [], [], []
    for r in rows:
        if r["status"] != "applied":    # a receipt keeps a row 'applied', so it stays here
            continue
        if r["followup_1_due"] and not r["followup_1_sent"] and dt.date.fromisoformat(r["followup_1_due"]) <= today:
            due1.append(r)
        elif r["followup_2_due"] and r["followup_1_sent"] and not r["followup_2_sent"] \
                and dt.date.fromisoformat(r["followup_2_due"]) <= today:
            due2.append(r)
        if r["date_applied"] and (today - dt.date.fromisoformat(r["date_applied"])).days >= 21:
            silent.append(r)
    legacy = [r for r in rows if r["status"] == LEGACY_ACK]
    groups = [("FOLLOW-UP 1 DUE", due1), ("FOLLOW-UP 2 DUE", due2), ("MARK SILENT (21+ days)", silent)]
    if legacy:
        groups.append(("CLASSIFY FIRST (old 'acknowledged': receipt or reply? tracker.py classify)", legacy))
    for label, group in groups:
        print(f"\n{label}: {len(group)}")
        for r in group:
            contact = r["hr_contact_name"] or "no named contact"
            receipt = f" | receipt {r['receipt_date']}" if r.get("receipt_date") else ""
            print(f"  {r['date_applied']}  {r['company']} | {r['role_title']} | {contact} | {r['apply_channel']}{receipt}")


def cmd_stats(c):
    rows = read(candidate_paths(c)["tracker"])
    unresolved_banner(c)
    applied = [r for r in rows if r["status"] not in ("queued", "withdrawn", "")]
    n = len(applied)
    print(f"rows: {len(rows)}  submitted: {n}")
    print("by status:", dict(Counter(r["status"] for r in rows)))
    if not n:
        return
    replied = lambda rs: sum(reached(r) in REPLIED for r in rs)  # noqa: E731
    rate = lambda rs: f"{replied(rs)}/{len(rs)} = {100 * replied(rs) / len(rs):.1f}%"  # noqa: E731
    print("reply rate overall:", rate(applied))
    receipts = [r for r in applied if r.get("receipt_date")]
    if receipts:
        print(f"automated receipts: {len(receipts)} (evidence of submission, not counted as replies)")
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
    legacy = [r for r in applied if reached(r) == LEGACY_ACK]
    if legacy:
        print(f"WARNING: {len(legacy)} row(s) reached only an old 'acknowledged' whose provenance is unknown "
              "(an automated receipt or a person?). They count as 0 replies until classified from the "
              f"evidence: python tools/tracker.py classify {c} --match \"company=X;role_title=Y\" --as receipt|reply")
    unknown = unknown_history(rows)
    if unknown:
        print(f"WARNING: {len(unknown)} row(s) are {'/'.join(CLOSED)} with no furthest_status, so any "
              "earlier reply, screening or interview isn't counted (rows from before this column existed). "
              f"Run: python tools/tracker.py backfill {c}   or set one by hand: "
              f"python tools/tracker.py update {c} --match \"company=X;role_title=Y\" --furthest_status interview")
    if n >= 100 and replied(applied) / n < 0.02:
        print("HONEST-MATH TEST FAILED: under 2% replies after 100+ applications. Fix the positioning, not the volume.")


def unknown_history(rows):
    """Closed rows whose furthest stage was never recorded."""
    return [r for r in rows if r["status"] in CLOSED and not r.get("furthest_status")]


def cmd_backfill(c):
    """Fill an empty furthest_status from the backups tracker.py writes before
    every change. A backup row counts for a tracker row only when it is the same
    application (same requisition ID or canonical job URL), or, for old rows
    without either, when company + title points at exactly one tracker row."""
    p = candidate_paths(c)["tracker"]
    rows = read(p)
    backups = sorted(p.parent.glob("tracker.csv.bak*"))
    seen = defaultdict(set)            # index of tracker row -> statuses in its history
    ambiguous = defaultdict(set)       # index -> backup files that matched more than one row
    for b in backups:
        try:
            old_rows = read(b)
        except (csv.Error, UnicodeDecodeError) as e:
            print(f"skipped unreadable backup {b.name}: {e}")
            continue
        for old in old_rows:
            stages = {x for x in (old.get("status"), old.get("furthest_status")) if x}
            same = [i for i, r in enumerate(rows) if relation(old, r) == "same"]
            if same:
                for i in same:
                    seen[i].update(stages)
                continue
            amb = [i for i, r in enumerate(rows) if relation(old, r) == "ambiguous"]
            if len(amb) == 1:
                seen[amb[0]].update(stages)
            elif len(amb) > 1:
                for i in amb:
                    ambiguous[i].add(b.name)
    needed = {i for i, r in enumerate(rows) if not r.get("furthest_status")}
    changed = []
    for i, r in enumerate(rows):
        if i not in needed:
            continue
        best = furthest(r["status"], *seen.get(i, ()))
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
    unsure = sorted(i for i in ambiguous if i in needed and not seen.get(i))
    if unsure:
        print(f"\nRECOVERY SUMMARY: {len(unsure)} row(s) left unchanged by ambiguous history: a backup row "
              "with this company and title has no requisition ID or URL that says which application it "
              "was. Check them and set the stage by hand (update --match \"...;application_id=...\" "
              "--furthest_status <stage>):")
        for i in unsure:
            print(f"  {describe(rows[i], i)}  (in {', '.join(sorted(ambiguous[i]))})")
    left = unknown_history(rows)
    if left:
        print(f"{len(left)} closed row(s) still have no history in any backup. If one of them got a "
              "reply or interview, set it by hand: tracker.py update ... --furthest_status <stage>")
        for r in left:
            print(f"  {r['company']} | {r['role_title']} ({r['status']})")


COMMANDS = ["reserve", "submitting", "release", "attempts", "add", "update", "classify",
            "due", "stats", "seen", "backup", "backfill"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=COMMANDS)
    ap.add_argument("candidate_dir")
    ap.add_argument("--match")
    ap.add_argument("--today")
    ap.add_argument("--label", default="")
    ap.add_argument("--run", default="", help="reserve: the run that holds the reservation")
    ap.add_argument("--reason", default="", help="release: what was checked")
    ap.add_argument("--verified-not-submitted", action="store_true")
    ap.add_argument("--distinct-requisition", action="store_true",
                    help="add/reserve: checked that this is a different requisition with the same title")
    ap.add_argument("--as", dest="as_what", choices=["receipt", "reply"])
    ap.add_argument("--token", default="", help="reserve (resume) / submitting: the reservation token")
    a, extra = ap.parse_known_args()
    c = a.candidate_dir
    if a.command in ("update", "classify") and not a.match:
        sys.exit("--match is required")
    if a.command == "reserve":
        cmd_reserve(c, extra, a.distinct_requisition, a.run, a.token)
    elif a.command == "submitting":
        cmd_submitting(c, extra, a.token)
    elif a.command == "attempts":
        cmd_attempts(c)
    elif a.command == "due":
        cmd_due(c, a.today)
    elif a.command == "stats":
        cmd_stats(c)
    elif a.command == "seen":
        cmd_seen(c, extra)
    else:
        # Every other command changes the tracker or an attempt: one writer at a time,
        # so a row written by one run can't be lost to another run's read-modify-write.
        with tracker_lock(c):
            if a.command == "release":
                cmd_release(c, extra, a.reason, a.verified_not_submitted)
            elif a.command == "add":
                cmd_add(c, extra, a.distinct_requisition)
            elif a.command == "update":
                cmd_update(c, a.match, extra)
            elif a.command == "classify":
                if not a.as_what:
                    sys.exit("--as receipt|reply is required")
                cmd_classify(c, a.match, a.as_what)
            elif a.command == "backfill":
                cmd_backfill(c)
            else:
                print("backup:", backup(candidate_paths(c)["tracker"], a.label))

if __name__ == "__main__":
    main()
