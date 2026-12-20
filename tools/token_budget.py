"""ESTIMATED fixed load of each agent and skill: the text it reads before working.

Every agent spawn starts cold. It reads the shared rules (AGENTS.md; in Claude
Code also CLAUDE.md, which imports it), its own instructions, the files AGENTS.md
says every session reads, and the files its own instructions say to read. This
tool adds those up against the fictional sample candidate, so a change that
bloats what every run loads shows up in review and fails the tests.

  python tools/token_budget.py [--runtime claude|codex] [--detail] [--check]

  --runtime claude (default)  .claude/agents/*.md, .claude/skills/*/SKILL.md, + CLAUDE.md
  --runtime codex             .codex/agents/*.toml (their developer_instructions) and
                              .agents/skills/*/SKILL.md, the copies generated from .claude/
  --detail                    what each total is made of
  --check                     exit 1 if anything is over its budget

These are ESTIMATES (4 characters per token), not measured model usage. They
leave out what a real run adds: the model's own system prompt and tool
definitions, run-time files (tracker rows beyond the header, queue, state,
outreach logs, postings, pages) and the conversation. For measured usage see
README -> Keeping costs down; for the browser and Codex, tools/bench/.
"""
import argparse
import re
import sys
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

import yaml

from sync_codex import third_party_skills

REPO = Path(__file__).resolve().parent.parent
SAMPLE = REPO / "examples" / "sample-candidate"
CHARS_PER_TOKEN = 4

# The shared rules each runtime loads into every session and every agent.
ALWAYS = {"claude": ["CLAUDE.md", "AGENTS.md"], "codex": ["AGENTS.md"]}

# Budgets (estimated tokens) for the fixed load of each agent / skill: the larger
# of the two runtimes, plus ~15% headroom when they were set ("default" covers the
# smaller skills). Raise one only on purpose: the PR should say what was added and
# why every run needs it.
BUDGETS = {
    "agent:application-agent": 15200,
    "agent:career-coach": 11500,
    "agent:cv-tailor": 11000,   # +200 in PR #24: the session-start update step (AGENTS.md) and `updates` (guardrails)
    "agent:interview-coach": 9000,
    "agent:job-scout": 11500,
    "agent:market-researcher": 8800,
    "agent:outreach-agent": 14100,
    "agent:pipeline-analyst": 8700,
    "skill:job-search": 11200,
    "skill:onboard": 11500,
    "default": 9800,
}

