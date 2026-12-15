"""The initial CV audit at onboarding (issue #20).

Before the neutral CV is built, the agent audits the candidate's own CV against
their CONFIRMED target roles and markets and shows them prioritised
recommendations and the questions only they can answer.

  python tools/cv_audit.py scan  <candidate_dir> <cv.pdf|cv.docx>
  python tools/cv_audit.py check <candidate_dir> <audit.yaml>

`scan` lists what can be observed in the file itself, each with an id: whether
text can be extracted, the sections it finds, dates (formats, order, gaps), contact
details, bullets without any figure, page count, and for Word files the layout
features some parsers read badly (tables, text boxes, columns, headers/footers,
images). These are observations about this file, not an ATS score: parsers differ,
and nothing here claims a CV will or won't pass any given system.

Files on the command line are absolute, or relative to the candidate folder
(cv/audit.yaml) or the working directory; two different files at one relative path
are refused. Role dates are read in the experience section only: with no
recognisable experience heading they aren't checked (`dates_unchecked`), never read
from education or certificates.

`check` validates the audit the agent writes (format: templates/cv-audit.template.yaml)
and prints it for the candidate, highest priority first:
  - every area is covered: positioning, clarity, relevance, evidence, dates,
    structure, formatting (a finding, or a `no_issues` note saying why not);
  - every finding names the CV section; a `quote` must be in the CV word for word;
  - `type: fact` (something only the candidate can confirm) needs a question;
    `type: editorial` needs a proposed change and its rationale;
  - every observation `scan` reports as a risk is answered by a finding (`observed`);
  - a proposed change may contain a number only if it is in the CV, the profile or
    the candidate's answer: missing metrics become questions, never invented figures;
  - no universal claims in the audit's own words: "every ATS", "an ATS will (or
    won't) reject", "N% of recruiters", "guaranteed". A `quote` from the CV and the
    candidate's `answer` aren't the audit's words, and a sentence telling them to
    remove or not make such a claim is a warning, not the claim;
  - `layout: own` needs a `layout_review`: each observed layout risk, its tradeoff
    and the recommendation, without claiming compatibility with every ATS;
  - the roles and markets are among the candidate's confirmed targets.

Verdicts and exit codes:
  READY   0  every finding decided; prints what to carry forward (accepted changes,
             unresolved limitations) for candidate/lessons.md
  OPEN    10 questions or proposals still waiting for the candidate: show them
  INVALID 2  fix the audit
"""
import argparse
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import candidate_paths, load_yaml, norm, numbers_in  # noqa: E402

READY, OPEN, INVALID = "READY", "OPEN", "INVALID"
EXIT = {READY: 0, OPEN: 10, INVALID: 2}
AREAS = ("positioning", "clarity", "relevance", "evidence", "dates", "structure", "formatting")
PRIORITIES = ("high", "medium", "low")
TYPES = ("fact", "editorial")
DECISIONS = ("open", "accepted", "declined", "unresolved")
DISCLAIMER = ("Observations about this file, not an ATS score: parsers differ, and none of this "
              "says the CV will or won't pass any given system.")

# ---------------------------------------------------------------- reading the CV
SECTIONS = {
    "summary": ("summary", "profile", "professional summary", "about me", "objective", "career summary"),
    "experience": ("experience", "work experience", "professional experience", "employment",
                   "employment history", "career history", "work history"),
    "education": ("education", "academic background", "qualifications", "education and training"),
    "skills": ("skills", "key skills", "core skills", "technical skills", "competencies",
               "core competencies", "skills and tools"),
    "certifications": ("certifications", "certificates", "licenses", "licences", "certifications and training"),
    "languages": ("languages",),
}
EXPECTED = ("experience", "education", "skills")
BULLET = re.compile(r"^\s*(?:[-*•·–▪◦●○■\x7f]|\d+[.)])\s+(.*\S)")
GLYPH = re.compile(r"^\s*[-*•·–▪◦●○■\x7f\uf0b7]\s*$")      # a bullet extracted on its own line
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"\+?\d[\d ()./-]{7,}\d")
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
MON = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
DATE = rf"(?:{MON}\s+\d{{4}}|\d{{1,2}}/\d{{4}}|\d{{4}}-\d{{2}}|\d{{4}})"
RANGE = re.compile(rf"({DATE})\s*(?:–|—|-|to|until)\s*({DATE}|present|current|now|today)", re.I)


