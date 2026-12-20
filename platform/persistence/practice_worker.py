"""The Desk practice bridge: the existing policy and tracker tools, on a fictional workspace.

    python platform/persistence/practice_worker.py <workspace>/candidate   < request.json

Only the Desk host runs this, with a request on stdin, for a workspace it created
itself under its own data folder. It prints {"ok": true, "result": ...} or
{"ok": false, "error": CODE} and never prints answers, CV text, paths or secrets.

What it accepts:
  - Workspaces only: <data>/practice/desk-practice-<random>/candidate, holding the
    .desk-fixture marker that `setup` wrote. That is a FIXTURE RESTRICTION so this
    bridge can never touch a real candidate folder. It is not evidence of consent.
  - Consent: `approve` records a ledger entry only with the host's per-session
    secret. `setup` stores just its SHA-256, so the secret exists only in the
    host's memory and on this process's stdin. The host calls `approve` only after
    the person pressed Approve in the Desk window for the exact payload and full
    fingerprint shown there (see platform/desktop/src/practice.ts). No runtime,
    model or IPC caller can reach this file with that secret.
  - Real candidates keep the terminal approval of tools/policy.py. This bridge
    never removes CODEX_* markers and never runs `policy.py approve`.

Decisions are always tools/policy.py decide(): BLOCK stops regardless of any Desk
approval; a changed payload, attachment, account, target or day needs a fresh yes;
a used approval is never revived. Tracker changes are tools/tracker.py commands.
"""
import datetime as dt
import hashlib
import hmac
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))
import policy  # noqa: E402
from common import file_lock, load_yaml  # noqa: E402

MARKER = ".desk-fixture"
SESSION = ".desk-session"
FIT = "cv/fit/example_fit.yaml"
POSTING = REPO / "examples" / "sample-postings" / "fabrikam_pmo_analyst.txt"
MODES = ("approve_each_phase", "approve_every_action", "autopilot")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
REQUISITION = ("company", "role_title", "job_url", "application_id")


class Refused(Exception):
    """A refusal with a short code for the host."""


