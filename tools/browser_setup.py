"""Choose how the agents drive a browser on this machine.

Writes candidate/browser.yaml (the ONE definition of the browser mode) and
configures the runtime you use:

  --runtime claude (default)  registers a machine-local "playwright" MCP server in
                              Claude Code with the matching options. Local scope
                              overrides the shared .mcp.json for this machine only.
  --runtime codex             never calls Claude Code. Prints the exact
                              [mcp_servers.playwright] block for Codex's config.toml.
                              `python tools/selftest.py --runtime codex` then checks
                              that Codex's config matches browser.yaml.

  python tools/browser_setup.py show
  python tools/browser_setup.py set playwright-profile [--browser chrome|msedge|firefox|webkit]
                                    [--headless | --no-headless] [--user-data-dir PATH]
  python tools/browser_setup.py set playwright-attach  [--browser chrome|msedge] [--profile-dir-name "Profile 1"]
  python tools/browser_setup.py set playwright-cdp     --cdp-endpoint http://localhost:9222
  python tools/browser_setup.py set claude-in-chrome
  python tools/browser_setup.py set manual --confirm-manual   (agents will NOT apply for you)
  python tools/browser_setup.py reset        (back to the shared default in .mcp.json)

Add --dry-run to print what would change without changing anything, and
--candidate-dir DIR to use another workspace than candidate/ (e.g. candidate-alex).
Switching engines resets the Playwright options to the defaults first, so an
option from a previous engine (e.g. --headless) never lingers.
On Windows the server is registered as "cmd /c npx ...", which native Windows needs.
After any change: restart Claude Code or Codex so the browser tools reload.
"""
import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    try:
        import tomli as tomllib
    except ModuleNotFoundError:
        tomllib = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import REPO  # noqa: E402

import yaml  # noqa: E402

ENGINES = ["playwright-profile", "playwright-attach", "playwright-cdp", "claude-in-chrome", "manual"]
TEMPLATE = REPO / "templates" / "browser.template.yaml"
# Pinned to the version this repo was tested with. Keep in step with .mcp.json
# and .codex/config.toml (tests/test_config.py checks they agree).
PLAYWRIGHT_MCP = "@playwright/mcp@0.0.87"
BASE = ["npx", "-y", PLAYWRIGHT_MCP]
CANDIDATE = REPO / "candidate"           # changed by --candidate-dir
BROWSER_FILE = CANDIDATE / "browser.yaml"


def set_candidate_dir(name):
    global CANDIDATE, BROWSER_FILE
    CANDIDATE = (REPO / name) if not Path(name).is_absolute() else Path(name)
    BROWSER_FILE = CANDIDATE / "browser.yaml"


def template_playwright():
    return copy.deepcopy((yaml.safe_load(TEMPLATE.read_text(encoding="utf-8")) or {}).get("playwright") or {})


# Tests switch this instead of os.name: patching os.name breaks pathlib on Python 3.10.
WINDOWS = os.name == "nt"


def server_command(args):
    """Native Windows can't start npx directly as an MCP server process."""
    return (["cmd", "/c"] + args) if WINDOWS else args

HELP_AFTER = {
    "playwright-profile": "A separate browser window opens the first time an agent browses. "
                          "Log in to your email, LinkedIn and job boards there once; the logins persist.",
    "playwright-attach": "Install the 'Playwright Extension' in your Chrome/Edge (Chrome Web Store), "
                         "keep the browser open, and approve the connection when it asks. Agents will "
                         "work in a separate tab group; don't use those tabs while they run.",
    "playwright-cdp": "Start your browser with remote debugging before Claude Code, e.g.\n"
                      '  chrome --remote-debugging-port=9222 --user-data-dir="%USERPROFILE%\\jsa-chrome"\n'
                      "Use a dedicated profile folder: Chrome refuses remote debugging on your main profile.",
    "claude-in-chrome": "Install Anthropic's 'Claude in Chrome' extension, sign in, and enable it in Claude "
                        "Code (see the Claude Code docs: Chrome integration). Agents will use its tools. "
                        "If it can't upload files into a form, agents will stop and ask you to attach the CV.",
    "manual": "Manual mode is on: the agents will NOT apply for you. They'll hand you a fill sheet "
              "(answers, files, links) for each application and the text of each message; you submit "
              "or send it, then tell the agent (e.g. 'submitted Fabrikam'). To switch back to automatic "
              "applying: python tools/browser_setup.py set playwright-profile",
}


def load():
    src = BROWSER_FILE if BROWSER_FILE.exists() else TEMPLATE
    return yaml.safe_load(src.read_text(encoding="utf-8")) or {}


