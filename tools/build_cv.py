"""Build a tailored CV (.docx) from the candidate's verified profile.

Two modes (chosen in candidate/cv/settings.yaml, or with --mode):

  template  Generate a clean, single-column, ATS-safe CV from profile.yaml.
  own       Keep the candidate's own Word layout; replace only the mapped
            paragraphs (title line, summary, skills lines). Run --inspect first
            to see the paragraph numbers to map.

Every experience bullet must come from profile.yaml. A variant may re-word a
bullet, but any number in the re-worded text must already exist in the profile.
Free text (headline, summary, re-worded bullets, own-layout lines) is also
checked for claims a number check can't see: a never_claim title, "certified"
next to anything that isn't a credential on file, and work-authorisation wording
that isn't the profile's own. The availability line is generated from the
verified fields; any other text must be approved word for word (approved_lines).
The builder refuses anything else. Every summary sentence, re-worded bullet and
own-layout line must also cite the profile facts it rests on and use their words,
or be approved word for word by the candidate (tools/claims.py). That is a
mechanical match, not an understanding of meaning, so the candidate still reviews
the title line and summary at the documents gate.

Usage:
  python tools/build_cv.py <candidate_dir> <variant.yaml> [--mode template|own]
  python tools/build_cv.py <candidate_dir> --inspect
"""
import argparse
import re
import sys
from pathlib import Path

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor, Mm

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import candidate_paths, load_yaml, norm, numbers_in, ym_label  # noqa: E402
import claims  # noqa: E402

NAVY = RGBColor(0x1F, 0x38, 0x64)
DARK = RGBColor(0x22, 0x22, 0x22)
GREY = RGBColor(0x55, 0x55, 0x55)

HEADINGS = {
    "en": {"summary": "PROFILE", "skills": "KEY SKILLS", "experience": "PROFESSIONAL EXPERIENCE",
           "certifications": "CERTIFICATIONS", "education": "EDUCATION", "awards": "AWARDS",
           "languages": "LANGUAGES"},
    "fr": {"summary": "PROFIL", "skills": "COMPÉTENCES CLÉS", "experience": "EXPÉRIENCE PROFESSIONNELLE",
           "certifications": "CERTIFICATIONS", "education": "FORMATION", "awards": "DISTINCTIONS",
           "languages": "LANGUES"},
    "de": {"summary": "PROFIL", "skills": "KERNKOMPETENZEN", "experience": "BERUFSERFAHRUNG",
           "certifications": "ZERTIFIZIERUNGEN", "education": "AUSBILDUNG", "awards": "AUSZEICHNUNGEN",
           "languages": "SPRACHEN"},
    "ar": {"summary": "نبذة مهنية", "skills": "المهارات الرئيسية", "experience": "الخبرة المهنية",
           "certifications": "الشهادات", "education": "التعليم", "awards": "الجوائز",
           "languages": "اللغات"},
}
DEFAULT_SECTIONS = ["summary", "skills", "experience", "certifications", "education", "awards", "languages"]


class FactError(Exception):
    pass