def read_cv(path):
    """(lines, extras): the text lines of the CV and what the format itself shows."""
    p = Path(path)
    if p.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        pages = [pg.extract_text() or "" for pg in PdfReader(str(p)).pages]
        lines = [ln for pg in pages for ln in pg.splitlines()]
        return lines, {"format": "pdf", "pages": len(pages),
                       "chars_per_page": sum(len(pg.strip()) for pg in pages) / max(len(pages), 1)}
    if p.suffix.lower() == ".docx":
        import docx
        d = docx.Document(str(p))
        lines = []
        for para in d.paragraphs:
            text = para.text.strip()
            if not text:
                continue
            listed = para.style is not None and "list" in (para.style.name or "").lower()
            numbered = para._p.pPr is not None and para._p.pPr.numPr is not None
            lines.append(f"- {text}" if (listed or numbered) and not BULLET.match(text) else text)
        for table in d.tables:
            for row in table.rows:
                lines.extend(c.text.strip() for c in row.cells if c.text.strip())
        with zipfile.ZipFile(p) as z:
            body = z.read("word/document.xml").decode("utf-8", "replace")
            hf = " ".join(z.read(n).decode("utf-8", "replace") for n in z.namelist()
                          if re.match(r"word/(header|footer)\d*\.xml$", n))
        boxes = re.findall(r"<w:txbxContent>(.*?)</w:txbxContent>", body, re.S)
        box_text = [" ".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", b)) for b in boxes]
        lines.extend(t for t in box_text if t.strip())
        hf_text = " ".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", hf)).strip()
        if hf_text:
            lines.append(hf_text)
        cols = [int(n) for n in re.findall(r'<w:cols[^>]*w:num="(\d+)"', body)]
        return lines, {"format": "docx", "tables": len(d.tables), "text_boxes": len(boxes),
                       "columns": max(cols or [1]), "images": len(re.findall(r"<pic:pic\b", body)),
                       "header_footer_text": hf_text}
    if p.suffix.lower() in (".txt", ".md"):
        return p.read_text(encoding="utf-8").splitlines(), {"format": "text"}
    raise SystemExit(f"can't read {p.suffix or 'this file'}: give the CV as .pdf or .docx")


def to_month(text, end=False):
    """Months since year 0, and the format. A year alone is January as a start and
    December as an end, so a year-only range never shows a gap it doesn't have."""
    t = text.strip().lower()
    if t in ("present", "current", "now", "today"):
        return None, "present"
    m = re.match(rf"({MON})\s+(\d{{4}})$", t)
    if m:
        return int(m.group(2)) * 12 + MONTHS[m.group(1)[:3]], "Mon YYYY"
    m = re.match(r"(\d{1,2})/(\d{4})$", t)
    if m:
        return int(m.group(2)) * 12 + int(m.group(1)), "MM/YYYY"
    m = re.match(r"(\d{4})-(\d{2})$", t)
    if m:
        return int(m.group(1)) * 12 + int(m.group(2)), "YYYY-MM"
    return int(t) * 12 + (12 if end else 1), "YYYY"


def scan(path):
    """Observations: dicts with id, area, risk (True when the audit must answer it), text."""
    lines, x = read_cv(path)
    text = "\n".join(lines)
    obs = []

    def add(oid, area, msg, risk=True):
        obs.append({"id": oid, "area": area, "risk": risk, "text": msg})

    # text extraction and length
    if x["format"] == "pdf":
        add("pages", "structure", f"{x['pages']} page(s)", risk=x["pages"] > 2)
        if x["chars_per_page"] < 200:
            add("text_unextractable", "formatting",
                f"only {x['chars_per_page']:.0f} characters of text per page can be extracted: "
                "it may be an image or scan, which text-reading systems can't read")
    if x["format"] == "docx":
        for key, oid, msg in (("tables", "docx_tables", "table(s) hold text"),
                              ("text_boxes", "docx_text_boxes", "text box(es) hold text"),
                              ("images", "docx_images", "image(s) in the body")):
            if x[key]:
                add(oid, "formatting", f"{x[key]} {msg}: some parsers skip or reorder them")
        if x["columns"] > 1:
            add("docx_columns", "formatting", f"{x['columns']}-column layout: some parsers read across columns")
        if x["header_footer_text"]:
            add("docx_header_footer", "formatting",
                f"text in the page header/footer ({x['header_footer_text'][:60]!r}): some parsers ignore it")

    # sections
    found, heads = {}, []
    for i, ln in enumerate(lines):
        key = norm(re.sub(r"[:|]+$", "", ln))
        for sec, names in SECTIONS.items():
            if key in names:
                heads.append(i)
                found.setdefault(sec, i)
    if "experience" in found:       # role dates: the experience section, not education or certificates
        start = found["experience"]
        end = min([h for h in heads if h > start] + [len(lines)])
        roles_text = "\n".join(lines[start:end])
    else:
        roles_text = None           # unknown boundaries: never read education dates as roles
    add("sections", "structure", "sections found: " + (", ".join(found) or "none"), risk=False)
    for sec in EXPECTED:
        if sec not in found:
            add(f"section_missing_{sec}", "structure", f"no recognisable '{sec}' heading")

    # contact
    if not EMAIL.search(text):
        add("contact_email", "structure", "no email address found in the extracted text")
    if not PHONE.search(text):
        add("contact_phone", "structure", "no phone number found in the extracted text")

    # dates
    ranges, formats = [], set()
    if roles_text is None:
        add("dates_unchecked", "dates", "no experience heading recognised, so role dates were not checked: "
            "ask which section lists the roles, and check its dates by reading it")
    for m in RANGE.finditer(roles_text or ""):
        start, f1 = to_month(m.group(1))
        end, f2 = to_month(m.group(2), end=True)
        formats.update(f for f in (f1, f2) if f != "present")
        ranges.append((m.group(0), start, end))
    if roles_text is not None and not ranges:
        add("dates_none", "dates", "no date ranges found for roles")
    if len(formats) > 1:
        add("dates_mixed_formats", "dates", "dates in several formats: " + ", ".join(sorted(formats)))
    if "YYYY" in formats:
        add("dates_year_only", "dates", "some dates give the year only: the months are needed for exact tenure")
    for raw, start, end in ranges:
        if end is not None and end < start:
            add("dates_reversed", "dates", f"end before start: {raw!r}")
    current = [r for r in ranges if r[2] is None]
    if len(current) > 1:
        add("dates_several_current", "dates",
            f"{len(current)} roles end 'present': " + "; ".join(r[0] for r in current))
    spans = sorted((s, e if e is not None else 10 ** 6) for _, s, e in ranges)
    reach = None
    for s, e in spans:
        if reach is not None and s - reach > 6:
            add("dates_gap", "dates", f"a gap of about {s - reach - 1} months between roles", risk=True)
            break
        reach = e if reach is None else max(reach, e)

    # evidence
    bullets = [m.group(1) for m in map(BULLET.match, lines) if m]
    bullets += [lines[i + 1].strip() for i, ln in enumerate(lines[:-1]) if GLYPH.match(ln) and lines[i + 1].strip()]
    plain = [b for b in bullets if not re.search(r"\d", b)]
    if bullets and plain:
        add("bullets_without_figures", "evidence",
            f"{len(plain)} of {len(bullets)} bullets have no figure (scope, volume, result): "
            "ask the candidate, never estimate")
    if not bullets:
        add("bullets_none", "structure", "no bullet points found")
    return obs, text, x


# ---------------------------------------------------------------- checking the audit
UNIVERSAL = [
    (r"\b(all|every|any|most)\s+(ATS|ATSs|ATSes|applicant tracking systems?)\b", "a claim about every ATS"),
    (r"\bATS(s|es)?\b[^.]{0,40}\b(will|always|automatically)\s+(reject|discard|filter|bin|drop)", "a claim "
     "that an ATS will reject it"),
    (r"\bATS(s|es)?\b[^.]{0,40}\b(won'?t|will not|never|can'?t|cannot)\s+(reject|discard|filter|bin|drop|miss|"
     "misread)", "a claim that an ATS won't reject it"),
    (r"\b\d+(?:\.\d+)?\s*%\s+of\s+(cvs|resumes|applications|recruiters|candidates|employers|companies|hiring)",
     "an unsourced statistic"),
    (r"\bguarantee", "a guarantee"),
    (r"\b(ATS[- ]proof|beat the ATS|pass any ATS)\b", "a claim about every ATS"),
]


# Text the agent didn't author: the CV's own words and the candidate's answers. They
# may contain the very claim a finding criticises.
NOT_ASSERTED = {"quote", "answer", "section"}
# A warning names the claim it tells the candidate to take out: an imperative at the
# start of the sentence ("Remove any wording that guarantees interviews") or an explicit
# "do not claim ..." anywhere. Only that span is exempt, up to a reason ("because ...");
# the rest of the sentence is checked like any other. A warning word elsewhere ("every
# ATS will drop ...", "rejects unsupported layouts") exempts nothing.
WARNING = re.compile(r"^\W*(?:please\s+)?(?:remove|delete|drop|cut|strike|replace|reword|avoid|take out)\b"
                     r"|\b(?:do not|don'?t|never)\s+(?:claim|say|promise|write|state|imply|suggest)\b", re.I)
REASON = re.compile(r"\b(?:because|since|as|so|given that|for)\b|[:,]\s+(?=\w+\s+(?:is|are|will|would|can))", re.I)


def unwarned(sentence):
    """The parts of a sentence that are the audit's own assertion."""
    m = WARNING.search(sentence)
    if not m:
        return sentence
    reason = REASON.search(sentence, m.end())
    return sentence[:m.start()] + " " + (sentence[reason.start():] if reason else "")


def strings(value, skip=()):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            if k not in skip:
                yield from strings(v, skip)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v, skip)


