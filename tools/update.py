"""Keep this copy of the Job Search Agent up to date, and catch an onboarded
candidate up on what changed.

  python tools/update.py start candidate              session start: update (per guardrails.yaml
                                                      `updates`), then list the catch-up steps
  python tools/update.py check                        is a newer version available? (changes nothing)
  python tools/update.py apply [candidate]            fast-forward to the newest version now
                                                      (candidate defaults to ./candidate)
  python tools/update.py rollback candidate           back to the version before the last update,
                                                      and hold further updates until `apply`
  python tools/update.py pending candidate            catch-up steps still to do
  python tools/update.py snooze candidate <id> [--days 7]

An update only ever fast-forwards: local commits or local edits that clash are
never overwritten (git refuses, and the session carries on with the current
version). candidate/ is never touched: it is not part of the repository.

`updates` in candidate/guardrails.yaml: auto (default) | ask | off.

A catch-up step exists for every change that needs something from a candidate
who onboarded before it: a decision, a check of their CV, a new setting. Each
step is worked out from the candidate's files, so it disappears by itself once
done, and it reappears if the files fall out of step again.
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import REPO, candidate_paths, load_yaml  # noqa: E402

MODES = ("auto", "ask", "off")
MAX_LISTED = 15

# Paths whose change asks for something more than the new files.
AFTER = [
    ("tools/requirements.txt", "RUN: python -m pip install -r tools/requirements.txt"),
    ("skills-lock.json", "RUN: npx -y skills install --agent claude-code   "
                         "(Codex: --agent codex) inside the repo folder"),
    ("AGENTS.md", "RE-READ AGENTS.md and CLAUDE.md now: the operating rules changed."),
    ("CLAUDE.md", "RE-READ AGENTS.md and CLAUDE.md now: the operating rules changed."),
    (".claude/agents/", "RESTART when convenient: agent definitions changed and load at session start."),
    (".codex/", "RESTART when convenient: agent definitions changed and load at session start."),
    (".claude/settings.json", "RESTART when convenient: settings changed and load at session start."),
    (".mcp.json", "RESTART when convenient: the browser server settings changed."),
]


# ------------------------------------------------------------------- git
class GitError(Exception):
    pass


def git(*args, repo=None, timeout=120):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="", LC_ALL="C")
    try:
        r = subprocess.run(["git", *args], cwd=repo or REPO, env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except FileNotFoundError:
        raise GitError("git is not installed")
    except subprocess.TimeoutExpired:
        raise GitError(f"git {args[0]} timed out")
    if r.returncode:
        raise GitError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip()
                       else f"git {args[0]} failed")
    return r.stdout.strip()


def upstream(repo=None):
    """(remote, 'remote/branch') of the current branch, or raise GitError with the reason."""
    try:
        git("rev-parse", "--git-dir", repo=repo)
    except GitError:
        raise GitError("this folder is not a git clone, so it cannot update itself "
                       "(download the newest copy, or clone it with git as the README shows)")
    try:
        up = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", repo=repo)
    except GitError:
        raise GitError("the current branch follows no remote branch")
    return up.split("/", 1)[0], up


def status(repo=None, fetch=True):
    """What the remote has that this copy lacks."""
    remote, up = upstream(repo)
    if fetch:
        git("fetch", "--quiet", remote, repo=repo)
    head = git("rev-parse", "HEAD", repo=repo)
    target = git("rev-parse", up, repo=repo)
    behind = int(git("rev-list", "--count", f"HEAD..{up}", repo=repo) or 0)
    ahead = int(git("rev-list", "--count", f"{up}..HEAD", repo=repo) or 0)
    subjects = git("log", "--format=%s", f"HEAD..{up}", repo=repo).splitlines() if behind else []
    return {"up": up, "head": head, "target": target, "behind": behind, "ahead": ahead,
            "subjects": subjects}


def changed_files(old, new, repo=None):
    out = git("diff", "--name-only", old, new, repo=repo)
    return [f for f in out.splitlines() if f]


def follow_ups(files):
    notes = []
    for prefix, note in AFTER:
        if any(f == prefix or f.startswith(prefix) for f in files) and note not in notes:
            notes.append(note)
    return notes


# ----------------------------------------------------------- candidate state
def state_dir(candidate):
    return Path(candidate) / "state"


def log_event(candidate, event):
    if not candidate or not Path(candidate).is_dir():
        return
    d = state_dir(candidate)
    d.mkdir(parents=True, exist_ok=True)
    event = dict(event, at=dt.datetime.now().isoformat(timespec="seconds"))
    with open(d / "updates.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(event) + "\n")


def events(candidate):
    if not candidate:
        return []
    p = state_dir(candidate) / "updates.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def held(candidate):
    """A rollback holds updates until the candidate asks for `apply` again."""
    for e in reversed(events(candidate)):
        if e.get("event") == "rollback":
            return e
        if e.get("event") in ("update", "resume"):
            return None
    return None


def mode(candidate):
    g = candidate_paths(candidate)["guardrails"] if candidate else None
    if not g or not g.exists():
        return "auto"
    value = str((load_yaml(g) or {}).get("updates") or "auto").strip().lower()
    return value if value in MODES else "auto"


DEFERRED = ("UPDATE DEFERRED: an application is between reserve and its verified record; finish or "
            "settle it first (python tools/tracker.py attempts candidate). Nothing was changed.")


def busy(candidate):
    """Applications between reserve and the verified record: don't change the tools under them."""
    if not candidate:
        return []
    from tracker import live_attempts, describe
    return [describe(a) for a in live_attempts(candidate)]