# ---------------------------------------------------------------- validation
def resolve_experience(profile, variant):
    """Return the list of roles to print, each with validated bullets."""
    roles = profile.get("experience") or []
    if not variant.get("experience"):
        return [dict(r, bullets=list(r.get("bullets") or [])) for r in roles]

    chosen = []
    for spec in variant["experience"]:
        match = [r for r in roles if r.get("employer") == spec.get("employer")
                 and (not spec.get("title") or r.get("title") == spec.get("title"))]
        if not match:
            raise FactError(f"Variant names a role not in profile.yaml: {spec.get('employer')} / {spec.get('title')}")
        role = match[0]
        src = role.get("bullets") or []
        role_numbers = set().union(*(numbers_in(x) for x in src)) if src else set()
        bullets = []

        def source(i):
            if not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(src):
                raise FactError(f"Bullet index {i!r} out of range for {role['employer']} "
                                f"(it has {len(src)} bullets: 0–{len(src) - 1})")
            return src[i]

        for b in spec.get("bullets", list(range(len(src)))):
            if isinstance(b, int) and not isinstance(b, bool):
                bullets.append(source(b))
            elif isinstance(b, dict) and "from" in b and "text" in b:
                base = source(b["from"])
                # A re-wording may only use numbers from its own source bullet
                # (or, at most, another bullet of the same role). Never from the
                # rest of the profile: a phone number or salary is not a fact
                # about the work.
                new_numbers = numbers_in(b["text"]) - numbers_in(base) - role_numbers
                if new_numbers:
                    raise FactError(
                        f"Re-worded bullet uses numbers that are not in that role's bullets "
                        f"{sorted(new_numbers)}: {b['text']!r}")
                check_claims(profile, b["text"], f"Re-worded bullet for {role['employer']}")
                bullets.append(b["text"])
            elif isinstance(b, str):
                if b not in src:
                    raise FactError(f"Bullet text not in profile for {role['employer']}: {b!r}. "
                                    "Use an index, or {from: <index>, text: <re-wording>}.")
                bullets.append(b)
            else:
                raise FactError(f"Unrecognised bullet spec: {b!r}")
        chosen.append(dict(role, bullets=bullets))
    return chosen


# Headline parts are separated by these. Each part is checked on its own.
PRIMARY_SEPARATORS = re.compile(r"\s*(?:\||•|·|—|–|,)\s*")
# Inside a part that isn't itself a known phrase, these join several items
# ("RAID & Governance Reporting", "Arabic/English", "X and Y"): each item is checked.
SECONDARY_SEPARATORS = re.compile(r"\s*(?:/|&|\+)\s*|\s+and\s+", re.IGNORECASE)
CERT_SUFFIX = re.compile(r"[\s-]+(?:certified|certification|certificate|holder)$")
CERT_WORD = re.compile(r"\bcertifi(?:ed|cation|cations|cate|cates)\b")
FILLER = {"in", "as", "a", "an", "the", "of", "for"}
# Work-authorisation claims. These can't be checked word by word, so free text
# may only carry one when it is the profile's own wording (work_authorization
# notes) or a line the candidate approved word for word (approved_lines).
# This is a TOPIC list, not a phrase list: any sentence that so much as mentions
# a visa, permit, sponsorship, residency, leave to remain, settled status,
# citizenship, nationality or passport is refused unless it is that wording.
AUTH_CLAIM = re.compile(
    r"\bvisas?\b|\bpermits?\b|\bsponsorship\b|\bvisa[- ]sponsor|\bresiden(?:cy|ce|t|ts|tial status)\b|"
    r"\bleave to (?:remain|enter)\b|\bsettled status\b|\bpre-?settled\b|\bILR\b|"
    r"\bcitizens?(?:hip)?\b|\bnationality\b|\bnaturali[sz]ed\b|\bpassports?\b|\bgreen card\b|"
    r"\bimmigration\b|\bwork authori[sz]ation\b|"
    r"right to (?:work|live|reside)|authori[sz]ed to work|authori[sz]ation to work|"
    r"eligib(?:le|ility) to work|entitled to work|\bunrestricted\b|\bworldwide\b|"
    r"work anywhere|any country", re.IGNORECASE)
def _words_of(text):
    return re.findall(r"\w+", norm(text))


def _auth_sentence_ok(sent, notes, approved):
    """A sentence that mentions work authorisation passes only as a WHOLE sentence:
    - the same words, in the same order, as a work_authorization note (punctuation
      between words may differ: "visa, no sponsorship" matches "visa: no sponsorship"), or
    - exactly an approved_lines entry.
    Nothing may be added to it ("..., including for jobs in the United States" would
    extend the claim to another country), so unrelated text such as availability
    belongs in a separate sentence."""
    core = norm(sent).rstrip(".;!? ")
    if core in {norm(a).rstrip(".;!? ") for a in approved}:
        return True
    words = _words_of(core)
    return bool(words) and any(words == _words_of(n) for n in notes)


def allowed_titles(profile):
    titles = list(profile.get("lead_titles") or [])
    titles += [r.get("title") for r in profile.get("experience") or [] if r.get("title")]
    return [t for t in titles if t]


