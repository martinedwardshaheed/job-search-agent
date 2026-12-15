"""build_cv.py must refuse anything that is not a verified fact."""
import pytest

import build_cv
from build_cv import FactError
from conftest import run_tool, write_variant

NW = "Northwind Telecom"


def check(profile, variant):
    build_cv.check_title(profile, variant)
    build_cv.check_summary_numbers(profile, variant)
    build_cv.check_own_lines(profile, variant)
    return build_cv.resolve_experience(profile, variant)


# --------------------------------------------------------------- refusals
@pytest.mark.parametrize("title", [
    "Chief Technology Officer | Strategy",     # never held, not a lead title
    "Business Analyst | Requirements",         # explicitly in never_claim_titles
    "PMO Analyst | Business Analyst",          # never_claim anywhere in the line
])
def test_refuses_invented_title(profile, title):
    with pytest.raises(FactError):
        check(profile, {"title": title})


def test_refuses_invented_number_in_summary(profile):
    with pytest.raises(FactError, match="Summary"):
        check(profile, {"title": "PMO Analyst", "summary": "Led a team of 40 people."})


def test_phone_and_salary_digits_are_not_facts(profile):
    # The sample phone contains 50 and 000; the salary ask is 14000.
    with pytest.raises(FactError):
        check(profile, {"title": "PMO Analyst", "summary": "Delivered 50 projects."})
    with pytest.raises(FactError):
        check(profile, {"title": "PMO Analyst", "summary": "Saved 14000 a month."})


def test_refuses_reworded_bullet_with_new_number(profile):
    with pytest.raises(FactError, match="Re-worded"):
        check(profile, {"experience": [{"employer": NW, "bullets": [
            {"from": 0, "text": "Managed 50 projects end to end."}]}]})


@pytest.mark.parametrize("index", [9, -1, "0", True])
def test_refuses_out_of_range_or_bad_index(profile, index):
    with pytest.raises(FactError, match="out of range"):
        check(profile, {"experience": [{"employer": NW, "bullets": [{"from": index, "text": "x"}]}]})
    with pytest.raises(FactError):
        check(profile, {"experience": [{"employer": NW, "bullets": [index]}]})


def test_refuses_bullet_text_not_in_profile(profile):
    with pytest.raises(FactError, match="not in profile"):
        check(profile, {"experience": [{"employer": NW, "bullets": ["Owned a 2M budget."]}]})


def test_refuses_unknown_role(profile):
    with pytest.raises(FactError, match="not in profile"):
        check(profile, {"experience": [{"employer": "Imaginary Corp", "bullets": [0]}]})


def test_refuses_invented_number_in_own_lines(profile):
    with pytest.raises(FactError, match="own_lines"):
        check(profile, {"title": "PMO Analyst", "own_lines": {"skills_line": "Led 99 releases"}})


def test_refuses_skill_not_in_profile(cand):
    v = write_variant(cand, "bad_skill", {"key": "bad_skill", "title": "PMO Analyst",
                                          "skills_highlight": {"tools": ["SAP"]}})
    code, out = run_tool("tools/build_cv.py", cand, v)
    assert code != 0 and "REFUSED" in out


# --------------------------------------------------------------- allowed
def test_allows_verified_content(profile):
    roles = check(profile, {
        "title": "PMO Specialist · Governance reporting",            # a title held + a skill
        "summary": "4 years 7 months in dedicated PMO roles.",       # tenure statement
        "experience": [{"employer": NW, "bullets": [
            0, {"from": 3, "text": "Automated status reporting, cutting manual effort by about 25%."}]}],
    })
    assert len(roles[0]["bullets"]) == 2


def test_reworded_bullet_may_reuse_its_own_number(profile):
    check(profile, {"experience": [{"employer": NW, "bullets": [
        {"from": 0, "text": "Ran RAID logs across 8 transformation projects."}]}]})


def test_builds_the_example_variants(cand):
    for name in ("neutral", "example_variant"):
        code, out = run_tool("tools/build_cv.py", cand, cand / "cv" / "variants" / f"{name}.yaml")
        assert code == 0, out
        assert "wrote" in out


# --------------------------------------------------------------- headline (issue #2)
@pytest.mark.parametrize("title", [
    "PMO Analyst | Head of Delivery",               # second part never held
    "PMO Analyst, Director of Transformation",      # comma-separated part
    "Head of Delivery | PMO Analyst",               # first part never held
    "PMO Analyst | Business Analyst",               # never_claim_titles
    "PMO Analyst and Head of PMO",                  # "and" inside a part
    "PMO Analyst | RAID & Head of PMO",             # "&" inside a part
    "PMO Analyst | 12 years experience",            # number that isn't a fact
])
def test_headline_refuses_unverified_parts(profile, title):
    with pytest.raises(FactError):
        build_cv.check_title(profile, {"title": title})


