"""Issue #19: the final check that a finished CV fits the exact posting."""
import re

import pytest
import yaml

from conftest import REPO, run_tool

F = "tools/fit_report.py"
URL = "https://careers.fabrikam.example/jobs/pmo-analyst-123"
POSTING = REPO / "examples" / "sample-postings" / "fabrikam_pmo_analyst.txt"
CV = "cv/out/ALEX_SAMPLE_RIVERA_CV_fabrikam_pmo_analyst.pdf"


def build(cand, variant="cv/variants/example_variant.yaml"):
    code, out = run_tool("tools/build_cv.py", cand, cand / variant)
    assert code == 0, out
    docx = re.search(r"wrote (.+?\.docx)", out).group(1).strip()
    assert run_tool("tools/docx_to_pdf.py", docx, docx[:-5] + ".pdf")[0] == 0
    return docx[:-5] + ".pdf"


def save_posting(cand, text=None):
    f = cand / "posting.txt"
    f.write_text(text if text is not None else POSTING.read_text(encoding="utf-8"), encoding="utf-8")
    code, out = run_tool("tools/postings.py", "save", cand, "--company", "Fabrikam", "--role_title",
                         "PMO Analyst", "--job_url", URL, "--file", f)
    assert code == 0, out


@pytest.fixture
def fit(cand):
    """A tailored CV, its saved posting and the example report: the clean case."""
    save_posting(cand)
    build(cand)
    return cand


def report(cand):
    return yaml.safe_load((cand / "cv" / "fit" / "example_fit.yaml").read_text(encoding="utf-8"))


def write(cand, data, name="example_fit"):
    path = cand / "cv" / "fit" / f"{name}.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def check(cand, path=None):
    return run_tool(F, "check", cand, path or cand / "cv" / "fit" / "example_fit.yaml")


def req(data, quote):
    return next(r for r in data["requirements"] if r["quote"] == quote)


# ---- verdicts ---------------------------------------------------------------

def test_appropriate_tailoring_fits_and_is_current(fit):
    code, out = check(fit)
    assert code == 0 and "VERDICT: FITS" in out, out
    assert "[checked]" in out and "[judgement]" in out and "Not an employer ATS score" in out
    code, out = run_tool(F, "current", fit, fit / "cv" / "fit" / "example_fit.yaml")
    assert code == 0 and "CURRENT: FITS" in out, out


def test_an_unmet_mandatory_requirement_is_never_outweighed(fit):
    data = report(fit)
    r = req(data, "Experience building dashboards in Power BI")
    r.update(status="unmet", evidence=[], on_cv=[], note="Suppose the profile had no Power BI.")
    code, out = check(fit, write(fit, data))
    assert code == 20 and "DO NOT APPLY" in out and "No score overrides" in out, out


def test_an_unknown_mandatory_requirement_asks_the_candidate(fit):
    data = report(fit)
    r = req(data, "Must be based in the UAE and able to work on site in Dubai")
    r.update(status="unknown", evidence=[], on_cv=[], note="On-site days not stated in the profile.")
    code, out = check(fit, write(fit, data))
    assert code == 10 and "VERDICT: ASK" in out and "never mark them met by assumption" in out, out


def test_a_missing_preferred_requirement_still_fits_and_is_listed(fit):
    code, out = check(fit)
    assert code == 0 and "UNMET [preferred] 'SAFe experience'" in out


def test_a_truthful_but_irrelevant_cv_must_be_revised(fit):
    """Only true facts, but the CV doesn't show what the posting asks for."""
    v = fit / "cv" / "variants" / "irrelevant.yaml"
    v.write_text(yaml.safe_dump({
        "key": "fabrikam_pmo_analyst", "company": "Fabrikam", "title": "Service Desk Analyst",
        "summary": [{"text": "Resolved first-line incidents for enterprise customers under ITIL procedures.",
                     "facts": ["experience.1.bullets.0"]}],
        "experience": [{"employer": "Contoso Services", "bullets": [0, 1]}],
        "sections": ["summary", "experience"]}), encoding="utf-8")
    build(fit, "cv/variants/irrelevant.yaml")
    data = report(fit)
    data["variant"] = "cv/variants/irrelevant.yaml"
    code, out = check(fit, write(fit, data))          # the old on_cv texts aren't on this CV
    assert code == 2 and "on_cv text is not in the CV" in out, out
    for r in data["requirements"]:
        if r["status"] == "met":
            r["on_cv"] = []
            r["recommendation"] = "Show it: the profile has it, this CV leaves it out."
    code, out = check(fit, write(fit, data))
    assert code == 11 and "REVISE CV" in out and "MET, NOT ON CV" in out, out


# ---- mechanical checks ----------------------------------------------------------