# ------------------------------------------------------------------ update
def apply(candidate=None, repo=None, fetch=True):
    """Fast-forward. Returns (ok, lines)."""
    s = status(repo, fetch)
    if s["behind"] == 0:
        if held(candidate):
            log_event(candidate, {"event": "resume", "at_commit": s["head"]})
        return True, [f"UP TO DATE ({s['head'][:7]})."]
    if busy(candidate):
        return False, [DEFERRED]
    if s["ahead"]:
        return False, [f"UPDATE SKIPPED: this copy has {s['ahead']} local commit(s) the published version "
                       "doesn't have, so it can't simply move forward. Ask whoever made them to merge."]
    try:
        git("merge", "--ff-only", "--quiet", s["up"], repo=repo)
    except GitError as e:
        return False, [f"UPDATE SKIPPED: {e}. Local edits to the repository's own files would be "
                       "overwritten; nothing was changed. (Your candidate/ folder is never affected.)"]
    files = changed_files(s["head"], s["target"], repo)
    log_event(candidate, {"event": "update", "from": s["head"], "to": s["target"], "commits": s["behind"]})
    lines = [f"UPDATED {s['head'][:7]} -> {s['target'][:7]} ({s['behind']} change(s)):"]
    lines += [f"  - {x}" for x in s["subjects"][:MAX_LISTED]]
    if len(s["subjects"]) > MAX_LISTED:
        lines.append(f"  … and {len(s['subjects']) - MAX_LISTED} more")
    lines += follow_ups(files)
    lines.append("To undo: python tools/update.py rollback candidate")
    return True, lines


def rollback(candidate, repo=None):
    last = next((e for e in reversed(events(candidate)) if e.get("event") == "update"), None)
    if not last:
        return False, ["NOTHING TO ROLL BACK: no update is recorded in candidate/state/updates.jsonl."]
    head = git("rev-parse", "HEAD", repo=repo)
    if head != last["to"]:
        return False, [f"ROLLBACK REFUSED: the copy is at {head[:7]}, not at {last['to'][:7]} where the "
                       "last update left it. Something else changed it since."]
    if busy(candidate):
        return False, [DEFERRED.replace("UPDATE DEFERRED", "ROLLBACK REFUSED")]
    if git("status", "--porcelain", "--untracked-files=no", repo=repo):
        return False, ["ROLLBACK REFUSED: the repository's own files have local edits; they would be lost."]
    # Files the update deleted come back. Git would overwrite an ignored file at such a path
    # without asking, so any local file there (untracked or ignored) stops the rollback.
    root = Path(git("rev-parse", "--show-toplevel", repo=repo))
    restored = git("diff", "--name-only", "--no-renames", "--diff-filter=A", last["to"], last["from"],
                   repo=repo).splitlines()
    clash = [f for f in restored if f and (root / f).exists()]
    if clash:
        return False, ["ROLLBACK REFUSED: these local files sit where the old version puts its own, "
                       "and would be overwritten: " + ", ".join(clash[:10])]
    files = changed_files(last["to"], last["from"], repo)
    try:
        git("reset", "--keep", "--quiet", last["from"], repo=repo)   # refuses rather than overwrite
    except GitError as e:
        return False, [f"ROLLBACK REFUSED: {e}. Nothing was changed."]
    log_event(candidate, {"event": "rollback", "from": last["to"], "to": last["from"]})
    return True, [f"ROLLED BACK to {last['from'][:7]}. Updates are held until you run: "
                  "python tools/update.py apply candidate"] + follow_ups(files)