@pytest.mark.parametrize("title", [
    "PMO Analyst | PMP | Power BI",                                     # cert short name + skill
    "PMO Analyst | Project Management Professional (PMP)",              # full cert name
    "PMO Analyst | PMP Certified",                                      # short name + "Certified"
    "PMO Analyst | Arabic/English/French",                              # languages
    "PMO Specialist · Governance reporting",                            # title held + skill
    "PMO Analyst | Power BI Dashboards",                                # headline_extras
])
def test_headline_allows_verified_parts(profile, title):
    build_cv.check_title(profile, {"title": title})


def test_headline_extras_unlock_an_approved_phrase(profile):
    with pytest.raises(FactError):
        build_cv.check_title(profile, {"title": "PMO Analyst | Steering Committee Reporting"})
    profile["headline_extras"] = ["Steering Committee Reporting"]
    build_cv.check_title(profile, {"title": "PMO Analyst | Steering Committee Reporting"})


def test_headline_number_must_be_a_fact(profile):
    build_cv.check_title(profile, {"title": "PMO Analyst | PMP"})
    profile["headline_extras"] = ["7 years in telecom"]          # 7 is a tenure fact
    build_cv.check_title(profile, {"title": "PMO Analyst | 7 years in telecom"})


# --------------------------------------------------------------- issue #4: unsupported claims
@pytest.mark.parametrize("field,value,msg", [
    ("title", "PMO Analyst | Jira Certified", "Title line"),                        # a skill, not a credential
    ("summary", "Programme Manager with executive hiring authority.", "never held"),  # never_claim title
    ("availability_line", "Unrestricted right to work worldwide", "availability_line"),
])
def test_issue4_claims_each_refused_independently(profile, field, value, msg):
    with pytest.raises(FactError, match=msg):
        build_cv.validate(profile, {"title": "PMO Analyst", field: value})


@pytest.mark.parametrize("text", [
    "PMO professional, Jira certified.",
    "Holds a certification in Power BI.",
    "PMP and Jira certified analyst.",
])
def test_refuses_certification_claim_for_non_credential(profile, text):
    with pytest.raises(FactError, match="certification"):
        build_cv.validate(profile, {"title": "PMO Analyst", "summary": text})


def test_refuses_never_claim_title_in_reworded_bullet(profile):
    with pytest.raises(FactError, match="never held"):
        check(profile, {"experience": [{"employer": NW, "bullets": [
            {"from": 2, "text": "As Programme Manager, prepared governance packs for steering committees."}]}]})


@pytest.mark.parametrize("text", [
    "PMO professional with unrestricted right to work in the EU.",
    "Eligible to work in any country.",
])
def test_refuses_unverified_work_authorisation_in_summary(profile, text):
    with pytest.raises(FactError, match="work-authorisation"):
        build_cv.validate(profile, {"title": "PMO Analyst", "summary": text})


@pytest.mark.parametrize("title,summary", [
    ("PMO Analyst | PMP Certified", "PMP-certified PMO professional."),
    ("PMO Analyst | Project Management Professional (PMP) Certified", "Certified Project Management Professional."),
    ("PMO Analyst", "Holds the PMP certification (PMI)."),
])
def test_real_credentials_still_pass(profile, title, summary):
    build_cv.validate(profile, {"title": title, "summary": summary})


def test_verified_work_authorisation_still_renders(profile, cand):
    note = profile["work_authorization"][0]["note"]
    build_cv.validate(profile, {"title": "PMO Analyst", "summary": f"PMO professional. {note}."})
    v = write_variant(cand, "wa", {"key": "wa", "title": "PMO Analyst", "summary": [
        {"text": "PMO professional.", "facts": ["experience.0.title", "certifications.0"]}]})
    code, out = run_tool("tools/build_cv.py", cand, v)
    assert code == 0, out
    import docx
    text = "\n".join(p.text for p in docx.Document(out.split("wrote ")[1].split("  (")[0]).paragraphs)
    assert note in text


def test_availability_override_needs_exact_approval(profile):
    line = "Dubai-based, family visa (no sponsorship needed) · available immediately"
    with pytest.raises(FactError, match="approved_lines"):
        build_cv.validate(profile, {"title": "PMO Analyst", "availability_line": line})
    profile["approved_lines"] = [line]
    build_cv.validate(profile, {"title": "PMO Analyst", "availability_line": line})
    # editing the approved text invalidates the approval
    with pytest.raises(FactError, match="approved_lines"):
        build_cv.validate(profile, {"title": "PMO Analyst", "availability_line": line + ", worldwide"})
    # leaving it out (generated) or blank (no line) is always fine
    build_cv.validate(profile, {"title": "PMO Analyst", "availability_line": None})
    build_cv.validate(profile, {"title": "PMO Analyst", "availability_line": ""})


def test_approved_authorisation_sentence_in_summary(profile):
    s = "Holds permanent resident status in the UAE."
    with pytest.raises(FactError):
        build_cv.validate(profile, {"title": "PMO Analyst", "summary": s})
    profile["approved_lines"] = [s]
    build_cv.validate(profile, {"title": "PMO Analyst", "summary": "PMO professional. " + s})