def credential_vocabulary(profile):
    """Names a certification claim may refer to: certification names, the part in
    brackets ("PMP"), the name without brackets, and short names."""
    words = set()
    for c in profile.get("certifications") or []:
        name = c.get("name") or ""
        if name:
            words.add(norm(name))
            words.update(norm(s) for s in re.findall(r"\(([^)]+)\)", name))   # "… (PMP)" -> "pmp"
            words.add(norm(re.sub(r"\s*\([^)]*\)", "", name)))
        if c.get("short_name"):
            words.add(norm(c["short_name"]))
    words.discard("")
    return words


def headline_vocabulary(profile):
    """Every phrase a headline part may be: titles the candidate may use,
    certification names and short names ("PMP"), skills, languages, and the
    candidate-approved headline_extras."""
    words = set(norm(t) for t in allowed_titles(profile))
    words |= credential_vocabulary(profile)
    for items in (profile.get("skills") or {}).values():
        words.update(norm(s) for s in items or [])
    words.update(norm(l.get("language")) for l in profile.get("languages") or [] if l.get("language"))
    words.update(norm(x) for x in profile.get("headline_extras") or [])
    words.discard("")
    return words


def _known(part, vocab, creds):
    p = norm(part.replace("®", "").replace("™", ""))
    if CERT_SUFFIX.search(p):               # "X Certified" only for a real credential X
        return CERT_SUFFIX.sub("", p) in creds
    return p in vocab


def _words(text):
    t = norm(re.sub(r"[()®™]", " ", text))
    return re.findall(r"[\w+#&/]+(?:\.[\w+#&/]+)*", t.replace("-", " "))


def check_claims(profile, text, where):
    """Claims in free text (headline, summary, re-worded bullets, own-layout lines)
    that a number check can't catch:
    - a never_claim title anywhere;
    - "certified" / "certification" next to anything that isn't a credential in profile.yaml;
    - a work-authorisation claim that isn't the profile's own wording or an approved line."""
    if not text:
        return
    low = norm(text)
    for bad in profile.get("never_claim_titles") or []:
        if bad and re.search(rf"(?<!\w){re.escape(norm(bad))}(?!\w)", low):
            raise FactError(f"{where} claims a title the candidate never held: {bad!r}")

    creds = credential_vocabulary(profile)
    words = _words(text)
    for i, w in enumerate(words):
        if not CERT_WORD.fullmatch(w):
            continue
        before = words[max(0, i - 8):i]
        after = [x for x in words[i + 1:i + 10]]
        while after and after[0] in FILLER:
            after = after[1:]
        ok = any(" ".join(before[j:]) in creds for j in range(len(before))) or \
            any(" ".join(after[:j]) in creds for j in range(1, len(after) + 1))
        if not ok:
            context = " ".join(before[-3:] + [w] + after[:3])
            raise FactError(f"{where} claims a certification that is not in profile.yaml: {context!r}. "
                            f"Certifications on file: {sorted(creds) or 'none'}")

    if AUTH_CLAIM.search(text):
        notes = [w["note"] for w in profile.get("work_authorization") or [] if w.get("note")]
        approved = list(profile.get("approved_lines") or [])
        sentences = [norm(s) for s in re.split(r"(?<=[.;!?])\s+|\s+[|•]\s+", text) if s.strip()]
        for sent in sentences:
            if AUTH_CLAIM.search(sent) and not _auth_sentence_ok(sent, notes, approved):
                raise FactError(
                    f"{where} makes a work-authorisation claim that is not the profile's wording: {sent!r}. "
                    "Use the work_authorization note as written, as a sentence of its own (put "
                    "availability or anything else in a separate sentence), or have the candidate approve "
                    "the exact sentence in profile.yaml approved_lines.")


def default_availability_line(profile, variant):
    """The second header line, generated from verified fields."""
    private = profile.get("private", {}) or {}
    ident = profile.get("identity", {}) or {}
    include_private = set(variant.get("include_private") or [])
    bits = [wa["note"] for wa in profile.get("work_authorization") or [] if wa.get("note")]
    av = profile.get("availability", {}) or {}
    if av.get("notice_period"):
        bits.append(f"Notice: {av['notice_period']}")
    if "date_of_birth" in include_private and private.get("date_of_birth"):
        bits.append(f"DOB: {private['date_of_birth']}")
    if "nationality" in include_private and ident.get("nationality"):
        bits.append(f"Nationality: {ident['nationality']}")
    return "  •  ".join(bits)


