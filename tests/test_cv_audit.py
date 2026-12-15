"""Issue #20: the initial CV audit at onboarding, on fictional CVs with known issues
and a clean one."""
import docx
import pytest
import yaml
from docx.oxml import parse_xml
from docx.oxml.ns import qn

from conftest import run_tool

T = "tools/cv_audit.py"


def weak_cv(path):
    """A FICTIONAL Word CV with known problems: contact only in the page header, two
    columns, skills in a table, a text box, mixed and year-only dates, two current
    roles, a gap, no education heading, and bullets with no figures."""
    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = "Alex Sample Rivera | alex.sample@example.com | +971 50 000 0000"
    d.add_paragraph("Alex Sample Rivera")
    d.add_paragraph("Hard-working professional seeking new opportunities")
    d.add_paragraph("Experience")
    d.add_paragraph("PMO Specialist, Northwind Telecom, Jan 2019 - Present")
    d.add_paragraph("Responsible for reports", style="List Bullet")
    d.add_paragraph("Maintained the RAID log", style="List Bullet")
    d.add_paragraph("Coordinator, Contoso Services, 03/2018 – Present")
    d.add_paragraph("Helped the team with various tasks", style="List Bullet")
    d.add_paragraph("Analyst, Fabrikam Retail, 2015 - 2016")
    d.add_paragraph("Skills")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Power BI", "MS Project"
    box = d.add_paragraph()
    box._p.append(parse_xml(
        '<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:v="urn:schemas-microsoft-com:vml"><w:pict><v:shape><v:textbox><w:txbxContent>'
        '<w:p><w:r><w:t>Languages: English, Arabic</w:t></w:r></w:p>'
        '</w:txbxContent></v:textbox></v:shape></w:pict></w:r>'))
    cols = d.sections[0]._sectPr.find(qn("w:cols"))
    if cols is None:
        cols = parse_xml('<w:cols xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>')
        d.sections[0]._sectPr.append(cols)
    cols.set(qn("w:num"), "2")
    d.save(str(path))
    return path


WEAK_RISKS = {"docx_tables", "docx_text_boxes", "docx_columns", "docx_header_footer", "section_missing_education",
              "dates_mixed_formats", "dates_year_only", "dates_several_current", "dates_gap",
              "bullets_without_figures"}


@pytest.fixture
def aud(cand, fitted_cv):
    (cand / "inputs").mkdir(exist_ok=True)
    weak_cv(cand / "inputs" / "weak_cv.docx")
    (cand / "inputs" / "clean_cv.pdf").write_bytes(fitted_cv)       # the clean, tailored example CV
    return cand


def scan(cand, cv):
    code, out = run_tool(T, "scan", cand, cv)
    assert code == 0, out
    return {line.split()[1] for line in out.splitlines() if line.startswith("[risk]")}, out


def check(cand, data):
    path = cand / "cv" / "audit.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return run_tool(T, "check", cand, path)


def finding(fid, area, observed=(), **extra):
    f = {"id": fid, "area": area, "section": "Experience", "type": "editorial", "priority": "medium",
         "finding": f"{area} finding", "proposed_change": "Reword it from the confirmed facts.",
         "rationale": "Clearer for the target role.", "observed": list(observed), "decision": "accepted"}
    return f | extra


def weak_audit(**changes):
    a = {
        "cv": "inputs/weak_cv.docx", "roles": ["PMO Analyst"], "markets": ["gulf"], "layout": "template",
        "findings": [
            finding("F1", "positioning", section="Opening line", quote="Hard-working professional seeking new "
                    "opportunities", priority="high", proposed_change="Lead with the target title PMO Analyst.",
                    rationale="The opening line names no role, so a reader can't place the CV."),
            finding("F2", "clarity", quote="Helped the team with various tasks",
                    proposed_change="Say what was done, in the candidate's words."),
            finding("F3", "relevance", proposed_change="Move the RAID work first for PMO roles."),
            finding("F4", "evidence", ["bullets_without_figures"], type="fact", priority="high",
                    quote="Maintained the RAID log", proposed_change="Add the number of projects, once confirmed.",
                    needs_from_candidate="How many projects did the RAID log cover?", decision="open"),
            finding("F5", "dates", ["dates_mixed_formats", "dates_year_only", "dates_several_current", "dates_gap"],
                    type="fact", priority="high", needs_from_candidate="Exact months for each role? Which role "
                    "is current? What happened between 2016 and 2018?", decision="open"),
            finding("F6", "structure", ["section_missing_education"], type="fact", priority="medium",
                    needs_from_candidate="What education should be listed?", decision="open"),
            finding("F7", "formatting", ["docx_tables", "docx_text_boxes", "docx_columns", "docx_header_footer"],
                    section="Header, skills table, languages box", priority="medium",
                    proposed_change="Use the clean template: one column, contact line in the body, no tables.",
                    rationale="Some parsers skip headers, tables and text boxes or read across columns."),
        ],
    }
    return a | changes