@pytest.mark.parametrize("field,value", [
    ("title", "PMO Analyst | Jira Certified"),
    ("summary", "Programme Manager with executive hiring authority."),
    ("availability_line", "Unrestricted right to work worldwide"),
])
def test_issue4_pipeline_fails_at_build(cand, field, value):
    import yaml
    data = yaml.safe_load((cand / "cv" / "variants" / "example_variant.yaml").read_text(encoding="utf-8"))
    data[field] = value
    v = write_variant(cand, "bad", data)
    code, out = run_tool("tools/build_cv.py", cand, v)
    assert code != 0 and "REFUSED" in out


# ------------------------------------- issue #10: work-permit topics, not phrases
ISSUE10_SLIPPED = [
    "PMO Analyst holding a UAE Golden Visa.",
    "PMO Analyst with indefinite leave to remain in the UK.",
    "PMO Analyst. Holds settled status in the UK and needs no permit.",
    "PMO Analyst. Will never need visa sponsorship in the US.",
]
ISSUE10_ALREADY_REFUSED = [
    "PMO Analyst with the right to work worldwide.",
    "PMO Analyst holding an EU passport.",
    "PMO Analyst. Green card holder.",
    "PMO Analyst, authorised to work in the UK.",
]
OTHER_TOPICS = [
    "UK citizen based in Dubai.",
    "Nationality: British.",
    "UAE resident with a residence permit.",
    "Holds UAE residency.",
    "Dubai-based on a family visa: no sponsorship required in the US either.",  # note + an extension
]


@pytest.mark.parametrize("text", ISSUE10_SLIPPED + ISSUE10_ALREADY_REFUSED + OTHER_TOPICS)
def test_any_work_permit_topic_in_summary_is_refused(profile, text):
    with pytest.raises(FactError, match="work-authorisation"):
        build_cv.validate(profile, {"title": "PMO Analyst", "summary": text})


@pytest.mark.parametrize("text", ISSUE10_SLIPPED)
def test_work_permit_topic_refused_in_every_free_text_field(profile, text):
    with pytest.raises(FactError, match="work-authorisation"):
        build_cv.check_claims(profile, text, "Title line")
    with pytest.raises(FactError, match="work-authorisation"):
        build_cv.validate(profile, {"title": "PMO Analyst", "own_lines": {"tagline": text}})
    with pytest.raises(FactError, match="work-authorisation"):
        build_cv.validate(profile, {"title": "PMO Analyst", "experience": [{"employer": NW, "bullets": [
            {"from": 2, "text": "Prepared governance packs for steering committees. " + text}]}]})


@pytest.mark.parametrize("text", ISSUE10_SLIPPED)
def test_work_permit_sentence_passes_once_approved_word_for_word(profile, text):
    profile["approved_lines"] = [text.split(". ")[-1]]
    build_cv.validate(profile, {"title": "PMO Analyst", "summary": text})


@pytest.mark.parametrize("text", [
    "Dubai-based on a family visa, no sponsorship required. Available immediately.",
    "Dubai-based on a family visa: no sponsorship required.",
    "PMO professional. Dubai-based on a family visa, no sponsorship required.",
    "Dubai-based on a family visa: no sponsorship required",
])
def test_profile_note_wording_still_passes(profile, text):
    build_cv.validate(profile, {"title": "PMO Analyst", "summary": text})


# Review on PR #11: anything added to the note's sentence can extend the claim.
NOTE_EXTENDED = [
    "Dubai-based on a family visa: no sponsorship required, including for jobs in the United States.",
    "Dubai-based on a family visa: no sponsorship required in the UK or EU.",
    "Dubai-based on a family visa, no sponsorship required, available immediately.",
    "Dubai-based on a family visa: no sponsorship required anywhere.",
    "Based on a family visa: no sponsorship required.",                     # words dropped
]


@pytest.mark.parametrize("text", NOTE_EXTENDED)
def test_note_sentence_with_anything_added_or_removed_is_refused(profile, text):
    with pytest.raises(FactError, match="work-authorisation"):
        build_cv.validate(profile, {"title": "PMO Analyst", "summary": text})


def test_approved_line_must_be_the_whole_sentence(profile):
    line = "Holds a UAE Golden Visa."
    profile["approved_lines"] = [line]
    build_cv.validate(profile, {"title": "PMO Analyst", "summary": "PMO professional. " + line})
    with pytest.raises(FactError, match="work-authorisation"):
        build_cv.validate(profile, {"title": "PMO Analyst",
                                    "summary": "Holds a UAE Golden Visa, valid in the US too."})


@pytest.mark.parametrize("name", ["example_variant", "neutral"])
def test_sample_variants_with_own_wording_still_build(cand, name):
    v = cand / "cv" / "variants" / f"{name}.yaml"
    assert "Dubai-based on a family visa, no sponsorship" in " ".join(v.read_text(encoding="utf-8").split())
    code, out = run_tool("tools/build_cv.py", cand, v)
    assert code == 0 and "REFUSED" not in out, out


def test_ordinary_pmo_wording_is_not_mistaken_for_a_permit_claim(profile):
    build_cv.validate(profile, {"title": "PMO Analyst", "summary":
                                "Reports to the executive sponsor and international steering committees."})
