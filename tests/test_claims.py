"""Issue #18: every free-text CV claim cites profile evidence, or the candidate reviews it."""
import hashlib
import re

import pytest
import yaml

import build_cv
import claims
from build_cv import FactError
from conftest import run_tool, write_variant

C = "tools/claims.py"
NW = "Northwind Telecom"
KUBERNETES = "Expert in Kubernetes platform engineering and distributed database architecture."


def variant(summary=None, bullets=None):
    v = {"key": "t", "company": "Fabrikam", "title": "PMO Analyst",
         "sections": ["summary", "experience", "certifications"]}
    if summary is not None:
        v["summary"] = summary
    if bullets is not None:
        v["experience"] = [{"employer": NW, "bullets": bullets}]
    return v


def statuses(profile, v, cand=None):
    return [(c["status"], c["reasons"]) for c in claims.check(cand, profile, v)]


def fingerprints(out):
    return re.findall(r"fingerprint: (\w+)", out)


# ---- the reproduced case ---------------------------------------------------

def test_the_kubernetes_summary_cannot_be_built_or_verified(cand, profile):
    for summary in (KUBERNETES,                                                    # as in the issue
                    [{"text": KUBERNETES, "facts": ["skills.tools", "experience.0.bullets.0"]}]):
        v = write_variant(cand, "k8s", variant(summary=summary))
        code, out = run_tool("tools/build_cv.py", cand, v)
        assert code != 0 and "REFUSED" in out and "kubernetes" in out.lower(), out
    # A CV built from a clean variant, then paired with the Kubernetes summary: verify fails.
    good = cand / "cv" / "variants" / "example_variant.yaml"
    code, out = run_tool("tools/build_cv.py", cand, good)
    assert code == 0, out
    docx = re.search(r"wrote (.+?\.docx)", out).group(1).strip()
    pdf = docx[:-5] + ".pdf"
    assert run_tool("tools/docx_to_pdf.py", docx, pdf)[0] == 0
    code, out = run_tool("tools/verify_cv.py", cand, pdf, "--variant", v)
    assert code == 1 and "claim evidence" in out and "RESULT: FAIL" in out, out


def test_unrelated_rewrite_with_no_new_numbers_needs_review(profile):
    v = variant(bullets=[{"from": 1, "text": "Designed multi-region Kubernetes clusters for distributed databases."}])
    build_cv.validate(profile, v)               # the number and title rules have nothing to say...
    (status, reasons), = statuses(profile, v)   # ...the evidence check does
    assert status == claims.NEEDS_REVIEW and "kubernetes" in reasons[0]


@pytest.mark.parametrize("text,word", [
    ("Led governance packs and minutes for monthly steering committees.", "led"),          # bullet: prepared
    ("Senior PMO Specialist who prepared governance packs.", "senior"),
    ("Prepared governance packs for steering committees across the GCC.", "gcc"),
])
def test_inflated_rewrites_need_review(profile, text, word):
    (status, reasons), = statuses(profile, variant(bullets=[{"from": 2, "text": text}]))
    assert status == claims.NEEDS_REVIEW and word in reasons[-1]


def test_inflated_summary_wording_needs_review(profile):
    summary = [{"text": "Expert in Power BI and Jira.", "facts": ["skills.tools"]}]
    (status, reasons), = statuses(profile, variant(summary=summary))
    assert status == claims.NEEDS_REVIEW and "expert" in reasons[0]


# ---- legitimate tailoring still passes -------------------------------------

@pytest.mark.parametrize("name", ["example_variant", "neutral"])
def test_sample_variants_are_fully_supported(cand, profile, name):
    code, out = run_tool(C, "check", cand, cand / "cv" / "variants" / f"{name}.yaml")
    assert code == 0 and "NEEDS REVIEW" not in out, out


@pytest.mark.parametrize("bullet", [
    {"from": 1, "text": "Built Power BI dashboards giving the leadership team a weekly view of delivery status."
     .replace("giving", "that gave")},                                          # trimmed
    {"from": 2, "text": "Prepared steering-committee governance packs and minutes."},   # reordered
    {"from": 0, "text": "Maintained RAID logs for 8 transformation projects in Power BI and Jira."},  # role tools
    {"from": 1, "text": "Built weekly Power BI dashboards on portfolio delivery status.",
     "facts": ["experience.0.bullets.0"]},                                      # extra fact cited
])
def test_legitimate_paraphrases_pass(profile, bullet):
    assert statuses(profile, variant(bullets=[bullet])) == [(claims.SUPPORTED, [])]