def check_availability_line(profile, variant):
    """availability_line may only be left out (null = generated, "" = no line) or
    be text the candidate approved word for word in profile.yaml approved_lines.
    Editing approved text afterwards no longer matches, so it needs approval again."""
    line = variant.get("availability_line")
    if line is None or not str(line).strip():
        return
    if norm(line) == norm(default_availability_line(profile, variant)):
        return
    if norm(line) in {norm(x) for x in profile.get("approved_lines") or []}:
        return
    raise FactError(f"availability_line {line!r} is not generated from work_authorization/availability and "
                    "is not in profile.yaml approved_lines. Leave it out (it is generated from the verified "
                    "fields) or have the candidate approve this exact text.")


def check_free_text(profile, variant):
    check_claims(profile, variant.get("title") or "", "Title line")
    check_claims(profile, variant.get("summary") or "", "Summary")
    for key, text in (variant.get("own_lines") or {}).items():
        check_claims(profile, text or "", f"own_lines.{key}")
    check_availability_line(profile, variant)


def check_title(profile, variant):
    """Every part of the headline must be a verified fact:
    - the FIRST part: a lead_title or a title actually held;
    - every other part: a title, certification, skill, language or headline_extra;
    - no never_claim title anywhere, and no number that isn't a fact."""
    title = (variant.get("title") or "").strip()
    for bad in profile.get("never_claim_titles") or []:
        if bad and bad.lower() in title.lower():
            raise FactError(f"Title line claims a title the candidate never held: {bad!r}")
    if not title:
        return
    extra = numbers_in(title) - fact_numbers(profile)
    if extra:
        raise FactError(f"Title line contains numbers that are not facts in profile.yaml: {sorted(extra)}")

    parts = [p for p in PRIMARY_SEPARATORS.split(title) if p.strip()]
    allowed = allowed_titles(profile)
    if norm(parts[0]) not in {norm(t) for t in allowed}:
        raise FactError(f"Title line starts with {parts[0]!r}, which is not in lead_titles or a title held "
                        f"in experience. Allowed: {allowed}")
    vocab = headline_vocabulary(profile)
    creds = credential_vocabulary(profile)
    for part in parts[1:]:
        if _known(part, vocab, creds):
            continue
        for item in (i for i in SECONDARY_SEPARATORS.split(part) if i.strip()):
            if not _known(item, vocab, creds):
                raise FactError(
                    f"Title line part {item.strip()!r} is not a verified fact. A headline part must be a "
                    "lead title, a title held, a certification, a skill or language from profile.yaml, "
                    "or a phrase the candidate approved in headline_extras.")


def fact_numbers(profile):
    """Numbers that are facts about the candidate's work and credentials:
    experience bullets and dates, tenure, awards, certifications, education and
    right-to-work. Deliberately NOT the phone number, salary or private fields."""
    parts = list(profile.get("tenure_statements") or [])
    parts += [str(a) for a in profile.get("awards") or []]
    for r in profile.get("experience") or []:
        parts += list(r.get("bullets") or []) + [str(r.get("start", "")), str(r.get("end", ""))]
    for c in profile.get("certifications") or []:
        parts += [str(v) for v in c.values()]
    for e in profile.get("education") or []:
        parts += [str(e.get(k, "")) for k in ("degree", "grade", "start_year", "end_year", "notes")]
    for w in profile.get("work_authorization") or []:
        parts += [str(w.get("valid_until", "")), str(w.get("note", ""))]
    return set().union(*(numbers_in(p) for p in parts)) if parts else set()


def check_summary_numbers(profile, variant):
    extra = numbers_in(variant.get("summary", "")) - fact_numbers(profile)
    if extra:
        raise FactError(f"Summary contains numbers that are not facts in profile.yaml "
                        f"(experience, tenure, awards, certifications, education): {sorted(extra)}")


