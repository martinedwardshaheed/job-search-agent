"""The guardrail check at the action boundary. One check, for Claude Code and Codex.

Run it IMMEDIATELY BEFORE every action another person or system can see (a field
write, an upload, a submit, a message, an email, a connection request, a profile
edit), and, in approve_every_action mode, before every logged-in read (inbox,
LinkedIn or job-board search). Describe the action in a small JSON file:

  {
    "id": "2026-12-14-fabrikam-apply",        # stable name for this action
    "kind": "submit",                          # see KINDS below
    "channel": "portal",                       # portal | email | linkedin | board | web
    "via": "browser",                          # browser | connector | mcp (the provider)
    "account": "",                             # which of the candidate's accounts / mailboxes
    "logged_in": true,                         # reads: is this a logged-in site?
    "target": "https://careers.example.com/job/123/apply",
    "query": "",                               # searches / inbox reads: the exact query
    "recipient": "",                           # person / address it goes to, if any
    "content": "",                             # exact message text, if any
    "answers": {"Notice period": "Immediate"}, # exact form answers, if any
    "attachments": ["candidate/cv/out/X.pdf"], # exact files, if any (hashed)
    "application": {                           # field writes, uploads, submits (and emailed
      "company": "Fabrikam",                   #   applications, "phases": ["submit"])
      "role_title": "PMO Analyst",
      "job_url": "https://careers.example.com/job/123",
      "application_id": "",
      "fit_report": "cv/fit/fabrikam_pmo.yaml",
      "cv": "cv/out/X.pdf"
    },
    "reservation_token": "<from tracker.py reserve>",
    "summary": "Apply to Fabrikam, PMO Analyst"
  }

Fit clearance (issue #19). An application write is BLOCKed, whatever was approved,
unless `fit_report.py current` would say FITS for the report in `application` (report,
saved posting, profile, variant and CV unchanged, posting not ambiguous), the report is
for the same company, job URL and requisition ID, `application.cv` is the CV it cleared
and is among the attachments of every application write but a field write (the
submit, an upload, an emailed application), and the `reservation_token`, if given, is
a live reservation for the same requisition.

Paths in an action name one file each: absolute, or relative to the candidate folder
(cv/out/X.pdf) or to the working directory (candidate/cv/out/X.pdf from the repo). A
relative path that names two different files is refused. The bytes hashed for an
approval are the file the fit check cleared.

  python tools/policy.py check   <candidate_dir> --action a.json [--dry-run] [--today YYYY-MM-DD] [--consume]
  python tools/policy.py approve <candidate_dir> --action a.json --fingerprint <from check>
                                         (ONLY after the candidate approved it in chat)
  python tools/policy.py halt    <candidate_dir> --reason "LinkedIn restriction warning"
  python tools/policy.py show    <candidate_dir> --action a.json   (what would be checked, and the fingerprint)

`check` prints one verdict and exits with:
  0  ALLOW  go ahead (no approval needed, or the candidate approved this exact payload today)
  10 ASK    stop and show the candidate exactly this payload; run `approve` only on their yes.
            ASK also prints a short fingerprint of the payload.
  20 BLOCK  never do it now (dry-run, manual mode, a pause, a halt, candidate sends email
            themselves, ...). Prepare a draft / fill sheet instead.

An approval is bound to a fingerprint of the action's id and kind, the phase(s),
channel, provider (via), account, target, query, recipient, content, answers and
the bytes of every attachment, and the application block. Change any of them and the approval no
longer matches: `check` says what changed and asks again. Approvals expire at the
end of the day they were given. `--consume` (use it on the final submit/send)
marks the approval used so it can't be replayed.

`approve` is run by the agent, so nothing inside this script can prove that the
candidate said yes. That proof is the tool's permission prompt: `approve` must run as
its own command (never chained with `&&`, `;` or a pipe), and must never be on an allow
list (no `policy.py approve`, `policy.py:*` or `policy.py *` rule in Claude Code, and
no auto-approved rule for it in Codex). So the candidate sees and confirms every
`approve`.

Inside Codex, `approve` always refuses (BLOCK, nothing recorded). Saved project
trust and a rule file cannot prove that the current session loaded the rule or
that this invocation matched it. The candidate runs the printed `approve` command
in their own terminal outside Codex; the agent then rechecks the pending action.
Never clear Codex environment markers or wrap the command to bypass this refusal.
Outside Codex (Claude Code, or the candidate's own terminal) this check does not
apply. It requires `--fingerprint <value>`, the short fingerprint `check` printed
with ASK, and refuses a mismatch: the prompt shows which payload is being approved, and
an action file changed after the candidate saw it is not approved by accident.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import shlex
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import candidate_paths, file_lock, load_yaml, norm  # noqa: E402
import fit_report  # noqa: E402
import tracker  # noqa: E402

ALLOW, ASK, BLOCK = "ALLOW", "ASK", "BLOCK"
EXIT = {ALLOW: 0, ASK: 10, BLOCK: 20}

# kind -> (guardrail phases it belongs to, is it a write?)
KINDS = {
    "search": ([], False),           # job sweeps, LinkedIn/board searches
    "read": ([], False),             # reading a page
    "inbox_read": ([], False),       # reading the candidate's mail (always logged in)
    "shortlist": (["shortlist"], False),
    "documents": (["documents"], False),
    "field_write": (["submit"], True),   # typing into an employer form (may autosave)
    "upload": (["submit"], True),        # attaching a file to an employer form
    "submit": (["submit"], True),
    "connect": (["outreach_connect"], True),
    "message": (["outreach_message"], True),
    "email": (["email_send"], True),
    "follow_up": (["follow_up"], True),
    "profile_edit": (["profile_edit"], True),
}
# The channel a message goes out on adds that channel's own gate.
CHANNEL_PHASES = {"email": "email_send", "linkedin": "outreach_message"}
MESSAGE_KINDS = {"message", "email", "follow_up"}
# Everything an approval is bound to. Two actions that differ in any of these are
# different actions, even at the same URL (a read is not a search; another query,
# account or provider is another action).
BOUND = ("id", "kind", "phases", "channel", "via", "account", "logged_in", "target", "query",
         "recipient", "content", "answers", "attachments", "application")
# The application fields an approval and the fit clearance are bound to.
APPLICATION = ("company", "role_title", "job_url", "application_id", "fit_report", "cv")


class PolicyError(Exception):
    pass


def phases_for(action):
    kind = action.get("kind")
    if kind not in KINDS:
        raise PolicyError(f"unknown kind {kind!r}. Kinds: {', '.join(KINDS)}")
    phases = list(KINDS[kind][0])
    if kind in MESSAGE_KINDS:
        channel = action.get("channel") or ""
        ch = "email_send" if kind == "email" or channel == "email" else CHANNEL_PHASES.get(channel)
        if ch and ch not in phases:
            phases.append(ch)
    for p in action.get("phases") or []:
        if p not in phases:
            phases.append(p)
    return phases


def is_write(action):
    return KINDS[action["kind"]][1]


def action_file(path, root, what="attachment"):
    """The one file an action path names. Every path in an action (attachments,
    application.cv, application.fit_report) is resolved here, so the bytes that are
    hashed are the file that is cleared. Absolute: that file. Relative: against the
    candidate folder (cv/out/X.pdf) or the working directory (candidate/cv/out/X.pdf
    from the repository). If both exist and are different files, it is refused."""
    p = Path(path)
    if p.is_absolute():
        hits = [p] if p.is_file() else []
    else:
        hits = [q.resolve() for q in (Path(root) / p, Path.cwd() / p) if q.is_file()]
    if not hits:
        raise PolicyError(f"{what} not found: {path}")
    if any(h.resolve() != hits[0].resolve() for h in hits[1:]):
        raise PolicyError(f"ambiguous {what} path {path}: it names {hits[0]} in the candidate folder and "
                          f"{hits[1]} in the working directory. Use a path inside the candidate folder "
                          "(cv/out/...) or an absolute path.")
    return hits[0].resolve()


def file_digest(path, root):
    return hashlib.sha256(action_file(path, root).read_bytes()).hexdigest()


def payload(action, root):
    """The parts an approval is bound to (BOUND)."""
    return {
        "id": str(action.get("id") or ""),
        "kind": action["kind"],
        "phases": sorted(phases_for(action)),
        "channel": (action.get("channel") or "").strip().lower(),
        "via": (action.get("via") or "browser").strip().lower(),
        "account": (action.get("account") or "").strip().lower(),
        "logged_in": bool(action.get("logged_in")) or action["kind"] == "inbox_read",
        "target": action.get("target") or "",
        "query": action.get("query") or "",
        "recipient": (action.get("recipient") or "").strip().lower(),
        "content": action.get("content") or "",
        "answers": action.get("answers") or {},
        "attachments": sorted([str(a), file_digest(a, root)] for a in action.get("attachments") or []),
        **({"application": {k: str(app.get(k) or "") for k in APPLICATION}}
           if isinstance(app := action.get("application"), dict) else {}),
    }


def applies(action):
    """Field writes, uploads and submits on an application, and anything declaring the
    submit phase (an emailed application) or carrying an `application` block."""
    return "submit" in phases_for(action) or "application" in action


def fit_clearance(root, action):
    """None when this application write is cleared; otherwise why it is blocked.

    Clearance is a FITS result from `fit_report.py check` that is still current
    (report, saved posting, profile, variant and CV unchanged; the posting still
    resolves to one copy), for the same requisition as the action, the same CV the
    action attaches, and the same requisition as its reservation."""
    app = action.get("application")
    if not isinstance(app, dict) or not str(app.get("fit_report") or "").strip() or not str(app.get("cv") or "").strip():
        return ("no fit clearance: an application action needs \"application\": {company, role_title, "
                "job_url, application_id, fit_report, cv}, naming the checked fit report and the CV it cleared.")
    fit_dir = (Path(root) / "cv" / "fit").resolve()
    try:
        report = action_file(app["fit_report"], root, "fit report")
    except PolicyError as e:
        return f"no fit clearance: {e}."
    if report.parent != fit_dir or report.suffix not in (".yaml", ".yml"):
        return f"no fit clearance: the fit report must be a .yaml file in {fit_dir}, not {app['fit_report']}."
    state, message, rep = fit_report.current(root, report)
    if state != fit_report.FITS:
        why = {fit_report.REVISE: "revise the CV, rebuild it and check again",
               fit_report.ASK: "the candidate must answer the open question first, then check again",
               fit_report.NO: "the candidate does not meet a mandatory requirement: do not apply",
               }.get(state, "check the fit report again before applying")
        return f"fit check is not a current FITS ({message.splitlines()[0]}): {why}."
    if not isinstance(rep, dict):
        return "fit check unreadable: check the fit report again before applying."
    for field, same in (("company", lambda a, b: norm(a) == norm(b)),
                        ("job_url", lambda a, b: tracker.canonical_url(a) == tracker.canonical_url(b)),
                        ("application_id", lambda a, b: norm(a) == norm(b))):
        a_val, r_val = str(app.get(field) or ""), str(rep.get(field) or "")
        if not same(a_val, r_val):
            return (f"wrong requisition: the action's {field} is {a_val or '(none)'!r} but the cleared fit "
                    f"report is for {r_val or '(none)'!r}. Use the fit report for this requisition.")
    cleared_cv = (Path(root) / rep["cv"]).resolve()      # where fit_report.py checked it
    try:
        if action_file(app["cv"], root, "application CV") != cleared_cv:
            return f"wrong CV: the fit check cleared {rep['cv']}, not {app['cv']}."
        attached = {action_file(a, root) for a in action.get("attachments") or []}
    except PolicyError as e:
        return f"wrong CV: {e}."
    # Every application write but typing into a field sends files: the final submit,
    # an upload, an emailed application. The cleared CV must be among them.
    if action.get("kind") != "field_write" or action.get("attachments"):
        if cleared_cv not in attached:
            return (f"wrong CV: the cleared CV {rep['cv']} is not among the attachments "
                    f"({', '.join(map(str, action.get('attachments') or [])) or 'none'}).")
    token = str(action.get("reservation_token") or "").strip()
    if token:
        mine = [x for x in tracker.live_attempts(root) if x.get("token") == token]
        if not mine:
            return "reservation not found: no live reservation has this reservation_token. Reserve again."
        row = {k: str(app.get(k) or "") for k in ("company", "role_title", "job_url", "application_id")}
        if tracker.relation(row, mine[0]) != "same":
            return (f"wrong requisition: the reservation is for {tracker.describe(mine[0])}, "
                    f"not this application.")
    return None


def fingerprint(bound):
    return hashlib.sha256(json.dumps(bound, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


SHORT_FP = 12


def short_fp(fp):
    """The fingerprint as shown to the candidate and passed to `approve --fingerprint`."""
    return fp[:SHORT_FP]


def fingerprint_matches(given, fp):
    given = (given or "").strip().lower()
    return len(given) in (SHORT_FP, len(fp)) and fp.startswith(given)


def in_pause(guardrails, today):
    for p in guardrails.get("pauses") or []:
        try:
            start = dt.date.fromisoformat(str(p.get("from")))
            end = dt.date.fromisoformat(str(p.get("to")))
        except (TypeError, ValueError):
            continue
        if start <= today <= end:
            return p
    return None


def halted(root, today):
    f = Path(root) / "state" / f"halt-{today.isoformat()}.txt"
    return f.read_text(encoding="utf-8").strip() if f.exists() else None


# ---- Codex approvals must be recorded from the candidate's own terminal.
CODEX_ENV = ("CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "CODEX_THREAD_ID")


def under_codex(env=None):
    env = os.environ if env is None else env
    return any(env.get(k) for k in CODEX_ENV)


def codex_confirmation_problem(env=None):
    """Local files cannot attest the active session's rules or a user confirmation."""
    if not under_codex(env):
        return None
    return "the active Codex session's prompt rules and confirmation cannot be verified"


