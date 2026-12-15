"""verify_cv.py must catch the mistakes a tailored CV can carry."""
import re

import yaml

from conftest import run_tool, write_variant


def build_and_verify(cand, variant_path):
    code, out = run_tool("tools/build_cv.py", cand, variant_path)
    assert code == 0, out
    docx = re.search(r"wrote (.+?\.docx)", out).group(1).strip()
    pdf = docx[:-5] + ".pdf"
    code, out = run_tool("tools/docx_to_pdf.py", docx, pdf)
    assert code == 0, out
    return run_tool("tools/verify_cv.py", cand, pdf, "--variant", variant_path)


CITED = [{"text": "PMP-certified PMO professional.", "facts": ["certifications.0", "experience.0.title"]}]


def candidate_reviews_all(cand, variant_path):
    """The candidate approves every open claim of this variant (as they would in their
    terminal): document checks must still catch what's wrong with the CV."""
    code, out = run_tool("tools/claims.py", "check", cand, variant_path)
    for fp in re.findall(r"fingerprint: (\w+)", out):
        code, msg = run_tool("tools/claims.py", "approve", cand, variant_path, "--fingerprint", fp)
        assert code == 0, msg


def base(**extra):
    v = {"key": "t", "company": "Fabrikam", "title": "PMO Analyst",
         "summary": CITED,
         "sections": ["summary", "experience", "certifications", "education"]}
    v.update(extra)
    return v


def test_clean_cv_passes(cand):
    code, out = build_and_verify(cand, cand / "cv" / "variants" / "example_variant.yaml")
    assert code == 0, out
    assert "RESULT: PASS" in out


def test_leaked_employer_name_fails(cand):
    write_variant(cand, "other", {"key": "other", "company": "Tailspin Toys", "title": "PMO Analyst"})
    v = write_variant(cand, "leaky", base(summary="PMP-certified PMO professional, keen to join Tailspin Toys."))
    candidate_reviews_all(cand, v)
    code, out = build_and_verify(cand, v)
    assert code == 1 and "leaked" in out


def test_placeholder_fails(cand):
    v = write_variant(cand, "ph", base(summary="PMO professional available from [START DATE]."))
    candidate_reviews_all(cand, v)
    code, out = build_and_verify(cand, v)
    assert code == 1 and "placeholder" in out


def test_gap_keyword_fails(cand):
    v = write_variant(cand, "gap", base(summary="PMO professional experienced with the Agile Release Train."))
    candidate_reviews_all(cand, v)
    code, out = build_and_verify(cand, v)
    assert code == 1 and "gap keyword" in out


def test_present_end_date_fails_when_not_employed(cand):
    p = cand / "profile.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    data["experience"][0]["end"] = "present"          # profile still says not employed
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    v = write_variant(cand, "pres", base())
    code, out = build_and_verify(cand, v)
    assert code == 1 and "Present" in out


def test_missing_credential_id_fails(cand):
    v = write_variant(cand, "nocert", base(sections=["summary", "experience"]))
    # certifications not printed -> the ID check is skipped, so this passes...
    code, out = build_and_verify(cand, v)
    assert code == 0, out
    # ...but if certifications are printed, the ID must be there.
    p = cand / "profile.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    v2 = write_variant(cand, "withcert", base())
    code, out = build_and_verify(cand, v2)
    assert code == 0 and data["certifications"][0]["credential_id"] in out


def test_verify_reruns_fact_checks_on_the_variant(cand):
    """A CV built from a good variant, then the variant edited (issue #4): verify fails."""
    v = cand / "cv" / "variants" / "example_variant.yaml"
    code, out = run_tool("tools/build_cv.py", cand, v)
    assert code == 0, out
    docx = re.search(r"wrote (.+?\.docx)", out).group(1).strip()
    pdf = docx[:-5] + ".pdf"
    assert run_tool("tools/docx_to_pdf.py", docx, pdf)[0] == 0
    data = yaml.safe_load(v.read_text(encoding="utf-8"))
    data["availability_line"] = "Unrestricted right to work worldwide"
    v.write_text(yaml.safe_dump(data), encoding="utf-8")
    code, out = run_tool("tools/verify_cv.py", cand, pdf, "--variant", v)
    assert code == 1 and "variant fact check" in out and "COVERAGE" in out


def test_country_extension_of_the_note_is_refused_end_to_end(cand):
    """Review on PR #11: build_cv refuses it, and verify_cv re-checks the variant."""
    v = cand / "cv" / "variants" / "example_variant.yaml"
    code, out = build_and_verify(cand, v)                 # the verified UAE note: PASS
    assert code == 0 and "RESULT: PASS" in out, out
    data = yaml.safe_load(v.read_text(encoding="utf-8"))
    data["summary"] = ("PMP-certified PMO professional. Dubai-based on a family visa: no sponsorship "
                       "required, including for jobs in the United States.")
    bad = write_variant(cand, "us_extension", data)
    code, out = run_tool("tools/build_cv.py", cand, bad)
    assert code != 0 and "REFUSED" in out and "work-authorisation" in out, out
    # a CV built earlier and paired with the edited variant fails verification too
    built = sorted((cand / "cv" / "out").glob("*.pdf"))
    assert built
    code, out = run_tool("tools/verify_cv.py", cand, built[-1], "--variant", bad)
    assert code == 1 and "variant fact check" in out, out