def assertions(audit):
    """The audit's own sentences that assert something (not quotes, not warnings)."""
    for s in strings(audit, NOT_ASSERTED):
        for sentence in re.split(r"(?<=[.!?;])\s+", s):
            rest = unwarned(sentence)
            if rest.strip():
                yield rest


def locate(candidate, path, what):
    """A file given on the command line: absolute, or relative to the candidate folder
    (cv/audit.yaml) or the working directory (candidate/cv/audit.yaml from the repo).
    Two different files at one relative path are refused."""
    p = Path(path)
    if p.is_absolute():
        hits = [p] if p.is_file() else []
    else:
        hits = [q.resolve() for q in (Path(candidate) / p, Path.cwd() / p) if q.is_file()]
    if not hits:
        raise SystemExit(f"{what} not found: {path} (looked in {candidate} and the working directory)")
    if any(h != hits[0] for h in hits[1:]):
        raise SystemExit(f"ambiguous {what} path {path}: {hits[0]} and {hits[1]} are different files. "
                         "Give a path inside the candidate folder or an absolute path.")
    return hits[0]


def evaluate(candidate, audit_file):
    """(verdict, errors, audit, observations)."""
    c = Path(candidate)
    audit = load_yaml(audit_file)
    errors = []
    if not isinstance(audit, dict):
        return INVALID, ["the audit must be a YAML mapping"], {}, []
    cv = c / str(audit.get("cv") or "")
    if not audit.get("cv") or not cv.is_file():
        return INVALID, [f"'cv' must name the candidate's CV file (inside {c}): {audit.get('cv')!r}"], audit, []
    obs, text, _ = scan(cv)
    flat = norm(text)

    # tied to the confirmed targets
    paths = candidate_paths(c)
    targets = load_yaml(paths["targets"]) if paths["targets"].exists() else {}
    roles_ok = {norm(r) for k in ("lead_titles", "also_search") for r in (targets.get("roles") or {}).get(k) or []}
    markets_ok = {norm(m) for m in targets.get("markets") or []}
    for key, ok in (("roles", roles_ok), ("markets", markets_ok)):
        given = audit.get(key) or []
        if not given:
            errors.append(f"'{key}': list the candidate's confirmed target {key} the audit is judged against")
        for g in given:
            if norm(g) not in ok:
                errors.append(f"'{key}': {g!r} is not in targets.yaml. Confirm targets (onboarding step 2) first")

    profile = load_yaml(paths["profile"]) if paths["profile"].exists() else {}
    known_numbers = numbers_in(text) | numbers_in(" ".join(strings(profile)))
    findings = audit.get("findings") or []
    if not isinstance(findings, list) or not findings:
        errors.append("'findings' must list the audit's findings")
        findings = []
    risks = {o["id"] for o in obs if o["risk"]}
    answered = set()
    covered = set()
    ids = set()
    for n, f in enumerate(findings, 1):
        where = f"finding {f.get('id') or n}" if isinstance(f, dict) else f"finding {n}"
        if not isinstance(f, dict):
            errors.append(f"{where}: must be a mapping")
            continue
        if f.get("id") in ids:
            errors.append(f"{where}: duplicate id")
        ids.add(f.get("id"))
        for key, allowed in (("area", AREAS), ("type", TYPES), ("priority", PRIORITIES), ("decision", DECISIONS)):
            if f.get(key) not in allowed:
                errors.append(f"{where}: '{key}' must be one of {', '.join(allowed)}, not {f.get(key)!r}")
        covered.add(f.get("area"))
        for key in ("section", "finding"):
            if not str(f.get(key) or "").strip():
                errors.append(f"{where}: '{key}' is required (which part of the CV, and what is wrong)")
        quote = str(f.get("quote") or "").strip()
        if quote and norm(quote) not in flat:
            errors.append(f"{where}: quote {quote!r} is not in the CV word for word")
        if f.get("type") == "fact" and not str(f.get("needs_from_candidate") or "").strip():
            errors.append(f"{where}: a fact finding needs 'needs_from_candidate': the question only they can answer")
        if f.get("type") == "editorial":
            for key in ("proposed_change", "rationale"):
                if not str(f.get(key) or "").strip():
                    errors.append(f"{where}: an editorial finding needs '{key}'")
        if f.get("type") == "fact" and f.get("decision") == "accepted" and not str(f.get("answer") or "").strip():
            errors.append(f"{where}: accepted, but the candidate's 'answer' isn't recorded")
        allowed_numbers = known_numbers | numbers_in(str(f.get("answer") or ""))
        made_up = sorted(numbers_in(str(f.get("proposed_change") or "")) - allowed_numbers)
        if made_up:
            errors.append(f"{where}: proposed_change has {', '.join(made_up)}, which is not in the CV, the profile "
                          "or the candidate's answer. Never invent a figure: ask for it in needs_from_candidate")
        for oid in f.get("observed") or []:
            if oid not in {o["id"] for o in obs}:
                errors.append(f"{where}: observed {oid!r} is not something `scan` reports for this CV")
            answered.add(oid)
    no_issues = audit.get("no_issues") or {}
    for area in AREAS:
        if area not in covered and not str(no_issues.get(area) or "").strip():
            errors.append(f"area '{area}' has no finding and no 'no_issues' note saying why")
    for oid in sorted(risks - answered):
        o = next(o for o in obs if o["id"] == oid)
        errors.append(f"observed risk {oid} ({o['text']}) is not answered by any finding's 'observed'")

    layout = audit.get("layout")
    if layout not in ("template", "own"):
        errors.append("'layout' must be 'template' (clean template) or 'own' (their own Word layout)")
    if layout == "own":
        review = audit.get("layout_review") or []
        if not review:
            errors.append("layout 'own' needs a 'layout_review': each observed layout risk, its tradeoff and "
                          "the recommendation")
        reviewed = {r.get("risk") for r in review if isinstance(r, dict)}
        for r in review:
            if not isinstance(r, dict) or not all(str(r.get(k) or "").strip() for k in ("risk", "tradeoff",
                                                                                         "recommendation")):
                errors.append("each layout_review entry needs 'risk', 'tradeoff' and 'recommendation'")
        for o in obs:
            if o["risk"] and o["area"] == "formatting" and o["id"] not in reviewed:
                errors.append(f"layout_review: observed layout risk {o['id']} ({o['text']}) is not reviewed")

    for s in assertions(audit):
        for pattern, what in UNIVERSAL:
            if re.search(pattern, s, re.I):
                errors.append(f"{what} is not supportable, so it can't be in the audit: {s.strip()[:90]!r}")
                break

    if errors:
        return INVALID, errors, audit, obs
    pending = [f for f in findings if f.get("decision") == "open"]
    return (OPEN if pending else READY), [], audit, obs


