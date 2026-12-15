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
