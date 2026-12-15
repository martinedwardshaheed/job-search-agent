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
    "summary": "Apply to Fabrikam, PMO Analyst"
  }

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
the bytes of every attachment. Change any of them and the approval no
longer matches: `check` says what changed and asks again. Approvals expire at the
end of the day they were given. `--consume` (use it on the final submit/send)
marks the approval used so it can't be replayed.

`approve` is run by the agent, so nothing inside this script can prove that the
candidate said yes. That proof is the tool's permission prompt: `approve` must run as
its own command (never chained with `&&`, `;` or a pipe), and must never be on an allow
list (no `policy.py approve`, `policy.py:*` or `policy.py *` rule in Claude Code, and
no auto-approved rule for it in Codex). So the candidate sees and confirms every
`approve`.

In Codex the prompt comes from the project's rule .codex/rules/policy.rules, which
makes Codex ask before `approve` or `halt` whatever its approval setting. Codex loads
project rules only for a trusted project. So inside Codex, `approve` refuses (BLOCK,
nothing recorded, the action stays pending) unless that rule is in place and the
project is trusted: otherwise Codex may have run it without asking. The candidate can
then run the printed `approve` command in their own terminal. Outside Codex (Claude
Code, or the candidate's own terminal) this check does not apply. It requires `--fingerprint <value>`, the short fingerprint `check` printed
with ASK, and refuses a mismatch: the prompt shows which payload is being approved, and
an action file changed after the candidate saw it is not approved by accident.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import candidate_paths, file_lock, load_yaml  # noqa: E402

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
         "recipient", "content", "answers", "attachments")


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


def file_digest(path, root):
    p = Path(path)
    if not p.is_absolute() and not p.exists():
        p = Path(root) / path
    if not p.exists():
        raise PolicyError(f"attachment not found: {path}")
    return hashlib.sha256(p.read_bytes()).hexdigest()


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
    }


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


# ---- Codex: is the candidate's confirmation guaranteed before `approve` runs?
REPO_ROOT = Path(__file__).resolve().parents[1]
CODEX_RULES = REPO_ROOT / ".codex" / "rules" / "policy.rules"
CODEX_ENV = ("CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "CODEX_THREAD_ID")
RULE_MARKERS = ('"approve"', '"halt"', 'decision = "prompt"', '"tools/policy.py"')


def under_codex(env=None):
    env = os.environ if env is None else env
    return any(env.get(k) for k in CODEX_ENV)


def codex_trusted_projects(env=None):
    """Folders marked trusted in Codex's config.toml ([projects."<path>"] trust_level = "trusted")."""
    env = os.environ if env is None else env
    cfg = Path(env.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    try:
        text = cfg.read_text(encoding="utf-8")
    except OSError:
        return []
    out, current = [], None
    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"""^\[projects\.(?:"((?:[^"\\]|\\.)*)"|'([^']*)')\]$""", line)
        if m:
            current = m.group(1).replace("\\\\", "\\") if m.group(1) is not None else m.group(2)
            continue
        if line.startswith("["):
            current = None
        elif current and re.match(r"""^trust_level\s*=\s*["']trusted["']""", line):
            out.append(current)
    return out


def codex_confirmation_problem(env=None, repo=REPO_ROOT, rules=CODEX_RULES):
    """None when Codex is guaranteed to ask the candidate before `approve` runs
    (or this isn't Codex); otherwise why it isn't."""
    if not under_codex(env):
        return None
    try:
        text = Path(rules).read_text(encoding="utf-8")
    except OSError:
        text = ""
    if not all(m in text for m in RULE_MARKERS):
        return (f"the project rule that makes Codex ask before `approve` ({Path(rules).relative_to(repo)}) "
                "is missing or changed")
    here = Path(repo).resolve()
    for t in codex_trusted_projects(env):
        try:
            if here == Path(t).resolve() or Path(t).resolve() in here.parents:
                return None
        except OSError:
            continue
    return "this project isn't trusted in Codex, so Codex doesn't load its rules and `approve` could run without asking"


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
            changed = [k for k in BOUND if last.get("payload", {}).get(k) != bound[k]]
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
                        f"outside Codex: python tools/policy.py approve {root} --action {a.action} "
                        f"--fingerprint {a.fingerprint or short_fp(fp)}  (or trusts this project in Codex, "
                        f"then is asked again)")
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
            print(f"  Codex can't ask the candidate before `approve` here: {problem}.")
            print("  Show the candidate this payload and ask THEM to run, in their own terminal outside Codex:")
        else:
            print("  Show the candidate this payload. Only on their yes, run as its own command "
                  "(never chained, never allow-listed):")
        print(f"  python tools/policy.py approve {root} --action {a.action} --fingerprint {fp}")
    sys.exit(EXIT[verdict])

if __name__ == "__main__":
    main()