def save(cfg, dry):
    text = TEMPLATE.read_text(encoding="utf-8").split("engine:", 1)[0]  # keep the explanatory header
    body = yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True)
    if dry:
        print(f"--- would write {BROWSER_FILE}:\n{body}")
        return
    CANDIDATE.mkdir(parents=True, exist_ok=True)
    BROWSER_FILE.write_text(text + body, encoding="utf-8")
    print(f"wrote {BROWSER_FILE}")


def playwright_args(cfg):
    p = cfg.get("playwright") or {}
    eng = cfg["engine"]
    args = list(BASE)
    if eng == "playwright-attach":
        args.append("--extension")
        if p.get("browser") in ("chrome", "msedge"):
            args += ["--browser", p["browser"]]
        if p.get("profile_dir_name"):
            args += ["--profile-dir-name", p["profile_dir_name"]]
    elif eng == "playwright-cdp":
        if not p.get("cdp_endpoint"):
            sys.exit("playwright-cdp needs --cdp-endpoint (e.g. http://localhost:9222)")
        args += ["--cdp-endpoint", p["cdp_endpoint"]]
    else:
        if p.get("browser") and p["browser"] != "chrome":
            args += ["--browser", p["browser"]]
        if p.get("headless"):
            args.append("--headless")
        if p.get("user_data_dir"):
            args += ["--user-data-dir", str(Path(p["user_data_dir"]).expanduser().resolve())]
    args += [str(a) for a in (p.get("extra_args") or [])]
    return args


# ---------------------------------------------------------------- Codex
CODEX_PROJECT = REPO / ".codex" / "config.toml"
CODEX_USER = Path.home() / ".codex" / "config.toml"


def codex_block(cfg):
    """The exact Codex config for this browser.yaml."""
    cmd = server_command(playwright_args(cfg))
    return ("[mcp_servers.playwright]\n"
            f"command = {json.dumps(cmd[0])}\n"
            f"args = {json.dumps(cmd[1:])}\n"
            "startup_timeout_sec = 120\n")


def _unwrap(cmd):
    return cmd[2:] if len(cmd) > 2 and cmd[0].lower() in ("cmd", "cmd.exe") and cmd[1].lower() == "/c" else cmd


def codex_server(paths=None):
    """(file, [command, *args]) of the playwright server Codex will load: the
    project config of a trusted checkout first, then the user config."""
    if tomllib is None:
        return None, None
    for f in paths or (CODEX_PROJECT, CODEX_USER):
        f = Path(f)
        if not f.exists():
            continue
        try:
            srv = (tomllib.loads(f.read_text(encoding="utf-8")).get("mcp_servers") or {}).get("playwright")
        except (tomllib.TOMLDecodeError, OSError):
            continue
        if srv:
            return f, [str(srv.get("command", ""))] + [str(a) for a in srv.get("args") or []]
    return None, None


def codex_mismatch(cfg, paths=None):
    """None if Codex's browser config matches browser.yaml, else the problem in words."""
    engine = cfg.get("engine")
    f, actual = codex_server(paths)
    if engine == "claude-in-chrome":
        return "engine 'claude-in-chrome' is a Claude Code extension; Codex can't use it. " \
               "Choose a Playwright engine or manual: python tools/browser_setup.py --runtime codex set ..."
    if not str(engine).startswith("playwright"):
        return None                       # manual: no browser server needed
    if tomllib is None:
        return "can't read TOML on this Python: pip install -r tools/requirements-dev.txt"
    if actual is None:
        return "no [mcp_servers.playwright] in .codex/config.toml or ~/.codex/config.toml"
    expected = playwright_args(cfg)
    if _unwrap(actual) != expected:
        return (f"{f} starts {' '.join(actual)!r} but browser.yaml (engine {engine}) needs "
                f"{' '.join(server_command(expected))!r}")
    return None


def claude(args, dry):
    exe = shutil.which("claude")
    cmd = [exe or "claude"] + args
    print("$", " ".join(f'"{c}"' if " " in c else c for c in cmd))
    if dry:
        return 0
    if not exe:
        sys.exit("Claude Code CLI not found on PATH. Run the command above yourself once it is installed.")
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip()
    if out:
        print("  " + out.replace("\n", "\n  "))
    return r.returncode


def remove_local(dry):
    # Ignore "not found": there may be no local override yet.
    claude(["mcp", "remove", "playwright", "-s", "local"], dry)


MANUAL_WARNING = """
!! MANUAL MODE: the agents will NOT apply to any job for you.
   They find jobs and prepare CVs and answers, but you fill in and submit
   every application yourself. Job search is also weaker (no LinkedIn or
   logged-in job boards).
   If that's what you want, run the same command again with --confirm-manual.
   If you want the agents to apply for you: python tools/browser_setup.py set playwright-profile
"""


