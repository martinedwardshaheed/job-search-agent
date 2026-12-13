"""Create the candidate/ workspace from the templates. Never overwrites existing files.

Usage: python tools/init_candidate.py [candidate_dir]   (default: candidate)
"""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import REPO  # noqa: E402

FOLDERS = ["inputs", "cv/variants", "cv/out", "applications", "queue", "queue/fill-sheets", "state",
           "outreach", "interview", "reviews", "evidence"]
COPIES = {
    "templates/profile.template.yaml": "profile.yaml",
    "templates/guardrails.template.yaml": "guardrails.yaml",
    "templates/targets.template.yaml": "targets.yaml",
    "templates/lessons.template.md": "lessons.md",
    "templates/tracker.template.csv": "applications/tracker.csv",
    "templates/cv-settings.template.yaml": "cv/settings.yaml",
    "templates/browser.template.yaml": "browser.yaml",
}


def main():
    root = REPO / (sys.argv[1] if len(sys.argv) > 1 else "candidate")
    for f in FOLDERS:
        (root / f).mkdir(parents=True, exist_ok=True)
    for src, dst in COPIES.items():
        target = root / dst
        if target.exists():
            print("kept    ", target.relative_to(REPO))
        else:
            shutil.copy2(REPO / src, target)
            print("created ", target.relative_to(REPO))
    note = ("It is gitignored, so personal data stays on this machine."
            if root.name == "candidate" or root.name.startswith("candidate-")
            else "WARNING: only candidate/ and candidate-*/ are gitignored. Don't commit this folder.")
    print(f"\nWorkspace ready at {root}. {note}")


if __name__ == "__main__":
    main()