PATH_RE = re.compile(r"`((?:candidate|playbooks|markets)/[^`\s]*)`")
# A sentence (or list item) that tells the agent to read something.
READ_WORD = re.compile(r"\bread\b|\bfollow\b", re.IGNORECASE)
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z`])|\n\s*\n|\n\s*(?:[-*]|\d+\.)\s+")
# candidate/ files the sample candidate doesn't have: the template stands in.
TEMPLATES = {"lessons.md": "lessons.template.md", "applications/tracker.csv": "tracker.template.csv",
             "guardrails.yaml": "guardrails.template.yaml", "browser.yaml": "browser.template.yaml"}


def tokens(text):
    return len(text) // CHARS_PER_TOKEN


def sample_markets():
    t = yaml.safe_load((SAMPLE / "targets.yaml").read_text(encoding="utf-8")) or {}
    return [m for m in t.get("markets") or [] if (REPO / "markets" / f"{m}.md").is_file()]


class Inventory:
    """Resolves read references to files, recording what stood in for what and
    what could not be counted because it only exists during a run."""

    def __init__(self):
        self.stand_ins = {}      # label -> what was used
        self.omitted = set()     # run-time files and folders, not counted

    def resolve(self, ref):
        """[(label, Path)] for a reference such as `candidate/profile.yaml` or `markets/`."""
        if ref.startswith("candidate/"):
            rel = ref[len("candidate/"):]
            if (SAMPLE / rel).is_file():
                self.stand_ins[ref] = f"examples/sample-candidate/{rel}"
                return [(ref, SAMPLE / rel)]
            if rel in TEMPLATES:
                self.stand_ins[ref] = f"templates/{TEMPLATES[rel]}"
                if rel == "applications/tracker.csv":
                    self.omitted.add("candidate/applications/tracker.csv rows (header counted; rows grow with the search)")
                return [(ref, REPO / "templates" / TEMPLATES[rel])]
            self.omitted.add(ref)
            return []
        if ref.rstrip("/") == "markets":
            out = []
            for m in sample_markets():
                self.stand_ins["markets/<the candidate's packs>"] = "the sample's markets: " + ", ".join(sample_markets())
                out.append((f"markets/{m}.md", REPO / "markets" / f"{m}.md"))
            return out
        p = REPO / ref
        if p.is_file():
            return [(ref, p)]
        self.omitted.add(ref)
        return []


def reads_in(text):
    """Every repo or candidate file named in a sentence that says "read" or "follow"."""
    refs = []
    for sent in SENTENCE_SPLIT.split(text):
        if READ_WORD.search(sent):
            refs += PATH_RE.findall(sent)
    return refs


def session_reads():
    """The files AGENTS.md says to read 'before anything else, every session'."""
    text = (REPO / "AGENTS.md").read_text(encoding="utf-8")
    m = re.search(r"## Before anything else, every session\n(.*?)\n## ", text, re.DOTALL)
    return PATH_RE.findall(m.group(1)) if m else []


def instructions(runtime, include_third_party=False):
    """[(name, text, source file)] of every agent and skill for a runtime."""
    excluded = set() if include_third_party else third_party_skills()
    skills = [f for f in sorted((REPO / ".claude" / "skills").glob("*/SKILL.md"))
              if f.parent.name not in excluded]
    if runtime == "claude":
        items = [("agent:" + f.stem, f) for f in sorted((REPO / ".claude" / "agents").glob("*.md"))]
        items += [("skill:" + f.parent.name, f) for f in skills]
        return [(n, f.read_text(encoding="utf-8"), f) for n, f in items]
    out = []
    for f in sorted((REPO / ".codex" / "agents").glob("*.toml")):
        d = tomllib.loads(f.read_text(encoding="utf-8"))
        out.append(("agent:" + f.stem, d["developer_instructions"], f))
    ours = {p.parent.name for p in skills}
    for f in sorted((REPO / ".agents" / "skills").glob("*/SKILL.md")):
        if include_third_party or f.parent.name in ours:
            out.append(("skill:" + f.parent.name, f.read_text(encoding="utf-8"), f))
    return out


def measure(runtime="claude", include_third_party=False):
    """[(name, total, budget, parts)] plus the Inventory (stand-ins, omissions)."""
    inv = Inventory()
    always = {f: tokens((REPO / f).read_text(encoding="utf-8")) for f in ALWAYS[runtime]}
    every_session = session_reads()
    rows = []
    for name, text, src in instructions(runtime, include_third_party):
        parts = {f"shared rules: {f}": n for f, n in always.items()}
        parts[f"own instructions ({src.relative_to(REPO).as_posix()})"] = tokens(text)
        seen = set()
        for origin, refs in (("AGENTS.md: every session", every_session), ("own instructions", reads_in(text))):
            for ref in refs:
                for label, p in inv.resolve(ref):
                    if p not in seen:
                        seen.add(p)
                        parts[f"{label}  [{origin}]"] = tokens(p.read_text(encoding="utf-8"))
        total = sum(parts.values())
        rows.append((name, total, BUDGETS.get(name, BUDGETS["default"]), parts))
    return rows, inv


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runtime", choices=["claude", "codex"], default="claude")
    ap.add_argument("--check", action="store_true", help="exit 1 if anything is over budget")
    ap.add_argument("--detail", action="store_true", help="show what each total is made of")
    ap.add_argument("--include-third-party", action="store_true",
                    help="also measure installed external skills (default checks repository skills)")
    a = ap.parse_args()
    rows, inv = measure(a.runtime, a.include_third_party)
    over = []
    print(f"ESTIMATED fixed load per agent/skill, runtime {a.runtime} (characters / {CHARS_PER_TOKEN}; "
          "not measured model usage)")
    print(f"{'what':28s} {'~tokens':>8s} {'budget':>7s}")
    for name, total, budget, parts in rows:
        flag = "  OVER BUDGET" if total > budget else ""
        print(f"{name:28s} {total:8d} {budget:7d}{flag}")
        if a.detail:
            for k, v in parts.items():
                print(f"    {v:6d}  {k}")
        if total > budget:
            over.append(name)
    print("\nStand-ins (the sample candidate or a template replaces candidate/ files):")
    for k, v in sorted(inv.stand_ins.items()):
        print(f"  {k} -> {v}")
    print("Not counted (exist only during a run, or grow with it):")
    for k in sorted(inv.omitted):
        print(f"  {k}")
    if a.check and over:
        print(f"\nOver budget: {', '.join(over)}. Trim what every run loads, or raise the budget on purpose "
              "in tools/token_budget.py and say why in the PR.")
        sys.exit(1)


if __name__ == "__main__":
    main()