# ---- scan: what the file itself shows -------------------------------------------

def test_scan_finds_the_known_issues_in_a_weak_cv(aud):
    risks, out = scan(aud, aud / "inputs" / "weak_cv.docx")
    assert WEAK_RISKS <= risks, risks
    assert "not an ATS score" in out


def test_scan_of_a_clean_cv_reports_only_what_needs_the_candidate(aud):
    risks, out = scan(aud, aud / "inputs" / "clean_cv.pdf")
    assert risks <= {"bullets_without_figures"}, out
    assert "sections found: summary" in out


# ---- check: the audit the candidate sees --------------------------------------------

def test_a_complete_audit_shows_questions_before_the_neutral_cv(aud):
    code, out = check(aud, weak_audit())
    assert code == 10 and "VERDICT: OPEN" in out, out
    assert "OUTSTANDING" in out and "How many projects did the RAID log cover?" in out
    # highest priority first; facts and recommendations are told apart
    assert out.index("HIGH") < out.index("MEDIUM")
    assert "FACT TO CONFIRM" in out and "RECOMMENDATION" in out


def test_answered_and_decided_the_audit_is_ready_and_carries_forward(aud):
    a = weak_audit()
    for f in a["findings"]:
        if f["decision"] == "open":
            f["decision"] = "unresolved"
    a["findings"][3] |= {"decision": "accepted", "answer": "12 projects",
                         "proposed_change": "Maintained the RAID log for 12 projects."}
    code, out = check(aud, a)
    assert code == 0 and "VERDICT: READY" in out, out
    assert "CARRY FORWARD" in out and "accepted: Maintained the RAID log for 12 projects." in out
    assert "unresolved limitation" in out


def test_a_clean_cv_audit_can_be_ready(aud):
    a = {"cv": "inputs/clean_cv.pdf", "roles": ["PMO Analyst"], "markets": ["gulf"], "layout": "template",
         "findings": [finding("F1", "evidence", ["bullets_without_figures"], type="fact", priority="low",
                              needs_from_candidate="Any figures for the Power BI and steering-committee bullets?",
                              decision="declined")],
         "no_issues": {area: "Checked: nothing to change." for area in
                       ("positioning", "clarity", "relevance", "dates", "structure", "formatting")}}
    code, out = check(aud, a)
    assert code == 0 and "VERDICT: READY" in out, out


def own_layout(a):
    return a | {"layout": "own", "layout_review": [
        {"risk": r, "tradeoff": "Keeps their design; some parsers may miss this text.",
         "recommendation": "Keep it, and repeat the text in the body."}
        for r in ("docx_tables", "docx_text_boxes", "docx_columns", "docx_header_footer")]}


def test_their_own_layout_needs_a_review_of_each_observed_risk(aud):
    code, out = check(aud, weak_audit(layout="own"))
    assert code == 2 and "layout 'own' needs a 'layout_review'" in out, out
    a = own_layout(weak_audit())
    a["layout_review"].pop()                                   # the header risk is not reviewed
    code, out = check(aud, a)
    assert code == 2 and "docx_header_footer" in out and "is not reviewed" in out, out
    assert check(aud, own_layout(weak_audit()))[0] == 10


def spoil(i, **change):
    def apply(a):
        a["findings"][i] |= change
        return a
    return apply


@pytest.mark.parametrize("change,expect", [
    (lambda a: a | {"findings": [f for f in a["findings"] if f["area"] != "relevance"]},
     "area 'relevance' has no finding"),
    (spoil(1, quote="Led a team of 40 people"), "is not in the CV word for word"),
    (spoil(3, needs_from_candidate=""), "needs 'needs_from_candidate'"),
    (spoil(2, proposed_change=""), "needs 'proposed_change'"),
    (spoil(2, rationale=""), "needs 'rationale'"),
    (spoil(1, section=""), "'section' is required"),
    (spoil(0, priority="urgent"), "'priority' must be one of"),
    (spoil(3, decision="accepted"), "the candidate's 'answer' isn't recorded"),
    (spoil(3, proposed_change="Maintained the RAID log for 15 projects, cutting delays by 30%."),
     "Never invent a figure"),
    (spoil(6, observed=["docx_tables"]), "observed risk docx_columns"),
    (spoil(6, observed=["docx_tables", "docx_text_boxes", "docx_columns", "docx_header_footer", "made_up"]),
     "'made_up' is not something `scan` reports"),
    (spoil(6, rationale="Every ATS reads one column."), "a claim about every ATS"),
    (spoil(6, rationale="An ATS will reject a two-column CV."), "a claim that an ATS will reject it"),
    (spoil(6, rationale="75% of recruiters skip tables."), "an unsourced statistic"),
    (spoil(0, rationale="This guarantees interviews."), "a guarantee"),
    (lambda a: a | {"roles": ["Chief Executive"]}, "is not in targets.yaml"),
    (lambda a: a | {"markets": []}, "'markets': list the candidate's confirmed target markets"),
    (lambda a: a | {"cv": "inputs/nope.docx"}, "'cv' must name the candidate's CV file"),
])
def test_an_audit_that_would_mislead_is_refused(aud, change, expect):
    code, out = check(aud, change(weak_audit()))
    assert code == 2 and "VERDICT: INVALID" in out and expect in out, out