# --------------------------------------------------------------- catch-up
def _variants(candidate):
    d = candidate_paths(candidate)["variants"]
    return sorted(d.glob("*.yaml")) if d.exists() else []


def need_updates_setting(candidate):
    g = candidate_paths(candidate)["guardrails"]
    return g.exists() and "updates" not in (load_yaml(g) or {})


def need_cv_audit(candidate):
    import cv_audit
    f = Path(candidate) / "cv" / "audit.yaml"
    if not f.exists():
        return "there is no CV audit yet (cv/audit.yaml)"
    verdict = cv_audit.evaluate(candidate, f)[0]
    return None if verdict == cv_audit.READY else f"the CV audit is {verdict}"


def need_claims(candidate):
    import claims
    profile = load_yaml(candidate_paths(candidate)["profile"])
    out = []
    for v in _variants(candidate):
        try:
            n = len(claims.open_claims(candidate, profile, load_yaml(v)))
        except Exception as e:  # an older variant layout the checker can't read is itself a finding
            out.append(f"{v.name} (unreadable: {e})")
            continue
        if n:
            out.append(f"{v.name} ({n} claim(s))")
    return ", ".join(out) or None


CATCH_UP = [
    {
        "id": "updates-setting",
        "title": "Choose how this copy updates itself",
        "decision": True,
        "need": lambda c: need_updates_setting(c) and "guardrails.yaml has no `updates` setting yet",
        "do": "Ask the candidate (AskUserQuestion; in Codex, numbered options): auto (recommended: the "
              "newest version at each session start, catch-up steps listed like this one), ask (offer it, "
              "update on their yes) or off (they update themselves). Write `updates: <choice>` to "
              "candidate/guardrails.yaml.",
    },
    {
        "id": "cv-audit",
        "issue": 20,
        "title": "CV audit: what the candidate's own CV says, and what it is missing",
        "decision": True,
        "need": need_cv_audit,
        "do": "Run Step 6 of the onboard skill (.claude/skills/onboard/SKILL.md; Codex: .agents/skills/"
              "onboard/SKILL.md) from 6.1: scan, write cv/audit.yaml, go through every finding with the "
              "candidate (their answers only, nothing invented), the layout choice, then rebuild the "
              "neutral CV. Done when `python tools/cv_audit.py check candidate cv/audit.yaml` says READY.",
    },
    {
        "id": "cv-claims",
        "issue": 18,
        "title": "Every CV sentence cites the profile facts it rests on",
        "decision": True,
        "need": need_claims,
        "do": "Dispatch cv-tailor to re-cite each listed variant (`facts:` on every summary sentence and "
              "re-worded bullet; reword with the facts' own words or remove). Show the candidate what is "
              "still NEEDS REVIEW; only they confirm a wording (claims.py approve, its own command). "
              "Until then build_cv refuses those variants. Check: python tools/claims.py check "
              "candidate <variant>.",
    },
]


def snoozed(candidate):
    p = state_dir(candidate) / "catch_up.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except ValueError:
        return {}


def pending(candidate, today=None):
    """[(step, reason, snoozed_until or None)] for an onboarded candidate."""
    if not candidate_paths(candidate)["profile"].exists():
        return []
    today = today or dt.date.today().isoformat()
    later = snoozed(candidate)
    out = []
    for step in CATCH_UP:
        try:
            reason = step["need"](candidate)
        except SystemExit as e:  # load_yaml exits on a missing file
            reason = str(e)
        except Exception as e:
            reason = f"could not be checked ({type(e).__name__}: {e})"
        if reason:
            until = later.get(step["id"])
            out.append((step, reason, until if until and until > today else None))
    return out


