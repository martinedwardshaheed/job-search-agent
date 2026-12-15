#!/usr/bin/env python3
"""The final check that a finished CV fits the exact posting (issue #19).

    python tools/fit_report.py check   candidate <report.yaml>
    python tools/fit_report.py current candidate <report.yaml>

cv-tailor writes the report (candidate/cv/fit/<variant key>.yaml) after the CV is
built and verified. It lists the posting's requirements, quoted from the saved
posting, and for each one says whether the candidate meets it, from which profile
facts, and where the finished CV shows it:

    company: "Fabrikam"
    role_title: "PMO Analyst"
    job_url: "https://careers.fabrikam.example/jobs/123"
    application_id: ""                      # the requisition ID, if the posting has one
    variant: cv/variants/fabrikam_pmo_analyst.yaml     # relative to candidate/
    cv: cv/out/ALEX_SAMPLE_RIVERA_CV_fabrikam_pmo_analyst.pdf
    requirements:
      - quote: "3+ years of PMO experience"             # verbatim from the posting
        kind: mandatory                                 # mandatory | preferred | eligibility
        status: met                                     # met | unmet | unknown
        evidence: [tenure_statements.0]                 # profile facts (met needs one)
        on_cv: ["4 years 7 months in dedicated PMO roles"]   # text in the finished CV
        recommendation: ""                              # how to show it, or what to do
        note: ""
    not_requirements:                                   # posting lines checked and set aside
      - quote: "Competitive salary and benefits"
        reason: "benefit, not a requirement"

What `check` verifies mechanically, and labels [checked]:
- the saved posting for this company/URL/ID exists and is unambiguous (postings.py);
- every quote is in that posting, word for word and on whole tokens (so no
  requirement is invented, and "C" is never a quote of "C++" or "C#");
- every bullet line in the posting, and every sentence saying must / required /
  essential / mandatory / minimum, is quoted in full by requirements and
  not_requirements (several quotes may split a compound line; only connectors such as
  "and"/"or" may be left over), so no condition is silently dropped;
- a `met` requirement cites profile facts that exist and may be cited (claims.py
  rules), and each `on_cv` text (a list of non-blank text) is in the CV's PDF text;
- a met requirement the CV doesn't show, and any unmet or unknown one, carries a
  recommendation or a note;
- a posting line that says must / required / essential / mandatory / minimum is
  not marked `preferred` without a note saying why.

What it can't verify, and labels [judgement]: whether a requirement is mandatory or
preferred, and whether the cited facts really meet it. That is the agent's reading,
shown to the candidate. Nothing here is an employer ATS score or a hiring prediction.

Verdict (exit code):
   0  FITS          every mandatory and eligibility requirement met and shown on the CV
  11  REVISE CV     one is met but the CV doesn't show it: tailor again (a truthful
                    CV can still be a poor match)
  10  ASK           one is unknown: the candidate decides
  20  DO NOT APPLY  one is unmet; no score overrides it
   2  INVALID       the report fails a mechanical check (fix it and run again)
After a valid check, the verdict is recorded with the exact posting text, profile,
variant, CV and report it was made from (candidate/cv/fit/<report>.status.json).
`current` re-checks those files: any change → STALE (exit 3), check again.
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claims  # noqa: E402
import postings  # noqa: E402
from common import load_yaml, norm  # noqa: E402

FITS, REVISE, ASK, NO, INVALID, STALE = "FITS", "REVISE CV", "ASK", "DO NOT APPLY", "INVALID", "STALE"
EXIT = {FITS: 0, REVISE: 11, ASK: 10, NO: 20, INVALID: 2, STALE: 3}
KINDS = {"mandatory", "preferred", "eligibility"}
STATUSES = {"met", "unmet", "unknown"}
GATING = {"mandatory", "eligibility"}
BULLET = re.compile(r"^\s*(?:[-*•·–▪◦]|\d+[.)])\s+(.*\S)")
MUST = re.compile(r"\b(must|required|requirement|essential|mandatory|minimum|at least)\b", re.I)


def flat(text):
    """Compare text the way a reader would: case, spacing and dash/quote styles aside."""
    t = (text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    t = re.sub(r"[–—]", "-", t)
    return norm(t)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def pdf_text(path):
    from pypdf import PdfReader
    return flat(" ".join(page.extract_text() or "" for page in PdfReader(str(path)).pages))


def posting_lines(text):
    """Lines a reader would treat as requirements: bullets, and sentences with
    must / required / essential / mandatory / minimum / at least."""
    out = []
    for line in text.splitlines():
        m = BULLET.match(line)
        if m:
            out.append(m.group(1).strip())
        elif MUST.search(line):
            out += [s.strip() for s in re.split(r"(?<=[.!?;])\s+", line) if MUST.search(s)]
    return out


# Words that join conditions without adding one ("X and Y", "X, or Y").
CONNECTORS = {"and", "or", "as", "well", "also", "plus", "with", "a", "an", "the", "of", "in", "to"}


def _joins_token(text, i, step):
    """Whether position i (just outside a match) continues the token at the match's
    edge: a letter or digit, + or # (C++, C#), or a dot between word characters
    (Node.js, .NET). Such a match ends inside a technical name."""
    if not 0 <= i < len(text):
        return False
    ch = text[i]
    if ch.isalnum() or ch == "_" or ch in "+#":
        return True
    nxt = i + step
    return ch == "." and 0 <= nxt < len(text) and text[nxt].isalnum()


def occurrences(needle, hay):
    """Start positions of needle in hay that begin and end on whole tokens, so
    "with c" is not found in "with c++" and "c" not in "c#"."""
    out, start = [], hay.find(needle) if needle else -1
    while start != -1:
        end = start + len(needle)
        if not _joins_token(hay, start - 1, -1) and not _joins_token(hay, end, 1):
            out.append(start)
        start = hay.find(needle, start + 1)
    return out


def contains(hay, needle):
    return bool(occurrences(flat(needle), flat(hay)))


def uncovered(line, quotes):
    """The words of a posting line that no quote covers. A line is accounted for only
    when nothing but connectors is left: quoting half of "Power BI and US citizenship"
    leaves "us citizenship" uncovered, so that condition can't be silently dropped."""
    fl = flat(line)
    if any(q and occurrences(fl, q) for q in quotes):
        return []
    covered = [False] * len(fl)
    for q in quotes:
        for start in occurrences(q, fl):
            covered[start:start + len(q)] = [True] * len(q)
    rest = "".join(ch if not covered[i] else " " for i, ch in enumerate(fl))
    # Keep the symbols that are part of a name: an uncovered "++" or "#" is a condition.
    return [w for w in re.findall(r"[\w+#]+", rest) if w not in CONNECTORS]