def approval_command(root, action, fp):
    """A standalone command for PowerShell (Windows) or a POSIX terminal."""
    def quote(value):
        value = str(value)
        return "'" + value.replace("'", "''") + "'" if os.name == "nt" else shlex.quote(value)

    return (f"python {quote(Path(__file__).resolve())} approve {quote(Path(root).resolve())} "
            f"--action {quote(Path(action).resolve())} --fingerprint {fp}")


def ledger_path(root):
    return Path(root) / "state" / "approvals.jsonl"


def load_ledger(root):
    p = ledger_path(root)
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def save_ledger(root, entries):
    p = ledger_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    tmp.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries), encoding="utf-8")
    os.replace(tmp, p)


def rules(root):
    paths = candidate_paths(root)
    # No guardrails file (not onboarded, or deleted): the strictest setting.
    g = load_yaml(paths["guardrails"]) if paths["guardrails"].exists() else {"mode": "approve_every_action"}
    b_file = Path(root) / "browser.yaml"
    engine = (load_yaml(b_file).get("engine") if b_file.exists() else None) or "playwright-profile"
    return g, engine


def decide(root, action, today, dry_run=False):
    """Return (verdict, reasons, bound payload)."""
    g, engine = rules(root)
    kind = action.get("kind")
    phases = phases_for(action)
    write = is_write(action)
    channel = action.get("channel") or ""
    via = action.get("via") or "browser"
    logged_in = bool(action.get("logged_in")) or kind == "inbox_read"
    bound = payload(action, root)

    # ---- hard blocks: these produce ZERO outbound writes, whatever was approved
    if write:
        if dry_run:
            return BLOCK, ["dry-run: no outbound writes. Show what would happen instead."], bound
        if engine == "manual":
            return BLOCK, ["manual mode (browser.yaml): the agents never fill, submit or send. "
                           "Prepare a fill sheet / draft for the candidate."], bound
        p = in_pause(g, today)
        if p:
            return BLOCK, [f"pause {p.get('from')} to {p.get('to')} ({p.get('reason', '')}): "
                           "no outbound contact. Draft only."], bound
        h = halted(root, today)
        if h:
            return BLOCK, [f"writes halted for today: {h}"], bound
        if (kind == "email" or channel == "email") and (g.get("email") or {}).get("who_sends", "candidate") != "agent":
            return BLOCK, ["email.who_sends is 'candidate': draft the email; the candidate sends it."], bound
        if channel == "linkedin" and (g.get("linkedin") or {}).get("access") == "none":
            return BLOCK, ["linkedin.access is 'none': drafts only."], bound
        if applies(action):
            problem = fit_clearance(root, action)
            if problem:
                return BLOCK, [problem], bound
    elif logged_in and engine == "manual" and via == "browser":
        return BLOCK, ["manual mode: no logged-in browsing. Use public pages, a connector, "
                       "or ask the candidate to paste it."], bound

    # ---- does it need the candidate's approval?
    mode = g.get("mode", "approve_each_phase")
    approvals = g.get("approvals") or {}
    need = []
    if mode == "approve_every_action":
        if write or logged_in or phases:
            need.append(f"mode approve_every_action ({kind}{', logged in' if logged_in and not write else ''})")
    elif mode in ("approve_each_phase", "autopilot"):
        for ph in phases:
            if approvals.get(ph, True) is not False:     # missing -> ask
                need.append(f"approvals.{ph}" + (": true" if ph in approvals else " is not set (defaults to ask)"))
    else:
        need.append(f"unknown mode {mode!r} (defaults to ask)")

    if not need:
        return ALLOW, ["no approval required for " + (", ".join(phases) or kind)], bound

    fp = fingerprint(bound)
    today_s = today.isoformat()
    ledger = load_ledger(root)
    for e in ledger:
        if e.get("fingerprint") == fp and e.get("date") == today_s and not e.get("used"):
            return ALLOW, [f"approved by the candidate today ({e.get('approved_at', '')}) for this exact payload"], bound
    reasons = ["needs approval: " + "; ".join(need)]
    prior = [e for e in ledger if e.get("id") and e.get("id") == action.get("id")]
    if prior:
        last = prior[-1]
        if last.get("date") != today_s:
            reasons.append(f"the earlier approval was for {last.get('date')}; approvals don't carry over to another day")
        elif last.get("used"):
            reasons.append("the earlier approval was already used")
        else:
            changed = [k for k in BOUND if last.get("payload", {}).get(k) != bound.get(k)]
            reasons.append("CHANGED since the candidate approved it: " + ", ".join(changed)
                           + ". Show the new payload and ask again.")
    return ASK, reasons, bound


