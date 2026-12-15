"""Verify a tailored CV PDF before it is used. Exit code 1 on any FAIL.

This is a DOCUMENT check with a defined coverage, not proof that every sentence
is true. With --variant it first re-runs every fact check the builder runs
(build_cv.validate: titles, certifications, work-authorisation wording, the
availability line, numbers, bullets), so a CV built from an edited variant fails
here too, and the evidence check (tools/claims.py): every summary sentence,
re-worded bullet and own-layout line cites profile facts containing its words, or
was approved word for word by the candidate. It then checks the PDF itself. What
it cannot check: meaning. A claim made of the facts' own words can still mislead,
so the title line and summary are reviewed by the candidate at the documents gate.

Checks on the PDF:
  - page count within the limit (variant max_pages, else 2)
  - the candidate's CV name is present
  - every certification credential ID is present (if certifications are printed)
  - no placeholders ([END DATE], TBD, XX, lorem ...)
  - no "Present" end date when the candidate is not currently employed
  - no OTHER target employer's name leaked in from another variant
  - no gap keyword the candidate cannot defend (profile.yaml gaps[].keywords),
    unless the variant explicitly allows it (allow_terms)
  - WARN on numbers that do not appear anywhere in profile.yaml

Usage:
  python tools/verify_cv.py <candidate_dir> <cv.pdf> [--variant <variant.yaml>]
"""
import argparse
import re
import sys
from pathlib import Path

from pypdf import PdfReader

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import candidate_paths, load_yaml, norm, numbers_in  # noqa: E402
from build_cv import FactError, check_evidence, validate  # noqa: E402

PLACEHOLDERS = [r"\[[A-Z][A-Z _-]{2,}\]", r"\bTBD\b", r"\bX{2,}\b", r"lorem ipsum", r"\{\{.*?\}\}"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("candidate_dir")
    ap.add_argument("pdf")
    ap.add_argument("--variant")
    a = ap.parse_args()

    paths = candidate_paths(a.candidate_dir)
    profile = load_yaml(paths["profile"])
    variant = load_yaml(a.variant) if a.variant else {}
    reader = PdfReader(a.pdf)
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    flat = norm(text)
    fails, warns, oks = [], [], []

    if a.variant:
        try:
            validate(profile, variant)
            oks.append("variant passes the builder's fact checks (titles, certifications, "
                       "work authorisation, availability line, numbers, bullets)")
        except FactError as e:
            fails.append(f"variant fact check: {e}")
        try:
            check_evidence(a.candidate_dir, profile, variant)
            oks.append("every summary sentence, re-worded bullet and own-layout line cites profile "
                       "facts that contain its words, or the candidate approved its exact wording")
        except FactError as e:
            fails.append(f"claim evidence: {e}")
    else:
        warns.append("no --variant: the builder's fact checks were not re-run on this CV")

    max_pages = int(variant.get("max_pages") or 2)
    (oks if len(reader.pages) <= max_pages else fails).append(f"pages: {len(reader.pages)} (limit {max_pages})")

    ident = profile.get("identity", {})
    name = ident.get("cv_name") or ident.get("full_name")
    if name:
        (oks if norm(name) in flat else fails).append(f"name present: {name}")

    sections = variant.get("sections")
    if not sections or "certifications" in sections:
        for c in profile.get("certifications") or []:
            cid = str(c.get("credential_id") or "").strip()
            if cid:
                (oks if cid.lower() in flat else fails).append(f"credential id {cid} ({c.get('name')})")

    for pat in PLACEHOLDERS:
        m = re.search(pat, text, re.I)
        if m:
            fails.append(f"placeholder found: {m.group(0)!r}")

    if not (profile.get("availability") or {}).get("currently_employed", False):
        if re.search(r"[–-]\s*(present|current|now|today)\b", text, re.I):
            fails.append("CV shows a current job ('– Present') but profile says not employed")

    own_employers = {norm(e.get("employer")) for e in profile.get("experience") or []}
    this_company = norm(variant.get("company"))
    if paths["variants"].exists():
        for vf in paths["variants"].glob("*.yaml"):
            if a.variant and Path(vf).resolve() == Path(a.variant).resolve():
                continue
            other = norm((load_yaml(vf) or {}).get("company"))
            if other and other != this_company and other not in own_employers and other in flat:
                fails.append(f"another target employer's name leaked in: {other!r} (from {vf.name})")

    allowed = {norm(t) for t in variant.get("allow_terms") or []}
    for gap in profile.get("gaps") or []:
        for kw in gap.get("keywords") or []:
            k = norm(kw)
            if k and k not in allowed and re.search(rf"(?<!\w){re.escape(k)}(?!\w)", flat):
                fails.append(f"gap keyword on CV: {kw!r} (gap: {gap.get('topic')}). "
                             "The candidate declared they lack this.")

    import yaml
    known = numbers_in(yaml.safe_dump(profile, allow_unicode=True))
    phone_digits = re.sub(r"\D", "", ident.get("phone") or "")
    stray = sorted(n for n in numbers_in(text) - known
                   if not (phone_digits and re.sub(r"\D", "", n) in phone_digits))
    if stray:
        warns.append(f"numbers not found in profile.yaml (check each is a verified fact): {stray[:15]}")

    for o in oks:
        print("OK   ", o)
    for w in warns:
        print("WARN ", w)
    for f in fails:
        print("FAIL ", f)
    print("COVERAGE: document checks above" + (" + variant fact and evidence checks" if a.variant else "")
          + ". Evidence is a word match against cited facts; meaning is not machine-checked: "
          "the candidate reviews title and summary.")
    print("RESULT:", "FAIL" if fails else "PASS")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