def test_citing_a_credential_licenses_saying_you_hold_it(profile):
    ok = [{"text": "PMP-certified PMO professional.", "facts": ["certifications.0", "experience.0.title"]}]
    assert statuses(profile, variant(summary=ok)) == [(claims.SUPPORTED, [])]
    no_cert = [{"text": "PMP-certified PMO professional.", "facts": ["experience.0.title"]}]
    assert statuses(profile, variant(summary=no_cert))[0][0] == claims.NEEDS_REVIEW


# ---- what can be cited ------------------------------------------------------

@pytest.mark.parametrize("ref,why", [
    ("gaps.0.answer", "can't be cited"),          # "No. I tracked … budgets but did not own one."
    ("salary.ask_min", "can't be cited"),
    ("identity.email", "only identity.city"),
    ("experience.0.bullets.9", "not in profile.yaml"),
    ("certifications.0.nonsense", "not in profile.yaml"),
])
def test_bad_references_need_review(profile, ref, why):
    summary = [{"text": "Owned and tracked project budgets.", "facts": [ref]}]
    (status, reasons), = statuses(profile, variant(summary=summary))
    assert status == claims.NEEDS_REVIEW and any(why in r for r in reasons), reasons


def test_malformed_citations_are_refused(cand, profile):
    with pytest.raises(FactError, match="facts"):
        build_cv.validate(profile, variant(summary=[{"text": "PMO professional.", "facts": "skills.tools"}]))
    v = write_variant(cand, "bad", variant(summary=[{"facts": ["skills.tools"]}]))
    code, out = run_tool(C, "check", cand, v)
    assert code == 2 and "REFUSED" in out


# ---- the candidate's review --------------------------------------------------

def profile_hash(cand):
    return hashlib.sha256((cand / "profile.yaml").read_bytes()).hexdigest()


def approve(cand, v, fp):
    return run_tool(C, "approve", cand, v, "--fingerprint", fp)


def test_candidate_review_clears_the_exact_claim_and_nothing_else(cand, profile):
    text = "Prepared governance packs for steering committees across the GCC."
    v = write_variant(cand, "gcc", variant(bullets=[0, {"from": 2, "text": text}]))
    code, out = run_tool(C, "check", cand, v)
    assert code == 10
    fp, = fingerprints(out)
    before = profile_hash(cand)
    code, out = approve(cand, v, fp)
    assert code == 0 and "Nothing was added to profile.yaml" in out, out
    assert profile_hash(cand) == before                     # never added to the profile
    assert run_tool(C, "check", cand, v)[0] == 0
    code, out = run_tool("tools/build_cv.py", cand, v)
    assert code == 0, out
    # Edit the wording: the approval no longer applies.
    v2 = write_variant(cand, "gcc", variant(bullets=[0, {"from": 2, "text": text.replace("GCC", "MENA")}]))
    code, out = run_tool(C, "check", cand, v2)
    assert code == 10 and "mena" in out
    assert run_tool("tools/build_cv.py", cand, v2)[0] != 0


def test_changing_a_cited_fact_needs_review_again(cand):
    text = "Prepared governance packs for steering committees across the GCC."
    v = write_variant(cand, "gcc", variant(bullets=[{"from": 2, "text": text}]))
    fp, = fingerprints(run_tool(C, "check", cand, v)[1])
    assert approve(cand, v, fp)[0] == 0
    assert run_tool(C, "check", cand, v)[0] == 0
    p = cand / "profile.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    data["experience"][0]["bullets"][2] = "Prepared governance packs for quarterly steering committees."
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    assert run_tool(C, "check", cand, v)[0] == 10


def test_a_claim_citing_nothing_is_bound_to_the_whole_profile(cand):
    v = write_variant(cand, "free", variant(summary="Calm under pressure."))
    fp, = fingerprints(run_tool(C, "check", cand, v)[1])
    assert approve(cand, v, fp)[0] == 0
    assert run_tool(C, "check", cand, v)[0] == 0
    p = cand / "profile.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    data["awards"].append("Team Award (2024)")
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    assert run_tool(C, "check", cand, v)[0] == 10


def test_approve_refuses_a_stale_or_unknown_fingerprint(cand):
    v = write_variant(cand, "gcc", variant(bullets=[{"from": 2, "text": "Prepared packs across the GCC."}]))
    fp, = fingerprints(run_tool(C, "check", cand, v)[1])
    write_variant(cand, "gcc", variant(bullets=[{"from": 2, "text": "Prepared packs across MENA."}]))
    code, out = approve(cand, v, fp)
    assert code == 2 and "changed" in out
    assert approve(cand, v, "")[0] == 2
    assert not (cand / "cv" / "claim_reviews.jsonl").exists()