def tool(name, *args):
    r = subprocess.run([sys.executable, str(REPO / "tools" / name), *map(str, args)], cwd=REPO,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    return r.returncode, r.stdout + r.stderr


def digest(secret):
    if not isinstance(secret, str) or not HEX64.match(secret):
        raise Refused("SESSION_DENIED")
    return hashlib.sha256(bytes.fromhex(secret)).hexdigest()


def checked(root):
    """A workspace this bridge set up, and nothing else (fixture restriction only)."""
    root = Path(root).resolve()
    if root.name != "candidate" or not root.parent.name.startswith("desk-practice-") \
            or not (root / MARKER).is_file() or not (root / SESSION).is_file():
        raise Refused("FIXTURE_ONLY")
    return root


def session_ok(root, secret):
    if not hmac.compare_digest((root / SESSION).read_text(encoding="utf-8").strip(), digest(secret)):
        raise Refused("SESSION_DENIED")


def ledger_lock(root):
    return file_lock(policy.ledger_path(root).with_name(".approvals.lock"), what="Desk practice approvals")


def application_of(root):
    fit = load_yaml(root / FIT)
    return {"company": fit["company"], "role_title": fit["role_title"], "job_url": fit["job_url"],
            "application_id": str(fit.get("application_id") or ""), "fit_report": FIT, "cv": fit["cv"]}


def requisition(root):
    app = application_of(root)
    args = ["--company", app["company"], "--role_title", app["role_title"], "--job_url", app["job_url"]]
    return args + (["--application_id", app["application_id"]] if app["application_id"] else [])


def valid_action(root, action):
    """The host builds actions; this only refuses shapes the practice never uses."""
    if not isinstance(action, dict) or action.get("kind") not in ("field_write", "upload", "submit"):
        raise Refused("INVALID_ACTION")
    if action.get("application") != application_of(root):
        raise Refused("INVALID_ACTION")
    return action


# ---------------------------------------------------------------- setup
def setup(root, secret, mode):
    root = Path(root)
    if mode not in MODES:
        raise Refused("INVALID_MODE")
    if root.exists() or root.name != "candidate" or not root.parent.is_dir() \
            or not root.parent.name.startswith("desk-practice-") or any(root.parent.iterdir()):
        raise Refused("FIXTURE_ONLY")
    try:
        import docx  # noqa: F401
        import reportlab  # noqa: F401
        import yaml
    except ImportError:
        raise Refused("PRACTICE_PDF_UNAVAILABLE")
    shutil.copytree(REPO / "examples" / "sample-candidate", root)
    (root / MARKER).write_text("fictional practice workspace created by The Desk\n", encoding="utf-8")
    (root / SESSION).write_text(digest(secret) + "\n", encoding="utf-8")
    (root / "applications").mkdir()
    shutil.copyfile(REPO / "templates" / "tracker.template.csv", root / "applications" / "tracker.csv")
    shutil.copyfile(REPO / "templates" / "browser.template.yaml", root / "browser.yaml")
    g = yaml.safe_load((REPO / "templates" / "guardrails.template.yaml").read_text(encoding="utf-8"))
    g["mode"] = mode
    if mode == "autopilot":     # the practice autopilot profile: application writes need no yes
        g["approvals"]["submit"] = False
    (root / "guardrails.yaml").write_text(yaml.safe_dump(g, sort_keys=False), encoding="utf-8")

    app = application_of(root)
    code, out = tool("build_cv.py", root, root / "cv" / "variants" / "example_variant.yaml")
    m = re.search(r"wrote (.+?\.docx)", out)
    if code or not m:
        raise Refused("PRACTICE_CV_BUILD_FAILED")
    docx_path = Path(m.group(1).strip())
    pdf = docx_path.with_suffix(".pdf")
    if pdf.resolve() != (root / app["cv"]).resolve():
        raise Refused("PRACTICE_CV_PATH_MISMATCH")      # the fit report must clear this very file
    code, _ = tool("docx_to_pdf.py", docx_path, pdf)
    if code or not pdf.is_file() or not pdf.read_bytes().startswith(b"%PDF"):
        raise Refused("PRACTICE_PDF_UNAVAILABLE")
    code, _ = tool("postings.py", "save", root, "--company", app["company"], "--role_title", app["role_title"],
                   "--job_url", app["job_url"], "--file", POSTING)
    if code:
        raise Refused("PRACTICE_POSTING_FAILED")
    code, out = tool("fit_report.py", "check", root, root / FIT)
    if code or "VERDICT: FITS" not in out:
        raise Refused("PRACTICE_FIT_FAILED")
    ident = load_yaml(root / "profile.yaml")["identity"]
    answers = {"full_name": ident["full_name"], "email": ident["email"], "phone": ident["phone"],
               "q_notice": "1 month", "q_visa": "No",
               "q_why": "I am interested in coordinating PMO reporting and project governance."}
    return {"answers": answers, "application": app, "cvName": pdf.name, "mode": mode}


# ---------------------------------------------------------------- policy
def verdict(root, action):
    try:
        v, reasons, bound = policy.decide(root, action, dt.date.today())
    except policy.PolicyError:
        return policy.BLOCK, None
    return v, bound


def show(root, action):
    v, bound = verdict(root, action)
    if bound is None:
        return {"verdict": policy.BLOCK, "fingerprint": None, "payload": None}
    return {"verdict": v, "fingerprint": policy.fingerprint(bound), "payload": bound}


def approve(root, action, fingerprint, secret):
    session_ok(root, secret)
    with ledger_lock(root):
        v, bound = verdict(root, action)
        if bound is None or v == policy.BLOCK:
            raise Refused("POLICY_BLOCK")
        fp = policy.fingerprint(bound)
        if not isinstance(fingerprint, str) or not hmac.compare_digest(fingerprint, fp):
            raise Refused("STALE_PAYLOAD")
        ledger = policy.load_ledger(root)
        if any(e.get("fingerprint") == fp and e.get("used") for e in ledger):
            raise Refused("APPROVAL_USED")              # a used approval is never revived
        if v == policy.ALLOW:
            return {"recorded": False}
        ledger.append({"id": action.get("id", ""), "summary": action.get("summary", ""),
                       "date": dt.date.today().isoformat(),
                       "approved_at": dt.datetime.now().isoformat(timespec="seconds"),
                       "fingerprint": fp, "payload": bound, "used": False,
                       "approved_via": "desk_practice", "desk_session": digest(secret)[:16]})
        policy.save_ledger(root, ledger)
    return {"recorded": True}


def check(root, action, consume):
    """The check immediately before a write. ALLOW with consume marks the approval used."""
    with ledger_lock(root):
        v, bound = verdict(root, action)
        if bound is None:
            return {"verdict": policy.BLOCK, "fingerprint": None, "payload": None}
        fp = policy.fingerprint(bound)
        if v == policy.ALLOW and consume:
            ledger = policy.load_ledger(root)
            for e in ledger:
                if e.get("fingerprint") == fp and e.get("date") == dt.date.today().isoformat() and not e.get("used"):
                    e["used"] = True
                    e["used_at"] = dt.datetime.now().isoformat(timespec="seconds")
                    policy.save_ledger(root, ledger)
                    break
    return {"verdict": v, "fingerprint": fp, "payload": bound}


def revoke(root, secret):
    """Control changed hands: every unused approval of this session is withdrawn."""
    session_ok(root, secret)
    mine, n = digest(secret)[:16], 0
    with ledger_lock(root):
        ledger = policy.load_ledger(root)
        for e in ledger:
            if e.get("desk_session") == mine and not e.get("used"):
                e.update(used=True, revoked="control_handoff",
                         used_at=dt.datetime.now().isoformat(timespec="seconds"))
                n += 1
        if n:
            policy.save_ledger(root, ledger)
    return {"revoked": n}


# ---------------------------------------------------------------- tracker
def reserve(root, run):
    if not isinstance(run, str) or not re.match(r"^[A-Za-z0-9-]{1,64}$", run):
        raise Refused("INVALID_REQUEST")
    code, out = tool("tracker.py", "reserve", root, *requisition(root), "--run", run)
    m = re.search(r"^token: ([0-9a-f]+)$", out, re.M)
    if code == 0 and m:
        return {"token": m.group(1)}
    raise Refused("SUBMISSION_UNRESOLVED" if "UNRESOLVED" in out else
                  "ALREADY_APPLIED" if "ALREADY APPLIED" in out else "RESERVATION_REFUSED")


def submitting(root, token):
    code, out = tool("tracker.py", "submitting", root, *requisition(root), "--token", token)
    if code:
        raise Refused("SUBMISSION_UNRESOLVED" if "UNRESOLVED" in out else "SUBMITTING_REFUSED")
    return {"state": "submitting"}


RELEASE = {"final_mismatch": "final browser check did not match the approved payload; Submit was not clicked",
           "not_clicked": "control or policy stopped the run before the Submit click; Submit was not clicked",
           "log_no_submission": "practice portal log shows no submission for this attempt"}


def release(root, why, verified):
    if why not in RELEASE:
        raise Refused("INVALID_REQUEST")
    args = ["--verified-not-submitted"] if verified else []
    code, _ = tool("tracker.py", "release", root, *requisition(root), "--reason", RELEASE[why], *args)
    if code:
        raise Refused("RELEASE_REFUSED")
    return {"released": True}


def tracker_rows(root):
    import tracker
    app = application_of(root)
    row = {k: app[k] for k in REQUISITION}
    rows = tracker.read(Path(root) / "applications" / "tracker.csv")
    return [r for r in rows if tracker.relation(row, r) == "same"], tracker.find_attempt(root, row)


def record(root, reference, source):
    """Authoritative evidence of a submission -> one tracker row (tracker add is idempotent)."""
    if reference is not None and not re.match(r"^MOCK-[0-9]{4}$", str(reference)):
        raise Refused("INVALID_REQUEST")
    evidence = {"confirmation": f"practice portal confirmation page, reference {reference}",
                "log": "practice portal log shows the submission; no confirmation page was seen"}.get(source)
    if not evidence or (source == "confirmation") != (reference is not None):
        raise Refused("INVALID_REQUEST")
    code, _ = tool("tracker.py", "add", root, *requisition(root), "--status", "applied",
                   "--apply_channel", "portal", "--source_platform", "Desk practice portal",
                   "--evidence", evidence, "--notes", "fictional practice application")
    rows, attempts = tracker_rows(root)
    if code or len(rows) != 1 or attempts:
        raise Refused("TRACKER_RECORD_FAILED")
    return {"rows": 1}


def portal_submissions(root):
    """The practice portal's own log: the employer-side record of this rehearsal."""
    log = Path(root).parent / "ats.jsonl"
    if not log.is_file():
        return 0
    return sum(1 for line in log.read_text(encoding="utf-8").splitlines()
               if line.strip() and json.loads(line).get("event") == "submitted")


def reconcile(root):
    """Settle an unresolved attempt from the portal's record. Never submits anything."""
    rows, attempts = tracker_rows(root)
    if rows:
        return {"state": "recorded"}
    if not attempts:
        return {"state": "none"}
    if attempts[0].get("state") != "submitting":
        release(root, "not_clicked", False)
        return {"state": "released"}
    if portal_submissions(root):
        record(root, None, "log")
        return {"state": "submitted"}
    release(root, "log_no_submission", True)
    return {"state": "not_submitted"}


def status(root):
    rows, attempts = tracker_rows(root)
    return {"rows": len(rows), "attempts": [a.get("state") for a in attempts],
            "submissions": portal_submissions(root)}


# ---------------------------------------------------------------- entry point
def handle(root, req):
    op = req.get("op")
    if op == "setup":
        return setup(root, req.get("secret"), req.get("mode", "approve_each_phase"))
    root = checked(root)
    if op == "show":
        return show(root, valid_action(root, req.get("action")))
    if op == "approve":
        return approve(root, valid_action(root, req.get("action")), req.get("fingerprint"), req.get("secret"))
    if op == "check":
        return check(root, valid_action(root, req.get("action")), req.get("consume") is True)
    if op == "revoke":
        return revoke(root, req.get("secret"))
    if op == "reserve":
        session_ok(root, req.get("secret"))
        return reserve(root, req.get("run"))
    if op == "submitting":
        session_ok(root, req.get("secret"))
        token = req.get("token")
        if not isinstance(token, str) or not re.match(r"^[0-9a-f]{32}$", token):
            raise Refused("INVALID_REQUEST")
        return submitting(root, token)
    if op == "release":
        session_ok(root, req.get("secret"))
        return release(root, req.get("why"), req.get("verified") is True)
    if op == "record":
        session_ok(root, req.get("secret"))
        return record(root, req.get("reference"), "confirmation")
    if op == "reconcile":
        return reconcile(root)
    if op == "status":
        return status(root)
    raise Refused("INVALID_OPERATION")


def main():
    try:
        raw = sys.stdin.read(65537)
        if len(raw) > 65536:
            raise Refused("TOO_LARGE")
        result = handle(sys.argv[1], json.loads(raw))
        print(json.dumps({"ok": True, "result": result}))
    except Refused as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        sys.exit(1)
    except Exception:
        print(json.dumps({"ok": False, "error": "PRACTICE_WORKER_ERROR"}))
        sys.exit(1)


if __name__ == "__main__":
    main()