def show(audit, obs, verdict):
    order = {p: i for i, p in enumerate(PRIORITIES)}
    findings = sorted(audit.get("findings") or [], key=lambda f: (order.get(f.get("priority"), 9),
                                                                   AREAS.index(f.get("area"))))
    print(f"CV audit of {audit['cv']} for {', '.join(audit['roles'])} ({', '.join(audit['markets'])})")
    print(f"[observed] {DISCLAIMER}")
    for o in obs:
        print(f"[observed] {o['id']}: {o['text']}")
    for f in findings:
        kind = "FACT TO CONFIRM" if f["type"] == "fact" else "RECOMMENDATION"
        print(f"\n{f['priority'].upper()} {kind} [{f['area']}] {f['section']} ({f['decision']})")
        print(f"  Finding: {f['finding']}")
        if f.get("proposed_change"):
            print(f"  Proposed: {f['proposed_change']}")
        if f.get("rationale"):
            print(f"  Why: {f['rationale']}")
        if f.get("needs_from_candidate"):
            print(f"  Question for you: {f['needs_from_candidate']}")
    for r in audit.get("layout_review") or []:
        print(f"\nLAYOUT {r['risk']}: {r['tradeoff']} -> {r['recommendation']}")
    if verdict == OPEN:
        print("\nOUTSTANDING (the candidate decides before the neutral CV is approved):")
        for f in findings:
            if f["decision"] == "open":
                print(f"  - {f.get('id')}: {f.get('needs_from_candidate') or f.get('proposed_change')}")
    if verdict == READY:
        print("\nCARRY FORWARD (record in candidate/lessons.md for later tailoring):")
        for f in findings:
            if f["decision"] == "accepted" and f.get("proposed_change"):
                print(f"  - accepted: {f['proposed_change']}")
            if f["decision"] == "unresolved":
                print(f"  - unresolved limitation: {f['finding']}"
                      + (f" (open question: {f['needs_from_candidate']})" if f.get("needs_from_candidate") else ""))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["scan", "check"])
    ap.add_argument("candidate")
    ap.add_argument("file")
    a = ap.parse_args()
    if a.command == "scan":
        obs, _, _ = scan(locate(a.candidate, a.file, "CV"))
        print(f"[observed] {DISCLAIMER}")
        for o in obs:
            print(f"[{'risk' if o['risk'] else 'info'}] {o['id']} ({o['area']}): {o['text']}")
        return 0
    verdict, errors, audit, obs = evaluate(a.candidate, locate(a.candidate, a.file, "audit"))
    for e in errors:
        print(f"[error] {e}")
    if verdict != INVALID:
        show(audit, obs, verdict)
    print(f"VERDICT: {verdict}")
    return EXIT[verdict]


if __name__ == "__main__":
    sys.exit(main())