def test_a_figure_the_candidate_gave_may_be_used(aud):
    a = weak_audit()
    a["findings"][3] |= {"decision": "accepted", "answer": "About 12, confirmed by my manager",
                         "proposed_change": "Maintained the RAID log for 12 projects."}
    assert check(aud, a)[0] == 10                               # valid: other findings still open


# ---- review of PR #24 -------------------------------------------------------------

def run_in(cwd, *args):
    import subprocess
    import sys
    from conftest import REPO
    r = subprocess.run([sys.executable, str(REPO / T), *map(str, args)], cwd=cwd, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout + r.stderr


def test_the_documented_relative_commands_work_from_the_repository(aud, tmp_path):
    from conftest import REPO
    check(aud, weak_audit())                                        # writes <candidate>/cv/audit.yaml
    code, out = run_in(REPO, "check", aud, "cv/audit.yaml")         # as onboarding step 6 says
    assert code == 10 and "VERDICT: OPEN" in out, out
    code, out = run_in(REPO, "scan", aud, "inputs/weak_cv.docx")
    assert code == 0 and "docx_tables" in out, out
    # a different file at the same relative path in the working directory is refused
    (tmp_path / "cv").mkdir()
    (tmp_path / "cv" / "audit.yaml").write_text("cv: other.docx\n", encoding="utf-8")
    code, out = run_in(tmp_path, "check", aud, "cv/audit.yaml")
    assert code != 0 and "ambiguous audit path" in out, out


def test_quoting_or_warning_against_a_bad_claim_is_not_making_it(aud):
    d = docx.Document(str(aud / "inputs" / "weak_cv.docx"))
    d.paragraphs[1].text = "Guaranteed interviews. Hard-working professional seeking new opportunities"
    d.save(str(aud / "inputs" / "weak_cv.docx"))
    a = weak_audit()
    a["findings"][0] |= {"quote": "Guaranteed interviews.", "finding": "The opening promises an outcome it can't back.",
                         "proposed_change": "Remove the unsupported promise and lead with PMO Analyst.",
                         "rationale": "Remove any wording that guarantees interviews."}
    for warning in ("Do not claim that every ATS reads this layout; some parsers skip tables.",
                    "Never promise guaranteed interviews.", "Avoid saying every ATS accepts it."):
        a["findings"][6]["rationale"] = warning
        code, out = check(aud, a)
        assert code == 10, (warning, out)
    # an affirmative claim is still refused, in any sentence
    for rationale, expect in (("Every ATS reads one column.", "a claim about every ATS"),
                              ("Clear layout. This guarantees interviews.", "a guarantee"),
                              ("An ATS won't reject a one-column CV.", "won't reject"),
                              # a warning word elsewhere in the sentence exempts nothing (re-review)
                              ("Every ATS will drop a two-column CV.", "a claim about every ATS"),
                              ("Every ATS rejects unsupported layouts.", "a claim about every ATS"),
                              # the reason given for a warning is still the audit's own claim
                              ("Remove the tables because every ATS rejects them.", "a claim about every ATS"),
                              ("Do not claim it reads well, since 80% of recruiters skip tables.",
                               "an unsourced statistic")):
        a["findings"][6]["rationale"] = rationale
        code, out = check(aud, a)
        assert code == 2 and expect in out, (rationale, out)


def dated_cv(path, heading):
    d = docx.Document()
    for line in ("Alex Sample Rivera", "alex.sample@example.com | +971 50 000 0000", heading,
                 "PMO Specialist, Fictional Co, Jan 2020 - Present", "Education",
                 "BSc, Example University, 2010 - 2014", "Certifications", "PMP, May 2024 - May 2027",
                 "Skills", "Power BI, Jira"):
        d.add_paragraph(line)
    d.save(str(path))
    return path


def test_an_unrecognised_experience_heading_never_reads_education_as_roles(aud):
    risks, out = scan(aud, dated_cv(aud / "inputs" / "local.docx", "Career appointments"))
    assert {"section_missing_experience", "dates_unchecked"} <= risks, out
    assert not risks & {"dates_mixed_formats", "dates_year_only", "dates_gap", "dates_none"}, out
    # control: the same CV with a recognised heading checks the role dates only
    risks, out = scan(aud, dated_cv(aud / "inputs" / "known.docx", "Experience"))
    assert not {r for r in risks if r.startswith("dates_")}, out