def snooze(candidate, step_id, days):
    if step_id not in {s["id"] for s in CATCH_UP}:
        raise SystemExit(f"Unknown catch-up step {step_id!r}. Known: {', '.join(s['id'] for s in CATCH_UP)}")
    d = state_dir(candidate)
    d.mkdir(parents=True, exist_ok=True)
    data = snoozed(candidate)
    data[step_id] = (dt.date.today() + dt.timedelta(days=days)).isoformat()
    (d / "catch_up.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data[step_id]


def describe_pending(items):
    due = [(s, r) for s, r, until in items if not until]
    later = [(s, until) for s, _, until in items if until]
    lines = []
    if due:
        lines.append(f"CATCH-UP: {len(due)} step(s) from recent changes. Take them with the candidate "
                     "before today's other work, in this order (or `snooze` one if they say later):")
        for i, (s, reason) in enumerate(due, 1):
            tag = f" (#{s['issue']})" if s.get("issue") else ""
            ask = " [needs the candidate]" if s.get("decision") else ""
            lines.append(f"  {i}. {s['id']}{tag}: {s['title']}{ask}")
            lines.append(f"     why: {reason}")
            lines.append(f"     do:  {s['do']}")
    for s, until in later:
        lines.append(f"  snoozed until {until}: {s['id']} ({s['title']})")
    if not due:
        lines.append("CATCH-UP: nothing to do.")
    return lines


# --------------------------------------------------------------------- CLI
def start(candidate, repo=None, fetch=True):
    lines = []
    onboarded = candidate_paths(candidate)["profile"].exists()
    m = mode(candidate)
    hold = held(candidate)
    try:
        if m == "off":
            lines.append("UPDATES OFF (guardrails.yaml). The candidate updates this copy themselves.")
        elif hold:
            lines.append(f"UPDATES HELD since the rollback on {hold.get('at', '?')[:10]}. "
                         "To resume: python tools/update.py apply candidate")
        else:
            s = status(repo, fetch)
            if s["behind"] == 0:
                lines.append(f"UP TO DATE ({s['head'][:7]}).")
            elif m == "ask":
                lines.append(f"UPDATE AVAILABLE: {s['behind']} change(s). Ask the candidate; on their yes run: "
                             "python tools/update.py apply candidate")
                lines += [f"  - {x}" for x in s["subjects"][:MAX_LISTED]]
            else:
                lines += apply(candidate, repo, fetch=False)[1]
    except GitError as e:
        lines.append(f"UPDATE CHECK SKIPPED: {e}. Carry on with this version.")
    if not onboarded:
        lines.append("NOT ONBOARDED: no candidate/profile.yaml. Run the onboard skill; nothing else.")
    else:
        lines += describe_pending(pending(candidate))
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("start", "rollback", "pending"):
        sub.add_parser(name).add_argument("candidate")
    sub.add_parser("check")
    sub.add_parser("apply").add_argument("candidate", nargs="?", default=str(REPO / "candidate"))
    sz = sub.add_parser("snooze")
    sz.add_argument("candidate")
    sz.add_argument("id")
    sz.add_argument("--days", type=int, default=7)
    a = ap.parse_args(argv)

    if a.cmd == "start":
        print("\n".join(start(a.candidate)))
        return 0
    if a.cmd == "pending":
        print("\n".join(describe_pending(pending(a.candidate))))
        return 0
    if a.cmd == "snooze":
        print(f"SNOOZED {a.id} until {snooze(a.candidate, a.id, a.days)}.")
        return 0
    try:
        if a.cmd == "check":
            s = status()
            print(f"{s['behind']} change(s) available, {s['ahead']} local commit(s) ahead ({s['up']}).")
            for x in s["subjects"][:MAX_LISTED]:
                print(f"  - {x}")
            return 0
        ok, lines = apply(a.candidate) if a.cmd == "apply" else rollback(a.candidate)
    except GitError as e:
        print(f"FAILED: {e}")
        return 1
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