def test_approve_refuses_inside_codex(cand, monkeypatch):
    v = write_variant(cand, "gcc", variant(bullets=[{"from": 2, "text": "Prepared packs across the GCC."}]))
    fp, = fingerprints(run_tool(C, "check", cand, v)[1])
    monkeypatch.setenv("CODEX_THREAD_ID", "t")
    code, out = approve(cand, v, fp)
    assert code == 2 and "outside Codex" in out and fp in out
    assert not (cand / "cv" / "claim_reviews.jsonl").exists()
    code, out = run_tool(C, "check", cand, v)
    assert code == 10 and "outside Codex" in out


# ---- review of PR #21: the checked text is always the printed text -------------

def pdf_text(cand, variant_path):
    code, out = run_tool("tools/build_cv.py", cand, variant_path)
    assert code == 0, out
    docx = re.search(r"wrote (.+?\.docx)", out).group(1).strip()
    pdf = docx[:-5] + ".pdf"
    assert run_tool("tools/docx_to_pdf.py", docx, pdf)[0] == 0
    from pypdf import PdfReader
    return pdf, " ".join(" ".join((pg.extract_text() or "") for pg in PdfReader(pdf).pages).split())


@pytest.mark.parametrize("forged", [
    [],                                                                     # the reviewer's probe
    [{"where": "Summary sentence 1", "text": "PMO professional.", "facts": ["experience.0.title"]}],
])
def test_a_claims_list_in_the_file_is_never_trusted(cand, forged):
    v = write_variant(cand, "probe", dict(variant(summary=KUBERNETES), _claims=forged,
                                          sections=["summary", "experience", "certifications", "education"]))
    code, out = run_tool(C, "check", cand, v)
    assert code == 10 and "Kubernetes" in out, out
    code, out = run_tool("tools/build_cv.py", cand, v)
    assert code != 0 and "REFUSED" in out, out
    # A CV built from a clean variant, verified against the forged one: FAIL.
    pdf, _ = pdf_text(cand, cand / "cv" / "variants" / "example_variant.yaml")
    code, out = run_tool("tools/verify_cv.py", cand, pdf, "--variant", v)
    assert code == 1 and "claim evidence" in out, out


def test_editing_the_summary_after_a_check_is_checked_again(cand, profile):
    v = variant(summary=[{"text": "Power BI.", "facts": ["skills.tools"]}])
    build_cv.validate(profile, v)
    build_cv.check_evidence(cand, profile, v)
    assert v["summary"] == [{"text": "Power BI.", "facts": ["skills.tools"]}]   # validate changed nothing
    v["summary"] = KUBERNETES
    build_cv.validate(profile, v)                       # no rule applies to this sentence...
    with pytest.raises(FactError, match="Kubernetes"):  # ...the evidence check does, on the new text
        build_cv.check_evidence(cand, profile, v)
    assert [c["text"] for c in claims.check(cand, profile, v)] == [KUBERNETES]
    # The same with a cited list edited in place.
    v["summary"] = [{"text": "Power BI.", "facts": ["skills.tools"]}]
    build_cv.check_evidence(cand, profile, v)
    v["summary"][0]["text"] = "Kubernetes and Power BI."
    with pytest.raises(FactError, match="kubernetes"):
        build_cv.check_evidence(cand, profile, v)


def test_editing_an_own_layout_line_after_a_check_is_checked_again(cand, profile):
    v = variant()
    v["own_lines"] = {"skills_line": {"text": "Power BI, Jira", "facts": ["skills.tools"]}}
    build_cv.validate(profile, v)
    build_cv.check_evidence(cand, profile, v)
    v["own_lines"]["skills_line"] = {"text": "Kubernetes, Power BI", "facts": ["skills.tools"]}
    with pytest.raises(FactError, match="kubernetes"):
        build_cv.check_evidence(cand, profile, v)
    assert claims.rendered(v)["own_lines"] == {"skills_line": "Kubernetes, Power BI"}


def test_every_checked_claim_is_exactly_what_the_pdf_prints(cand, profile):
    v = cand / "cv" / "variants" / "example_variant.yaml"
    _, text = pdf_text(cand, v)
    checked = claims.check(cand, profile, yaml.safe_load(v.read_text(encoding="utf-8")))
    assert checked and all(c["status"] == claims.SUPPORTED for c in checked)
    for c in checked:
        assert " ".join(c["text"].split()) in text, c["text"]
    # And the printed summary is nothing but those sentences, in order.
    summary = " ".join(c["text"] for c in checked if c["where"].startswith("Summary"))
    assert summary in text