def cmd_set(a):
    if a.engine == "manual" and not a.confirm_manual:
        print(MANUAL_WARNING)
        sys.exit(2)
    cfg = load()
    if cfg.get("engine") != a.engine:   # don't carry options over from another engine
        cfg["playwright"] = template_playwright()
    cfg["engine"] = a.engine
    p = cfg.setdefault("playwright", {})
    for key in ("browser", "user_data_dir", "profile_dir_name", "cdp_endpoint"):
        val = getattr(a, key)
        if val is not None:
            p[key] = val
    if a.headless:
        p["headless"] = True
    if a.no_headless:
        p["headless"] = False
    if a.engine == "playwright-attach" and p.get("browser") not in ("chrome", "msedge"):
        p["browser"] = "chrome"
    cfg["can_upload_files"] = a.engine.startswith("playwright")

    if a.runtime == "codex" and a.engine == "claude-in-chrome":
        sys.exit("Claude in Chrome is a Claude Code extension; Codex can't use it. "
                 "Choose a Playwright engine or manual.")
    save(cfg, a.dry_run)
    if a.runtime == "codex":
        print_codex(cfg)
        print("\nNext:", HELP_AFTER[a.engine])
        print("Then restart Codex and run: python tools/selftest.py --runtime codex")
        return
    remove_local(a.dry_run)
    if a.engine.startswith("playwright"):
        rc = claude(["mcp", "add", "playwright", "-s", "local", "--"] + server_command(playwright_args(cfg)),
                    a.dry_run)
        if rc:
            sys.exit("Could not register the browser server; see the message above.")
    print("\nNext:", HELP_AFTER[a.engine])
    print("Then restart Claude Code (/exit, then claude) so the browser tools reload.")


def print_codex(cfg):
    if not str(cfg.get("engine")).startswith("playwright"):
        print("\nCodex: no browser server is needed for this engine. Leave or remove the "
              "[mcp_servers.playwright] block; the agents won't drive a browser.")
        return
    problem = codex_mismatch(cfg)
    if not problem:
        print("\nCodex: the playwright server in your Codex config already matches. Nothing to change.")
        return
    print("\nCodex: put this block in .codex/config.toml in this checkout (replace the existing "
          "[mcp_servers.playwright] block), or in ~/.codex/config.toml if your client can't load "
          "project config. Keep exactly one such block per file.\n")
    print(codex_block(cfg))
    print(f"(now: {problem})")


def cmd_reset(a):
    cfg = load()
    cfg["engine"] = "playwright-profile"
    cfg["playwright"] = template_playwright()
    cfg["can_upload_files"] = True
    save(cfg, a.dry_run)
    if a.runtime == "codex":
        print_codex(cfg)
        return
    remove_local(a.dry_run)
    print("Back to the shared default (.mcp.json). Restart Claude Code.")


def cmd_show(runtime="claude"):
    cfg = load()
    origin = str(BROWSER_FILE) if BROWSER_FILE.exists() else f"default (no {BROWSER_FILE} yet)"
    print(f"engine: {cfg.get('engine')}   [{origin}]")
    print(yaml.safe_dump(cfg.get("playwright") or {}, sort_keys=False).strip())
    if cfg.get("engine", "").startswith("playwright"):
        print("server command:", " ".join(server_command(playwright_args(cfg))))
    if runtime == "codex":
        print_codex(cfg)
        return
    exe = shutil.which("claude")
    if exe:
        r = subprocess.run([exe, "mcp", "get", "playwright"], cwd=REPO, capture_output=True, text=True)
        print("\nclaude mcp get playwright:\n  " + (r.stdout + r.stderr).strip().replace("\n", "\n  "))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--candidate-dir", default="candidate", help="workspace folder (default: candidate)")
    ap.add_argument("--runtime", choices=["claude", "codex"], default="claude",
                    help="which agent runtime to configure (default: claude)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show")
    r = sub.add_parser("reset")
    r.add_argument("--dry-run", action="store_true")
    s = sub.add_parser("set")
    s.add_argument("engine", choices=ENGINES)
    s.add_argument("--browser", choices=["chrome", "msedge", "firefox", "webkit"])
    hl = s.add_mutually_exclusive_group()
    hl.add_argument("--headless", action="store_true")
    hl.add_argument("--no-headless", action="store_true")
    s.add_argument("--user-data-dir")
    s.add_argument("--profile-dir-name")
    s.add_argument("--cdp-endpoint")
    s.add_argument("--confirm-manual", action="store_true",
                   help="required for 'manual': confirms the agents will NOT apply for you")
    s.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    set_candidate_dir(a.candidate_dir)
    if a.cmd == "show":
        cmd_show(a.runtime)
    elif a.cmd == "reset":
        cmd_reset(a)
    else:
        cmd_set(a)


if __name__ == "__main__":
    main()
