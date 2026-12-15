#!/usr/bin/env python3
"""Per-site form maps: what an application form on a hiring site looks like.

    python tools/form_map.py path candidate --url "<apply URL>"
    python tools/form_map.py check candidate <map file>

A map records the site's form only: pages in order, field labels and types,
buttons, where errors appear, and quirks. It never records an answer or anything
about the candidate. `check` enforces that: it refuses answer-like keys, email
addresses, long digit runs, and any identity value, employer, credential ID,
salary figure, gap answer or approved line from candidate/profile.yaml.

A map is a guide, never a script: the agent still reads every new page whole
and fills each field itself. When the page differs from the map, the page wins.

`path` runs the same check before it hands out a map: a map that fails is
reported UNUSABLE and must not be read.

Exit codes: 0 ok, 1 check failed / map unusable, 3 no map for this site (path).
"""
import argparse
import datetime as dt
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load_yaml, yaml  # noqa: E402
from tracker import canonical_url  # noqa: E402

TOP_KEYS = {"host", "platform", "last_verified", "steps", "notes"}
STEP_KEYS = {"page", "fields", "buttons", "errors_at", "notes"}
FIELD_KEYS = {"label", "type", "required", "options", "note"}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
DIGITS = re.compile(r"\d[\d\s().-]{5,}\d")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def host_of(url):
    return re.sub(r"[^a-z0-9.-]", "_", canonical_url(url).split("/")[2]) if url else ""


def map_path(candidate, url):
    return Path(candidate) / "state" / "forms" / f"{host_of(url)}.yaml"


def private_values(profile):
    """Strings from the profile that must never appear in a form map."""
    out = []
    ident = profile.get("identity") or {}
    for k in ("full_name", "cv_name", "email", "phone", "linkedin_url", "portfolio_url"):
        out.append(ident.get(k))
    out += [p for p in str(ident.get("full_name") or "").split() if len(p) >= 3]
    out += [e.get("employer") for e in profile.get("experience") or []]
    out += [c.get("credential_id") for c in profile.get("certifications") or []]
    sal = profile.get("salary") or {}
    out += [sal.get(k) for k in ("last_salary", "ask_min", "ask_max", "single_number")]
    out += [q.get("figure") for q in sal.get("locked_quotes") or []]
    for g in profile.get("gaps") or []:
        out += [g.get("answer")]
        if len(str(g.get("screener_answer") or "")) > 3:  # not a bare yes/no
            out.append(g.get("screener_answer"))
    out += list(profile.get("tenure_statements") or []) + list(profile.get("approved_lines") or [])
    out += [r.get(k) for r in profile.get("references") or [] for k in ("name", "contact")]
    priv = profile.get("private") or {}
    out += [priv.get("date_of_birth")]
    return sorted({str(v).strip() for v in out if v is not None and str(v).strip()}, key=len, reverse=True)


def strings(node, where="map"):
    if isinstance(node, dict):
        for k, v in node.items():
            yield f"{where}.{k}", str(k)
            yield from strings(v, f"{where}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from strings(v, f"{where}[{i}]")
    elif node is not None:
        yield where, str(node)


def schema_problems(m):
    probs = []
    if not isinstance(m, dict):
        return ["the map must be a mapping with host, steps, …"]
    probs += [f"unknown key '{k}' (allowed: {', '.join(sorted(TOP_KEYS))})" for k in m if k not in TOP_KEYS]
    if not isinstance(m.get("steps"), list) or not m["steps"]:
        return probs + ["'steps' must be a non-empty list"]
    for i, s in enumerate(m["steps"]):
        if not isinstance(s, dict) or not s.get("page"):
            probs.append(f"steps[{i}] needs a 'page' (the heading shown on the site)")
            continue
        probs += [f"steps[{i}]: unknown key '{k}'" for k in s if k not in STEP_KEYS]
        for j, f in enumerate(s.get("fields") or []):
            if not isinstance(f, dict) or not f.get("label"):
                probs.append(f"steps[{i}].fields[{j}] needs a 'label'")
                continue
            probs += [f"steps[{i}].fields[{j}]: unknown key '{k}' (a map never holds an answer)"
                      for k in f if k not in FIELD_KEYS]
    return probs


def valid_date(value):
    if isinstance(value, dt.date):
        return True
    try:
        return bool(ISO_DATE.match(str(value))) and bool(dt.date.fromisoformat(str(value)))
    except ValueError:
        return False


def check(candidate, path):
    """Problems with the map file at `path`: schema, host, and personal data."""
    path = Path(path)
    try:
        m = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        return [f"can't read the map ({type(e).__name__}): rewrite it from the live form"]
    probs = schema_problems(m)
    if not isinstance(m, dict):
        return probs
    if m.get("host") != path.stem:
        probs.append(f"'host' must be {path.stem!r}, the site this file is for")
    if not valid_date(m.get("last_verified")):
        probs.append("'last_verified' must be a date, YYYY-MM-DD")
    profile_file = Path(candidate) / "profile.yaml"
    secrets = private_values(load_yaml(profile_file)) if profile_file.exists() else []
    for where, text in strings(m):
        # Only a validated verification date may look like a long number.
        dated = where == "map.last_verified" and valid_date(m.get("last_verified"))
        if EMAIL.search(text):
            probs.append(f"{where}: an email address")
        if DIGITS.search(text) and not dated:
            probs.append(f"{where}: a long number (phone, ID, date or figure?)")
        low = text.casefold()
        for v in secrets:
            if re.search(rf"(?<!\w){re.escape(v.casefold())}(?!\w)", low):
                probs.append(f"{where}: contains a value from profile.yaml")
                break
    return probs


def cmd_path(a):
    path = map_path(a.candidate, a.url)
    if not path.exists():
        print(f"no map: {path} (read every page as new; write the map after the confirmation)")
        return 3
    # Re-check on every read: a run interrupted between writing and checking, or a
    # profile that changed since, must never hand out a map that fails the check.
    probs = check(a.candidate, path)
    if probs:
        print(f"UNUSABLE: {path} fails the check. Don't read it: read every page as new, "
              "then rewrite the map and run check.")
        for p in probs:
            print(f"  - {p}")
        return 1
    m = load_yaml(path)
    print(f"{path} (last verified {m.get('last_verified', '?')}, {len(m.get('steps') or [])} pages). "
          "A guide only: read each new page whole; the page wins.")
    return 0


def cmd_check(a):
    probs = check(a.candidate, a.file)
    if probs:
        print(f"FAILED: {a.file}")
        for p in probs:
            print(f"  - {p}")
        print("Remove every answer and personal detail: a map describes the site, not the candidate.")
        return 1
    print(f"OK: {a.file}")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("path")
    s.add_argument("candidate")
    s.add_argument("--url", required=True)
    s = sub.add_parser("check")
    s.add_argument("candidate")
    s.add_argument("file")
    a = p.parse_args(argv)
    return {"path": cmd_path, "check": cmd_check}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