MIN_SHOWN = 3   # letters or digits: a quote shorter than this matches almost any CV


def text_list(value, name):
    """(items, problems): a list of non-blank strings, or an empty list when absent.
    A blank or tiny entry is never "found" in the CV: '' is inside every text."""
    if value is None:
        return [], []
    if not isinstance(value, list):
        return [], [f"'{name}' must be a list of text, not {type(value).__name__}"]
    items, problems = [], []
    for v in value:
        if not isinstance(v, str) or len(re.sub(r"[^\w]", "", v)) < MIN_SHOWN:
            problems.append(f"'{name}' entry {v!r} is blank, too short or not text")
        else:
            items.append(v.strip())
    return items, problems


def status_path(candidate, report_file):
    return Path(candidate) / "cv" / "fit" / f"{Path(report_file).stem}.status.json"


def bound_files(candidate, rep, posting_file, posting_doc):
    c = Path(candidate)
    return {
        "report": None,  # filled by the caller
        "posting": {"path": str(Path(posting_file).resolve()),
                    "sha256": postings.text_hash(postings.body(posting_doc))},
        "profile": sha(c / "profile.yaml"),
        "variant": sha(c / rep["variant"]),
        "cv": sha(c / rep["cv"]),
    }


def evaluate(candidate, report_file):
    """(verdict, lines, binding). lines are (tag, text) for the printout."""
    c = Path(candidate)
    rep = load_yaml(report_file)
    errors, lines = [], []
    for k in ("company", "job_url", "variant", "cv"):
        if not str(rep.get(k) or "").strip():
            errors.append(f"'{k}' is required")
    reqs = rep.get("requirements")
    if not isinstance(reqs, list) or not reqs:
        errors.append("'requirements' must list the posting's requirements")
        reqs = []
    if errors:
        return INVALID, [("error", e) for e in errors], None

    state, hits = postings.find(c, rep["company"], rep["job_url"], rep.get("application_id") or "")
    if state in ("missing", "ambiguous"):
        return INVALID, [("error", f"saved posting: {state} for {rep['company']} at {rep['job_url']} "
                                   "(postings.py path; pass the requisition ID)")], None
    posting_file = hits[0]
    doc = posting_file.read_text(encoding="utf-8")
    text = postings.body(doc)
    lines.append(("checked", f"posting: {posting_file.name} (saved {postings.header_value(doc, 'saved')})"
                  + (", saved without a requisition ID" if state == "fallback" else "")))
    for k in ("variant", "cv"):
        if not (c / rep[k]).exists():
            errors.append(f"{k} file not found: {rep[k]}")
    if errors:
        return INVALID, lines + [("error", e) for e in errors], None

    profile = load_yaml(c / "profile.yaml")
    cv = pdf_text(c / rep["cv"])
    ftext = flat(text)
    quotes = []
    gating_unmet, gating_unknown, gating_hidden = [], [], []
    for i, r in enumerate(reqs):
        where = f"requirements[{i}]"
        if not isinstance(r, dict):
            errors.append(f"{where}: expected a mapping")
            continue
        q, kind, status = str(r.get("quote") or "").strip(), r.get("kind"), r.get("status")
        label = f"[{kind}] {q!r}"
        if not q:
            errors.append(f"{where}: 'quote' is empty")
            continue
        quotes.append(flat(q))
        if not contains(ftext, q):
            errors.append(f"{where}: quote is not in the saved posting word for word: {q!r}")
        if kind not in KINDS:
            errors.append(f"{where}: kind must be one of {sorted(KINDS)}")
        must_lines = [ln for ln in posting_lines(text) if MUST.search(ln) and contains(ln, q)]
        if kind == "preferred" and must_lines and not str(r.get("note") or "").strip():
            errors.append(f"{where}: the posting says this is required ({must_lines[0]!r}); "
                          "marked preferred without a note saying why")
        if status not in STATUSES:
            errors.append(f"{where}: status must be one of {sorted(STATUSES)}")
            continue
        evidence, bad = text_list(r.get("evidence"), "evidence")
        errors += [f"{where}: {b}" for b in bad]
        on_cv, bad = text_list(r.get("on_cv"), "on_cv")
        errors += [f"{where}: {b}" for b in bad]
        advice = str(r.get("recommendation") or r.get("note") or "").strip()
        for ref in evidence:
            try:
                claims.resolve(profile, ref)
            except claims.ClaimError as e:
                errors.append(f"{where}: evidence {e}")
        if status == "met":
            if not evidence:
                errors.append(f"{where}: 'met' needs the profile facts that meet it (evidence)")
            missing = [t for t in on_cv if not contains(cv, t)]
            for t in missing:
                errors.append(f"{where}: on_cv text is not in the CV: {t!r}")
            if not on_cv:
                if not advice:
                    errors.append(f"{where}: met but not shown on the CV: add a recommendation")
                lines.append(("judgement", f"MET, NOT ON CV {label}: {advice}"))
                if kind in GATING:
                    gating_hidden.append(q)
            else:
                lines.append(("judgement", f"MET {label} <- {', '.join(evidence)}; on CV: {on_cv}"))
        else:
            if not advice:
                errors.append(f"{where}: {status} needs a note or recommendation")
            lines.append(("judgement", f"{status.upper()} {label}: {advice}"))
            if kind in GATING:
                (gating_unmet if status == "unmet" else gating_unknown).append(q)

    for i, r in enumerate(rep.get("not_requirements") or []):
        q = str((r or {}).get("quote") or "").strip()
        if not q or not str(r.get("reason") or "").strip():
            errors.append(f"not_requirements[{i}]: needs a quote and a reason")
            continue
        if not contains(ftext, q):
            errors.append(f"not_requirements[{i}]: quote is not in the saved posting: {q!r}")
        quotes.append(flat(q))
    for line in posting_lines(text):
        left = uncovered(line, quotes)
        if left:
            errors.append(f"posting line not accounted for (a requirement, or a not_requirement "
                          f"with a reason): {line!r}; not quoted: {' '.join(left)!r}")
    lines.append(("checked", f"{len(reqs)} requirements quoted from the posting; every bullet and "
                  "must/required sentence accounted for; evidence exists; on_cv text is in the CV"
                  if not errors else "mechanical checks failed (below)"))

    if errors:
        return INVALID, lines + [("error", e) for e in errors], None
    if gating_unmet:
        verdict = NO
        lines.append(("verdict", f"unmet mandatory/eligibility requirement(s): {gating_unmet}. "
                      "No score overrides this."))
    elif gating_unknown:
        verdict = ASK
        lines.append(("verdict", f"unknown mandatory/eligibility requirement(s): {gating_unknown}. "
                      "Ask the candidate; never mark them met by assumption."))
    elif gating_hidden:
        verdict = REVISE
        lines.append(("verdict", f"met but not shown on the CV: {gating_hidden}. Tailor the CV to show "
                      "them (from the cited facts), rebuild, verify, and check again."))
    else:
        verdict = FITS
    binding = bound_files(c, rep, posting_file, doc)
    binding["report"] = sha(report_file)
    binding["posting"]["state"] = state
    return verdict, lines, binding