def check_own_lines(profile, variant):
    """Own-layout mode: the free-text lines get the same checks as template mode."""
    known = fact_numbers(profile)
    for key, text in (variant.get("own_lines") or {}).items():
        extra = numbers_in(text) - known
        if extra:
            raise FactError(f"own_lines.{key} contains numbers that are not facts in profile.yaml: {sorted(extra)}")
        for bad in profile.get("never_claim_titles") or []:
            if bad and bad.lower() in text.lower():
                raise FactError(f"own_lines.{key} claims a title the candidate never held: {bad!r}")



def validate(profile, variant):
    """Every rule check a variant must pass before a CV is built (and again in verify_cv.py).
    Evidence for free-text claims is checked separately (check_evidence): it needs the
    candidate's review ledger. The checks run on the text the builder prints,
    worked out from the variant afresh; the variant itself is never changed."""
    try:
        variant = claims.rendered(variant)
    except claims.ClaimError as e:
        raise FactError(str(e))
    check_title(profile, variant)
    check_summary_numbers(profile, variant)
    check_own_lines(profile, variant)
    check_free_text(profile, variant)
    resolve_experience(profile, variant)  # validate even in own mode


def check_evidence(candidate_dir, profile, variant):
    """Every summary sentence, re-worded bullet and own-layout line must cite profile
    facts that contain its words, or be approved word for word by the candidate
    (tools/claims.py). A rule check passing is not evidence that a claim is true."""
    try:
        still_open = claims.open_claims(candidate_dir, profile, variant)
    except claims.ClaimError as e:
        raise FactError(str(e))
    if still_open:
        raise FactError(claims.describe_open(still_open))


# ---------------------------------------------------------------- template mode
def para(d, text, size=9.5, bold=False, italic=False, color=DARK, align=None, space_after=3, style=None):
    p = d.add_paragraph(style=style)
    if align:
        p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.space_before = Pt(0)
    r = p.add_run(text)
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.italic = italic
    r.font.color.rgb = color
    return p


def heading(d, text):
    p = para(d, text, size=10.5, bold=True, color=NAVY, space_after=2)
    p.paragraph_format.space_before = Pt(8)
    p.style = d.styles["CV Section"]
    return p


def ensure_styles(d):
    styles = d.styles
    for name in ("CV Name", "CV Title", "CV Contact", "CV Section", "CV Role", "CV Meta", "CV Body"):
        if name not in [s.name for s in styles]:
            styles.add_style(name, 1)  # paragraph style; read by docx_to_pdf.py
    normal = styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(9.5)


