"""Check that setup is complete and the document pipeline works end to end.

Runs on the FICTIONAL sample candidate in a temporary folder; it never touches
candidate/. Exit code 1 if a required check fails.

Usage: python tools/selftest.py [--runtime claude|codex] [--skip-claude]

  --runtime claude  (default) checks Claude Code: CLI, MCP registration, skills.
  --runtime codex   checks Codex instead and never needs the Claude CLI: Codex
                    skill locations, and that Codex's browser config matches
                    candidate/browser.yaml.
  --skip-claude     Claude runtime without the Claude CLI checks (e.g. CI).

The Playwright browser server is only required in the Playwright engines.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Windows consoles/pipes may default to a legacy code page; never crash on a character.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

REPO = Path(__file__).resolve().parent.parent
PY = sys.executable
results = []


def check(name, ok, fix="", required=True):
    results.append((name, ok, fix, required))
    mark = "OK  " if ok else ("FAIL" if required else "WARN")
    print(f"[{mark}] {name}" + ("" if ok or not fix else f"\n        fix: {fix}"))


def run(args, cwd=REPO, timeout=120):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)


def arg(name, default):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    for a in sys.argv:
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return default


def main():
    skip_claude = "--skip-claude" in sys.argv
    runtime = arg("--runtime", "claude")
    if runtime not in ("claude", "codex"):
        sys.exit("--runtime must be claude or codex")
    print(f"       runtime: {runtime}")

    check("Python 3.10+", sys.version_info >= (3, 10), "install Python 3.10 or newer")
    for mod, pkg in (("docx", "python-docx"), ("reportlab", "reportlab"), ("pypdf", "pypdf"), ("yaml", "PyYAML")):
        try:
            __import__(mod)
            check(f"python package {pkg}", True)
        except ImportError:
            check(f"python package {pkg}", False, "pip install -r tools/requirements.txt")

    check("Node.js / npx on PATH", shutil.which("npx") is not None, "install Node.js 18+ from nodejs.org")

    bcfg = {"engine": "playwright-profile"}
    bfile = REPO / "candidate" / "browser.yaml"
    if bfile.exists():
        try:
            import yaml
            bcfg = yaml.safe_load(bfile.read_text(encoding="utf-8")) or bcfg
        except Exception:  # noqa: BLE001
            pass
    engine = bcfg.get("engine") or "playwright-profile"
    print(f"       browser engine: {engine}" + ("" if bfile.exists() else " (default; not onboarded yet)"))

    claude = shutil.which("claude")
    if runtime == "codex":
        codex_checks(bcfg, engine)
    else:
        check("Claude Code CLI on PATH", claude is not None, "install Claude Code (see README → Setup)",
              required=not skip_claude)

    if runtime == "claude" and claude and not skip_claude:
        try:
            out = run([claude, "mcp", "list"], timeout=90).stdout
            if engine.startswith("playwright"):
                check("Playwright MCP registered", "playwright" in out.lower(),
                      "approve it when Claude Code asks, or: python tools/browser_setup.py set " + engine)
            elif engine == "claude-in-chrome":
                check("Claude in Chrome (can't be checked from here)", True)
                print("       make sure the extension is installed and enabled in Claude Code")
            check("LinkedIn MCP registered (optional)", "linkedin" in out.lower(),
                  "optional; see README → Optional: LinkedIn MCP", required=False)
        except Exception as e:  # noqa: BLE001
            check("claude mcp list", False, f"could not run it: {e}", required=False)

    r = run([PY, "tools/sync_codex.py", "--check"])
    check("Codex config in sync with .claude/ (AGENTS.md, .codex/agents, .agents/skills)",
          r.returncode == 0 and (REPO / "AGENTS.md").exists(), "python tools/sync_codex.py")
    if runtime == "claude":
        check("Codex CLI on PATH (optional, only for Codex users)", shutil.which("codex") is not None,
              "optional; see README → Using OpenAI Codex", required=False)

    if runtime == "codex":
        skills_dirs = [REPO / ".agents" / "skills", Path.home() / ".agents" / "skills",
                       Path.home() / ".codex" / "skills"]
        fix = "npx -y skills install --agent codex   (run in the repo folder)"
    else:
        skills_dirs = [REPO / ".agents" / "skills", REPO / ".claude" / "skills", Path.home() / ".claude" / "skills"]
        fix = "npx -y skills install --agent claude-code   (run in the repo folder)"
    has_resume_skills = any((d / "resume-tailor").exists() for d in skills_dirs)
    check("ResumeSkills installed (resume-tailor etc.)", has_resume_skills, fix)
    check("LibreOffice (optional, for 'own layout' CV PDFs)",
          any(shutil.which(n) for n in ("soffice", "libreoffice")) or
          Path(r"C:\Program Files\LibreOffice\program\soffice.exe").exists(),
          "optional; install LibreOffice only if candidates keep their own CV layout", required=False)

    # ---- end-to-end document pipeline on the fictional candidate
    if all(ok for n, ok, _, req in results if n.startswith("python package")):
        with tempfile.TemporaryDirectory() as tmp:
            cand = Path(tmp) / "cand"
            shutil.copytree(REPO / "examples" / "sample-candidate", cand)
            shutil.copy2(REPO / "templates" / "tracker.template.csv", cand / "tracker_seed.csv")
            ok = True
            for v in ("neutral", "example_variant"):
                r = run([PY, "tools/build_cv.py", str(cand), str(cand / "cv" / "variants" / f"{v}.yaml")])
                if r.returncode:
                    ok = False
                    print(r.stdout, r.stderr)
                    continue
                docx_path = r.stdout.split("wrote ", 1)[1].split("  (")[0].strip()
                pdf = docx_path[:-5] + ".pdf"
                r = run([PY, "tools/docx_to_pdf.py", docx_path, pdf])
                if r.returncode:
                    ok = False
                    print(r.stdout, r.stderr)
                    continue
                r = run([PY, "tools/verify_cv.py", str(cand), pdf, "--variant",
                         str(cand / "cv" / "variants" / f"{v}.yaml")])
                if r.returncode:
                    ok = False
                    print(r.stdout, r.stderr)
            check("CV build -> PDF -> verify on the sample candidate", ok)

            bad = cand / "cv" / "variants" / "bad.yaml"
            bad.write_text("key: bad\ncompany: X\ntitle: 'Business Analyst'\nsummary: 'Led a team of 40.'\n",
                           encoding="utf-8")
            r = run([PY, "tools/build_cv.py", str(cand), str(bad)])
            check("builder refuses an invented title/number", r.returncode != 0 and "REFUSED" in (r.stdout + r.stderr))
            bad.unlink()

            (cand / "applications").mkdir(exist_ok=True)
            shutil.copy2(cand / "tracker_seed.csv", cand / "applications" / "tracker.csv")
            r1 = run([PY, "tools/tracker.py", "add", str(cand), "--company", "Fabrikam", "--role_title",
                      "PMO Analyst", "--date_applied", "2026-01-05", "--apply_channel", "company-portal"])
            r2 = run([PY, "tools/tracker.py", "due", str(cand), "--today", "2026-01-30"])
            r3 = run([PY, "tools/tracker.py", "stats", str(cand)])
            check("tracker add / due / stats", all(r.returncode == 0 for r in (r1, r2, r3))
                  and "Fabrikam" in r2.stdout)

    failed = [n for n, ok, _, req in results if req and not ok]
    print("\nSELFTEST:", "PASS" if not failed else f"FAIL ({len(failed)} required check(s) failed)")
    sys.exit(1 if failed else 0)


def codex_checks(bcfg, engine):
    codex = shutil.which("codex")
    check("Codex CLI on PATH", codex is not None,
          "optional if you use the Codex app or IDE extension; see README → Using OpenAI Codex",
          required=False)
    check("Codex agents and skills present (.codex/agents, .agents/skills)",
          any((REPO / ".codex" / "agents").glob("*.toml"))
          and (REPO / ".agents" / "skills" / "job-search" / "SKILL.md").exists(),
          "python tools/sync_codex.py")
    try:
        sys.path.insert(0, str(REPO / "tools"))
        import browser_setup
    except Exception as e:  # noqa: BLE001
        check("browser config readable", False, f"pip install -r tools/requirements.txt ({e})")
        return
    if engine.startswith("playwright"):
        problem = browser_setup.codex_mismatch(bcfg)
        check(f"Codex browser server matches browser.yaml ({engine})", problem is None,
              (problem or "") + "\n        apply: python tools/browser_setup.py --runtime codex show")
        if codex:
            try:
                out = run([codex, "mcp", "list"], timeout=60).stdout
                check("Codex lists the playwright MCP server", "playwright" in out.lower(),
                      "trust this folder in Codex (it loads .codex/config.toml), then restart Codex",
                      required=False)
            except Exception as e:  # noqa: BLE001
                check("codex mcp list", False, f"could not run it: {e}", required=False)
    elif engine == "claude-in-chrome":
        check("browser engine usable in Codex", False, browser_setup.codex_mismatch(bcfg))
    else:
        check(f"browser engine {engine}: no browser server needed", True)


if __name__ == "__main__":
    os.chdir(REPO)
    main()