def cmd_check(a):
    verdict, lines, binding = evaluate(a.candidate, a.report)
    for tag, text in lines:
        print(f"[{tag}] {text}")
    print(f"VERDICT: {verdict}")
    print("COVERAGE: [checked] lines are mechanical; [judgement] lines are the agent's reading of the "
          "posting and the profile. Not an employer ATS score or a hiring prediction.")
    path = status_path(a.candidate, a.report)
    if not binding:
        # A failing check withdraws any earlier result for this report: an old FITS
        # must never outlive a check that no longer passes.
        path.unlink(missing_ok=True)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"verdict": verdict, "files": binding,
                                    "checked_at": dt.datetime.now().isoformat(timespec="seconds")},
                                   indent=2), encoding="utf-8")
    return EXIT[verdict]


NO_CHECK = "NO REPORT CHECK"


def current(candidate, report_file):
    """(state, message, report). state is the recorded verdict when every bound file is
    unchanged and the posting still resolves to exactly one copy; otherwise STALE or
    NO_CHECK. The application gate (policy.py) and `current` both use this."""
    path = status_path(candidate, report_file)
    if not path.exists():
        return NO_CHECK, f"{NO_CHECK}: run fit_report.py check candidate {report_file}", None
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
        rep = load_yaml(report_file)
        state, hits = postings.find(Path(candidate), rep["company"], rep["job_url"],
                                    rep.get("application_id") or "")
        if state not in ("found", "fallback") or len(hits) != 1:
            return STALE, (f"STALE: the saved posting for this role is now {state} ({len(hits)} copies "
                           "match). Check again; it will say what to fix."), rep
        now = bound_files(candidate, rep, hits[0], hits[0].read_text(encoding="utf-8"))
        now["report"] = sha(report_file)
        now["posting"]["state"] = state
    except (OSError, KeyError, TypeError, ValueError, SystemExit):
        return STALE, "STALE: a bound file is missing or unreadable. Check again.", None
    if now != rec.get("files"):
        changed = [k for k in rec.get("files") or {} if now.get(k) != rec["files"][k]]
        return STALE, f"STALE: changed since the check: {', '.join(changed) or 'unknown'}. Check again.", rep
    return rec["verdict"], f"CURRENT: {rec['verdict']} (checked {rec['checked_at']})", rep


def cmd_current(a):
    state, message, _ = current(a.candidate, a.report)
    print(message)
    return EXIT.get(state, EXIT[STALE])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["check", "current"])
    p.add_argument("candidate")
    p.add_argument("report")
    a = p.parse_args(argv)
    return {"check": cmd_check, "current": cmd_current}[a.command](a)


if __name__ == "__main__":
    sys.exit(main())