def build_template(profile, variant, out_path):
    lang = variant.get("language", "en")
    H = HEADINGS.get(lang, HEADINGS["en"])
    d = docx.Document()
    ensure_styles(d)
    for s in d.sections:
        s.page_width, s.page_height = Mm(210), Mm(297)
        s.left_margin = s.right_margin = Mm(16)
        s.top_margin = s.bottom_margin = Mm(13)
    rtl = lang == "ar"
    center = WD_ALIGN_PARAGRAPH.CENTER

    ident = profile.get("identity", {})
    private = profile.get("private", {}) or {}
    include_private = set(variant.get("include_private") or [])

    if "photo" in include_private and private.get("photo_path"):
        photo = Path(variant["_candidate_dir"]) / private["photo_path"] if not Path(private["photo_path"]).is_absolute() else Path(private["photo_path"])
        if photo.exists():
            p = d.add_paragraph()
            p.alignment = center
            p.add_run().add_picture(str(photo), width=Mm(25))

    p = para(d, ident.get("cv_name") or ident.get("full_name", ""), size=17, bold=True, color=NAVY, align=center, space_after=2)
    p.style = d.styles["CV Name"]
    p = para(d, variant.get("title", ""), size=10.5, color=NAVY, align=center, space_after=2)
    p.style = d.styles["CV Title"]

    loc = ", ".join(x for x in [ident.get("city"), ident.get("country")] if x)
    contact = "  •  ".join(x for x in [loc, ident.get("phone"), ident.get("email"), ident.get("linkedin_url"), ident.get("portfolio_url")] if x)
    p = para(d, contact, size=8.8, align=center, space_after=1)
    p.style = d.styles["CV Contact"]

    line2 = variant.get("availability_line")
    if line2 is None:
        line2 = default_availability_line(profile, variant)
    if line2:
        p = para(d, line2, size=8.8, bold=True, color=NAVY, align=center, space_after=4)
        p.style = d.styles["CV Contact"]

    for section in variant.get("sections") or DEFAULT_SECTIONS:
        if section == "summary" and variant.get("summary"):
            heading(d, H["summary"])
            p = para(d, variant["summary"], space_after=4)
            p.style = d.styles["CV Body"]
        elif section == "skills":
            skills = profile.get("skills") or {}
            order = variant.get("skills_order") or list(skills.keys())
            highlight = variant.get("skills_highlight") or {}
            lines = []
            for cat in order:
                items = skills.get(cat) or []
                chosen = highlight.get(cat) if isinstance(highlight, dict) and highlight.get(cat) else items
                unknown = [s for s in chosen if s not in items]
                if unknown:
                    raise FactError(f"skills_highlight lists skills not in profile ({cat}): {unknown}")
                if chosen:
                    lines.append((cat.replace("_", " ").title(), ", ".join(chosen)))
            if lines:
                heading(d, H["skills"])
                for label, text in lines:
                    p = d.add_paragraph(style=d.styles["CV Body"])
                    p.paragraph_format.space_after = Pt(2)
                    r = p.add_run(f"{label}: ")
                    r.font.bold, r.font.size, r.font.color.rgb = True, Pt(9.5), NAVY
                    r = p.add_run(text)
                    r.font.size, r.font.color.rgb = Pt(9.5), DARK
        elif section == "experience":
            roles = resolve_experience(profile, variant)
            if roles:
                heading(d, H["experience"])
            for r in roles:
                p = para(d, f"{r.get('title', '')} — {r.get('employer', '')}", size=10, bold=True, space_after=0)
                p.style = d.styles["CV Role"]
                p.paragraph_format.space_before = Pt(5)
                meta = "  |  ".join(x for x in [r.get("location"), f"{ym_label(r.get('start'))} – {ym_label(r.get('end'))}"] if x)
                if r.get("employer_description"):
                    meta += f"  |  {r['employer_description']}"
                p = para(d, meta, size=8.8, italic=True, color=GREY, space_after=2)
                p.style = d.styles["CV Meta"]
                for b in r["bullets"]:
                    p = d.add_paragraph(style="List Bullet")
                    p.paragraph_format.space_after = Pt(1.5)
                    run = p.add_run(b)
                    run.font.size = Pt(9.5)
        elif section == "certifications" and profile.get("certifications"):
            certs = [c for c in profile["certifications"] if c.get("name")]
            if certs:
                heading(d, H["certifications"])
                for c in certs:
                    bits = [c["name"]]
                    if c.get("issuer"):
                        bits.append(c["issuer"])
                    if c.get("credential_id"):
                        bits.append(f"ID {c['credential_id']}")
                    span = " – ".join(x for x in [ym_label(c.get("issued")), ym_label(c.get("expires"))] if x)
                    if span:
                        bits.append(span)
                    p = d.add_paragraph(style="List Bullet")
                    p.add_run(" · ".join(bits)).font.size = Pt(9.5)
        elif section == "education" and profile.get("education"):
            eds = [e for e in profile["education"] if e.get("degree")]
            if eds:
                heading(d, H["education"])
                for e in eds:
                    p = para(d, e["degree"] + (f" — {e['grade']}" if e.get("grade") else ""), size=10, bold=True, space_after=0)
                    p.style = d.styles["CV Role"]
                    years = " – ".join(x for x in [str(e.get("start_year") or ""), str(e.get("end_year") or "")] if x)
                    p = para(d, "  |  ".join(x for x in [e.get("institution"), e.get("location"), years] if x),
                             size=8.8, italic=True, color=GREY, space_after=2)
                    p.style = d.styles["CV Meta"]
                    if e.get("notes"):
                        p = d.add_paragraph(style="List Bullet")
                        p.add_run(e["notes"]).font.size = Pt(9.5)
        elif section == "awards" and profile.get("awards"):
            heading(d, H["awards"])
            for a in profile["awards"]:
                p = d.add_paragraph(style="List Bullet")
                p.add_run(str(a)).font.size = Pt(9.5)
        elif section == "languages" and profile.get("languages"):
            langs = [l for l in profile["languages"] if l.get("language")]
            if langs:
                heading(d, H["languages"])
                p = para(d, "  |  ".join(f"{l['language']} ({l.get('level', '')})" for l in langs), space_after=2)
                p.style = d.styles["CV Body"]

    if rtl:
        for p in d.paragraphs:
            p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.RIGHT if p.alignment != center else center
    d.core_properties.author = ident.get("full_name", "")
    d.core_properties.title = "Curriculum Vitae"
    d.save(out_path)


