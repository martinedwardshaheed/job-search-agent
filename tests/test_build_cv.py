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