@pytest.mark.parametrize("spoil,expect", [
    (lambda d: d["requirements"].append({"quote": "Fluent in Mandarin", "kind": "preferred",
                                         "status": "unmet", "note": "x"}), "not in the saved posting"),
    (lambda d: d["requirements"].pop(1), "posting line not accounted for"),
    (lambda d: d["not_requirements"].clear(), "Competitive salary"),
    (lambda d: req(d, "Minimum 3 years of experience in a PMO role").update(kind="preferred"),
     "marked preferred without a note"),
    (lambda d: req(d, "Experience building dashboards in Power BI").update(evidence=[]), "needs the profile facts"),
    (lambda d: req(d, "SAFe experience").update(status="met", evidence=["gaps.1.answer"], on_cv=["Jira"]),
     "can't be cited"),
    (lambda d: req(d, "SAFe experience").update(note=""), "needs a note or recommendation"),
    (lambda d: req(d, "Arabic language skills").update(on_cv=["Arabic (fluent)"]), "not in the CV"),
    (lambda d: d.update(job_url="https://careers.fabrikam.example/jobs/other"), "saved posting: missing"),
    (lambda d: req(d, "Arabic language skills").update(kind="essential"), "kind must be one of"),
])
def test_report_errors_are_refused(fit, spoil, expect):
    data = report(fit)
    spoil(data)
    code, out = check(fit, write(fit, data))
    assert code == 2 and "VERDICT: INVALID" in out and expect in out, out


def test_a_short_fragment_cannot_account_for_a_long_requirement(fit):
    data = report(fit)
    r = req(data, "Hands-on experience maintaining RAID logs and milestone plans")
    r["quote"] = "RAID logs"
    code, out = check(fit, write(fit, data))
    assert code == 2 and "not accounted for" in out


# ---- binding: a report is valid only for the files it checked -----------------------

def test_any_change_makes_the_check_stale(fit):
    path = fit / "cv" / "fit" / "example_fit.yaml"
    assert check(fit)[0] == 0

    def current():
        return run_tool(F, "current", fit, path)

    # the CV changes
    pdf = fit / CV
    original = pdf.read_bytes()
    pdf.write_bytes(original + b"\n")
    code, out = current()
    assert code == 3 and "STALE" in out and "cv" in out
    pdf.write_bytes(original)
    assert current()[0] == 0
    # the variant, the profile, the report
    for f in (fit / "cv" / "variants" / "example_variant.yaml", fit / "profile.yaml", path):
        before = f.read_bytes()                      # bytes: the check hashes exact bytes
        f.write_bytes(before + b"\n# edited\n")
        assert current()[0] == 3, f
        f.write_bytes(before)
        assert current()[0] == 0, f
    # the posting is re-saved with different text
    save_posting(fit, POSTING.read_text(encoding="utf-8").replace("Minimum 3 years", "Minimum 5 years"))
    code, out = current()
    assert code == 3 and "posting" in out
    # and checking again against the new posting refuses the old quote
    code, out = check(fit)
    assert code == 2 and "Minimum 3 years" in out


def test_current_without_a_check_is_not_current(fit):
    code, out = run_tool(F, "current", fit, fit / "cv" / "fit" / "example_fit.yaml")
    assert code == 3 and "NO REPORT CHECK" in out


def test_an_invalid_report_records_nothing(fit):
    data = report(fit)
    data["requirements"].pop(0)
    path = write(fit, data)
    assert check(fit, path)[0] == 2
    assert not (fit / "cv" / "fit" / "example_fit.status.json").exists()


# ---- review of PR #22 ----------------------------------------------------------

def irrelevant_cv(fit):
    v = fit / "cv" / "variants" / "irrelevant.yaml"
    v.write_text(yaml.safe_dump({
        "key": "fabrikam_pmo_analyst", "company": "Fabrikam", "title": "Service Desk Analyst",
        "summary": [{"text": "Resolved first-line incidents for enterprise customers under ITIL procedures.",
                     "facts": ["experience.1.bullets.0"]}],
        "experience": [{"employer": "Contoso Services", "bullets": [0, 1]}],
        "sections": ["summary", "experience"]}), encoding="utf-8")
    build(fit, "cv/variants/irrelevant.yaml")
    data = report(fit)
    data["variant"] = "cv/variants/irrelevant.yaml"
    return data


@pytest.mark.parametrize("on_cv,code,expect", [
    ([], 11, "REVISE CV"),                                  # the control
    ([""], 2, "blank, too short or not text"),              # the reviewer's probe
    (["   "], 2, "blank, too short or not text"),
    (["a"], 2, "blank, too short or not text"),
    ([None], 2, "blank, too short or not text"),
    ("Built Power BI dashboards", 2, "must be a list of text"),
    ({"x": 1}, 2, "must be a list of text"),
])
def test_blank_or_malformed_on_cv_never_counts_as_shown(fit, on_cv, code, expect):
    data = irrelevant_cv(fit)
    for r in data["requirements"]:
        if r["status"] == "met":
            r["on_cv"] = on_cv
            r["recommendation"] = "Show it: the profile has it, this CV leaves it out."
    got, out = check(fit, write(fit, data))
    assert got == code and expect in out, out
    assert "VERDICT: FITS" not in out