# ---------------------------------------------------------------- own-layout mode
def set_text_keep_format(p, text):
    runs = p.runs
    if not runs:
        p.add_run(text)
        return
    runs[0].text = text
    for r in runs[1:]:
        r.text = ""


def build_own(profile, variant, settings, candidate_dir, out_path):
    src = Path(candidate_dir) / settings["own_template"]
    d = docx.Document(src)
    paras = d.paragraphs
    mapping = settings.get("own_mapping") or {}
    if "title" in mapping and variant.get("title"):
        set_text_keep_format(paras[mapping["title"]], variant["title"])
    if "summary" in mapping and variant.get("summary"):
        idx = mapping["summary"]
        idx = idx if isinstance(idx, list) else [idx]
        set_text_keep_format(paras[idx[0]], variant["summary"])
        for extra in idx[1:]:
            set_text_keep_format(paras[extra], "")
    for i, key in (mapping.get("lines") or {}).items():
        if key in (variant.get("own_lines") or {}):
            set_text_keep_format(paras[int(i)], variant["own_lines"][key])
    d.save(out_path)


def inspect(candidate_dir):
    settings = load_yaml(candidate_paths(candidate_dir)["cv_settings"])
    if not settings.get("own_template"):
        sys.exit("Set own_template in candidate/cv/settings.yaml first.")
    d = docx.Document(Path(candidate_dir) / settings["own_template"])
    for i, p in enumerate(d.paragraphs):
        if p.text.strip():
            print(f"{i:3d} [{p.style.name}] {p.text[:110]}")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("candidate_dir")
    ap.add_argument("variant", nargs="?")
    ap.add_argument("--mode", choices=["template", "own"])
    ap.add_argument("--inspect", action="store_true", help="own mode: list the paragraphs of your Word CV")
    a = ap.parse_args()

    if a.inspect:
        inspect(a.candidate_dir)
        return
    if not a.variant:
        ap.error("variant file required")

    paths = candidate_paths(a.candidate_dir)
    profile = load_yaml(paths["profile"])
    variant = load_yaml(a.variant)
    settings = load_yaml(paths["cv_settings"]) if paths["cv_settings"].exists() else {}
    mode = a.mode or settings.get("mode", "template")

    try:
        validate(profile, variant)
        check_evidence(a.candidate_dir, profile, variant)
        # What gets printed is derived from the same variant object the checks just
        # read, after they ran: the checked claims and the printed text can't differ.
        variant = claims.rendered(variant)
    except (FactError, claims.ClaimError) as e:
        sys.exit(f"REFUSED: {e}")
    variant["_candidate_dir"] = a.candidate_dir

    paths["out"].mkdir(parents=True, exist_ok=True)
    name = (profile.get("identity", {}).get("cv_name") or profile.get("identity", {}).get("full_name") or "Candidate")
    stem = variant.get("out") or f"{name.replace(' ', '_')}_CV_{variant.get('key', Path(a.variant).stem)}"
    out = paths["out"] / f"{stem}.docx"
    try:
        if mode == "own":
            build_own(profile, variant, settings, a.candidate_dir, out)
        else:
            build_template(profile, variant, out)
    except FactError as e:
        sys.exit(f"REFUSED: {e}")
    print(f"wrote {out}  (mode={mode})")


if __name__ == "__main__":
    main()
