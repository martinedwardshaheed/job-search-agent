"""Shared helpers for the Job Search Agent tools."""
import contextlib
import os
import re
import sys
import time
from pathlib import Path

# Windows consoles/pipes may default to a legacy code page; never crash on a character.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.exit("PyYAML is missing. Run: pip install -r tools/requirements.txt")

REPO = Path(__file__).resolve().parent.parent


def load_yaml(path):
    path = Path(path)
    if not path.exists():
        sys.exit(f"Missing file: {path}")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def candidate_paths(candidate_dir):
    c = Path(candidate_dir)
    return {
        "root": c,
        "profile": c / "profile.yaml",
        "targets": c / "targets.yaml",
        "guardrails": c / "guardrails.yaml",
        "cv_settings": c / "cv" / "settings.yaml",
        "variants": c / "cv" / "variants",
        "out": c / "cv" / "out",
        "tracker": c / "applications" / "tracker.csv",
    }


def norm(text):
    """Lower-case and collapse whitespace, for tolerant text matching."""
    return re.sub(r"\s+", " ", (text or "")).strip().lower()


def ym_label(value):
    """'2022-02' -> 'Feb 2022'; 'present' -> 'Present'; other text unchanged."""
    if not value:
        return ""
    v = str(value).strip()
    if v.lower() == "present":
        return "Present"
    m = re.fullmatch(r"(\d{4})-(\d{1,2})", v)
    if not m:
        return v
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return f"{months[int(m.group(2)) - 1]} {m.group(1)}"


def numbers_in(text):
    """Numeric tokens in a text (used to catch numbers that are not in the profile)."""
    return set(re.findall(r"\d+(?:[.,]\d+)?", text or ""))


@contextlib.contextmanager
def file_lock(path, timeout=120, what="this file"):
    """An exclusive cross-process lock (an OS file lock, so it is released if the
    process dies). Used for every read-check-write of shared state."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+b")
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    sys.exit(f"{what} is locked by another run for too long. Try again; nothing was changed.")
                time.sleep(0.02)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        f.close()
