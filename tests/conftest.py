"""Shared fixtures. Every test works on a COPY of the fictional sample candidate."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))


@pytest.fixture(autouse=True)
def not_inside_codex(monkeypatch):
    """Tests run as if outside Codex, even when someone runs them from a Codex session:
    policy.py treats `approve` differently inside Codex. Tests that need Codex set it."""
    for k in ("CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "CODEX_THREAD_ID", "CODEX_HOME"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def cand(tmp_path):
    """A throwaway candidate workspace copied from examples/sample-candidate."""
    dst = tmp_path / "cand"
    shutil.copytree(REPO / "examples" / "sample-candidate", dst)
    (dst / "applications").mkdir()
    shutil.copy2(REPO / "templates" / "tracker.template.csv", dst / "applications" / "tracker.csv")
    return dst


@pytest.fixture
def profile(cand):
    return yaml.safe_load((cand / "profile.yaml").read_text(encoding="utf-8"))


def run_tool(*args):
    """Run a tool the way a user would; returns (returncode, combined output)."""
    r = subprocess.run([sys.executable, *map(str, args)], cwd=REPO, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout + r.stderr


def write_variant(cand, name, data):
    path = cand / "cv" / "variants" / f"{name}.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


# ---- a fit-cleared application (issue #19): the tailored CV, its saved posting and a
# current FITS check, which policy.py requires before any application write.
FIT_URL = "https://careers.fabrikam.example/jobs/pmo-analyst-123"
FIT_CV = "cv/out/ALEX_SAMPLE_RIVERA_CV_fabrikam_pmo_analyst.pdf"
FIT_REPORT = "cv/fit/example_fit.yaml"
FIT_POSTING = REPO / "examples" / "sample-postings" / "fabrikam_pmo_analyst.txt"


@pytest.fixture(scope="session")
def fitted_cv(tmp_path_factory):
    """The tailored example CV as PDF bytes, built once per test session."""
    import re
    work = tmp_path_factory.mktemp("fitted") / "cand"
    shutil.copytree(REPO / "examples" / "sample-candidate", work)
    code, out = run_tool("tools/build_cv.py", work, work / "cv" / "variants" / "example_variant.yaml")
    assert code == 0, out
    docx = re.search(r"wrote (.+?\.docx)", out).group(1).strip()
    assert run_tool("tools/docx_to_pdf.py", docx, docx[:-5] + ".pdf")[0] == 0
    return Path(docx[:-5] + ".pdf").read_bytes()


def save_fit_posting(cand, text=None, job_url=FIT_URL, application_id=""):
    f = cand / "posting.txt"
    f.write_text(text if text is not None else FIT_POSTING.read_text(encoding="utf-8"), encoding="utf-8")
    extra = ["--application_id", application_id] if application_id else []
    code, out = run_tool("tools/postings.py", "save", cand, "--company", "Fabrikam", "--role_title",
                         "PMO Analyst", "--job_url", job_url, "--file", f, *extra)
    assert code == 0, out


def clear_application(cand, cv_bytes):
    """Put the tailored CV in place, save its posting and run the fit check (FITS).
    Returns the action's `application` block for this requisition."""
    (cand / FIT_CV).parent.mkdir(parents=True, exist_ok=True)
    (cand / FIT_CV).write_bytes(cv_bytes)
    save_fit_posting(cand)
    code, out = run_tool("tools/fit_report.py", "check", cand, cand / FIT_REPORT)
    assert code == 0 and "VERDICT: FITS" in out, out
    return dict(FIT_APPLICATION)


FIT_APPLICATION = {"company": "Fabrikam", "role_title": "PMO Analyst", "job_url": FIT_URL,
                   "application_id": "", "fit_report": FIT_REPORT, "cv": FIT_CV}


@pytest.fixture
def site(tmp_path):
    """The mock application site (tools/bench/mock_ats.py); its log records every
    upload, answer and submission that reached it."""
    import socket
    import time
    import urllib.request
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = tmp_path / "mock.jsonl"
    p = subprocess.Popen([sys.executable, str(REPO / "tools" / "bench" / "mock_ats.py"),
                          "--port", str(port), "--log", str(log)])
    for _ in range(50):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/jobs/pmo-analyst", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    log.touch()
    yield f"http://127.0.0.1:{port}", log
    p.terminate()
    p.wait()


def site_events(log, event):
    return sum(1 for x in log.read_text(encoding="utf-8").splitlines() if f'"event": "{event}"' in x)


def submissions(log):
    return site_events(log, "submitted")