def compound_posting(fit, line):
    text = POSTING.read_text(encoding="utf-8").replace("- Experience building dashboards in Power BI", f"- {line}")
    save_posting(fit, text)


def test_half_a_compound_requirement_is_not_coverage(fit):
    line = "Must have experience building dashboards in Power BI and US citizenship"
    compound_posting(fit, line)
    data = report(fit)
    req(data, "Experience building dashboards in Power BI")["quote"] = \
        "Must have experience building dashboards in Power BI"
    code, out = check(fit, write(fit, data))
    assert code == 2 and "not accounted for" in out and "'us citizenship'" in out, out
    # Quote the other condition too: it is assessed, and as eligibility it decides.
    data["requirements"].append({"quote": "US citizenship", "kind": "eligibility", "status": "unmet",
                                 "note": "Nationality on file is Exampleland."})
    code, out = check(fit, write(fit, data))
    assert code == 20 and "DO NOT APPLY" in out and "US citizenship" in out, out


def test_several_quotes_may_cover_one_line_together(fit):
    compound_posting(fit, "Experience building dashboards in Power BI, and Jira")
    data = report(fit)
    data["requirements"].append({"quote": "Jira", "kind": "mandatory", "status": "met",
                                 "evidence": ["skills.tools"], "on_cv": ["Jira"]})
    code, out = check(fit, write(fit, data))
    assert code == 0 and "VERDICT: FITS" in out, out


def test_an_ambiguous_posting_after_the_check_is_never_current(fit):
    path = fit / "cv" / "fit" / "example_fit.yaml"
    assert check(fit)[0] == 0
    assert run_tool(F, "current", fit, path)[0] == 0
    # A second requisition is saved at the same company and URL.
    other = fit / "other.txt"
    other.write_text("Another PMO role.\n- Minimum 8 years of experience\n", encoding="utf-8")
    assert run_tool("tools/postings.py", "save", fit, "--company", "Fabrikam", "--role_title", "PMO Lead",
                    "--job_url", URL, "--application_id", "REQ-121", "--file", other)[0] == 0
    assert run_tool("tools/postings.py", "path", fit, "--company", "Fabrikam", "--role_title", "PMO Analyst",
                    "--job_url", URL)[0] == 4
    code, out = run_tool(F, "current", fit, path)
    assert code == 3 and "STALE" in out and "ambiguous" in out, out
    code, out = check(fit)
    assert code == 2 and "ambiguous" in out
    assert not (fit / "cv" / "fit" / "example_fit.status.json").exists()   # the old FITS is withdrawn
    assert run_tool(F, "current", fit, path)[0] == 3


# ---- second review of PR #22: technical names are whole tokens -----------------

@pytest.mark.parametrize("line,quote,leftover", [
    ("Must have experience with C++", "Must have experience with C", "c++"),     # the reviewer's probe
    ("Must have experience with C#", "Must have experience with C", "c#"),
    ("Must have experience with Node.js", "Must have experience with Node", "node.js"),
])
def test_a_quote_never_ends_inside_a_technical_name(fit, line, quote, leftover):
    compound_posting(fit, line)
    data = report(fit)
    r = req(data, "Experience building dashboards in Power BI")
    r.update(quote=quote, evidence=["skills.tools"], on_cv=["Built Power BI dashboards"])
    code, out = check(fit, write(fit, data))
    assert code == 2 and "VERDICT: FITS" not in out, out
    assert "quote is not in the saved posting" in out and "not accounted for" in out
    assert leftover.split(".")[0] in out.lower()


def test_a_whole_technical_name_quote_is_accepted(fit):
    compound_posting(fit, "Must have experience with C++")
    data = report(fit)
    r = req(data, "Experience building dashboards in Power BI")
    r.update(quote="Must have experience with C++", status="unmet", evidence=[], on_cv=[],
             note="No C++ in the profile.")
    code, out = check(fit, write(fit, data))
    assert code == 20 and "DO NOT APPLY" in out and "C++" in out, out


def test_technical_names_split_across_quotes_cover_the_line(fit):
    compound_posting(fit, "Experience building dashboards in Power BI, and C++ and C#")
    data = report(fit)
    for q in ("C++", "C#"):
        data["requirements"].append({"quote": q, "kind": "preferred", "status": "unmet",
                                     "note": "Not in the profile."})
    code, out = check(fit, write(fit, data))
    assert code == 0 and "VERDICT: FITS" in out, out
    data["requirements"].pop()                     # drop the C# quote: c# is left uncovered
    code, out = check(fit, write(fit, data))
    assert code == 2 and "'c#'" in out, out


def test_on_cv_text_must_end_on_a_whole_word_too(fit):
    data = report(fit)
    req(data, "Experience building dashboards in Power BI")["on_cv"] = ["Built Power B"]
    code, out = check(fit, write(fit, data))
    assert code == 2 and "on_cv text is not in the CV" in out, out