def load_action(path):
    try:
        a = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise PolicyError(f"can't read action file {path}: {e}")
    if not isinstance(a, dict) or "kind" not in a:
        raise PolicyError("the action file must be a JSON object with at least 'kind'")
    return a


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["check", "approve", "halt", "show"])
    ap.add_argument("candidate_dir")
    ap.add_argument("--action")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--consume", action="store_true", help="mark a matching approval as used (final submit/send)")
    ap.add_argument("--today")
    ap.add_argument("--reason", default="")
    ap.add_argument("--fingerprint", help="approve: the fingerprint `check` printed with ASK")
    a = ap.parse_args()
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    root = a.candidate_dir

    if a.command == "halt":
        f = Path(root) / "state" / f"halt-{today.isoformat()}.txt"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(a.reason or "platform checkpoint", encoding="utf-8")
        print(f"writes halted for {today.isoformat()}: {a.reason}")
        return
    if not a.action:
        sys.exit("--action is required")
    try:
        action = load_action(a.action)
        if a.command == "show":
            bound = payload(action, root)
            fp = fingerprint(bound)
            print(json.dumps({"payload": bound, "fingerprint": fp, "short_fingerprint": short_fp(fp)},
                             indent=2, ensure_ascii=False))
            return
        # The ledger is read, checked and written under ONE cross-process lock, so an
        # approval can be consumed only once: of N simultaneous `check --consume`
        # calls, exactly one gets ALLOW and the rest see it used and get ASK.
        with file_lock(ledger_path(root).with_name(".approvals.lock"), what="The approvals ledger"):
            if a.command == "approve":
                bound = payload(action, root)
                fp = fingerprint(bound)
                problem = codex_confirmation_problem()
                if problem:
                    raise PolicyError(
                        f"Codex can't guarantee the candidate confirmed this: {problem}. Nothing recorded; "
                        f"the action stays pending. The candidate approves it in their own terminal, "
                        f"outside Codex: {approval_command(root, a.action, short_fp(fp))}")
                if not a.fingerprint:
                    raise PolicyError("approve needs --fingerprint <value>: the fingerprint `check` printed "
                                      "with ASK for the payload the candidate saw")
                if not fingerprint_matches(a.fingerprint, fp):
                    raise PolicyError(f"fingerprint mismatch: the action file now has fingerprint {short_fp(fp)}, "
                                      f"not {a.fingerprint.strip()}. It changed after the candidate saw it (or the "
                                      "wrong file was given). Nothing recorded: run check again and show the "
                                      "candidate the current payload.")
                ledger = load_ledger(root)
                ledger.append({"id": action.get("id", ""), "summary": action.get("summary", ""),
                               "date": today.isoformat(),
                               "approved_at": dt.datetime.now().isoformat(timespec="seconds"),
                               "fingerprint": fp, "payload": bound, "used": False})
                save_ledger(root, ledger)
                print(f"recorded approval for {action.get('id') or action.get('summary') or action['kind']} "
                      f"[{short_fp(fp)}] (valid today, {today.isoformat()}, for this exact payload)")
                return
            verdict, reasons, bound = decide(root, action, today, a.dry_run)
            if os.environ.get("JSA_TEST_RACE_DELAY"):      # tests only: widen the check->consume window
                time.sleep(float(os.environ["JSA_TEST_RACE_DELAY"]))
            if verdict == ALLOW and a.consume:
                fp = fingerprint(bound)
                ledger = load_ledger(root)
                for e in ledger:
                    if e.get("fingerprint") == fp and e.get("date") == today.isoformat() and not e.get("used"):
                        e["used"] = True
                        e["used_at"] = dt.datetime.now().isoformat(timespec="seconds")
                        save_ledger(root, ledger)
                        break
    except PolicyError as e:
        print(f"BLOCK: {e}")
        sys.exit(EXIT[BLOCK])
    print(f"{verdict}: {action.get('summary') or action.get('id') or action['kind']}")
    for r in reasons:
        print("  -", r)
    if verdict == ASK:
        fp = short_fp(fingerprint(bound))
        print(f"fingerprint: {fp}")
        problem = codex_confirmation_problem()
        if problem:
            print(f"  Codex cannot record approvals: {problem}.")
            print("  Show the candidate this payload and ask THEM to run, in their own terminal outside Codex:")
        else:
            print("  Show the candidate this payload. Only on their yes, run as its own command "
                  "(never chained, never allow-listed):")
        print(f"  {approval_command(root, a.action, fp)}")
    sys.exit(EXIT[verdict])

if __name__ == "__main__":
    main()
