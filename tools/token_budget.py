"""How much text each agent and skill loads before it does any work, in tokens.

Every agent spawn starts cold: it reads AGENTS.md (through CLAUDE.md in Claude
Code), its own instructions, and the files its instructions say to "Read first".
This tool adds those up against the fictional sample candidate, so a change that
bloats what every run loads shows up in review and fails the tests.

  python tools/token_budget.py            # table: tokens per agent / skill
  python tools/token_budget.py --check    # exit 1 if any is over its budget

Tokens are estimated at 4 characters per token (close for English prose and
YAML; it isn't the exact tokenizer, so budgets carry headroom). This measures the
fixed cost of starting work. What a run costs on top of that (pages, postings,
messages) depends on the run: see README → Keeping costs down.
"""
import argparse
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SAMPLE = REPO / "examples" / "sample-candidate"
CHARS_PER_TOKEN = 4

# Always loaded by every session and every agent.
ALWAYS = ["CLAUDE.md", "AGENTS.md"]

# Budgets (tokens) for the fixed load of each agent / skill: the measured size
# plus ~15% headroom when they were set ("default" covers the smaller skills).
# Raise one only on purpose: the PR should say what was added and why every run
# needs it.
BUDGETS = {
    "agent:application-agent": 12600,
    "agent:career-coach": 6800,
    "agent:cv-tailor": 7800,
    "agent:interview-coach": 5700,
    "agent:job-scout": 11200,
    "agent:market-researcher": 4300,
    "agent:outreach-agent": 11800,
    "agent:pipeline-analyst": 4200,
    "skill:job-search": 8100,
    "skill:onboard": 7000,
    "default": 5300,
}

PATH_RE = re.compile(r"`((?:candidate|playbooks|markets)/[^`\s]*)`")
# A sentence (or list item) that tells the agent to read something.
READ_WORD = re.compile(r"\bread\b|\bfollow\b", re.IGNORECASE)
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z`])|\n\s*\n|\n\s*(?:[-*]|\d+\.)\s+")


def tokens(text):
    return len(text) // CHARS_PER_TOKEN


def resolve(ref):
    """Map a path an agent is told to read onto a real file (the sample candidate
    stands in for candidate/). Returns (label, Path or None)."""
    if ref.startswith("candidate/"):
        rel = ref[len("candidate/"):]
        p = SAMPLE / rel
        if p.is_file():
            return ref, p
        tmpl = {"lessons.md": "lessons.template.md", "applications/tracker.csv": "tracker.template.csv",
                "guardrails.yaml": "guardrails.template.yaml", "browser.yaml": "browser.template.yaml"}.get(rel)
        if tmpl:
            return ref + " (template)", REPO / "templates" / tmpl
        return ref, None                      # a folder or run-time file: measured per run, not here
    if ref.rstrip("/") == "markets":
        return "markets/<the candidate's pack> (gulf)", REPO / "markets" / "gulf.md"
    p = REPO / ref
    return ref, (p if p.is_file() else None)


def first_reads(text):
    """The files an agent/skill is told to read: every repo or candidate file named
    in a sentence that says "read" or "follow". Folders and run-time files (queue,
    state, outreach) are measured per run, not here."""
    seen, out = set(), []
    for sent in SENTENCE_SPLIT.split(text):
        if not READ_WORD.search(sent):
            continue
        for r in PATH_RE.findall(sent):
            label, p = resolve(r)
            if p and p not in seen:
                seen.add(p)
                out.append((label, p))
    return out


def measure():
    rows = []
    base = sum(tokens((REPO / f).read_text(encoding="utf-8")) for f in ALWAYS)
    items = [("agent:" + f.stem, f) for f in sorted((REPO / ".claude" / "agents").glob("*.md"))]
    items += [("skill:" + f.parent.name, f) for f in sorted((REPO / ".claude" / "skills").glob("*/SKILL.md"))]
    for name, f in items:
        text = f.read_text(encoding="utf-8")
        reads = first_reads(text)
        parts = {"always (AGENTS.md, CLAUDE.md)": base, "own instructions": tokens(text)}
        for label, p in reads:
            parts[label] = tokens(p.read_text(encoding="utf-8"))
        total = sum(parts.values())
        rows.append((name, total, BUDGETS.get(name, BUDGETS["default"]), parts))
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="exit 1 if anything is over budget")
    ap.add_argument("--detail", action="store_true", help="show what each total is made of")
    a = ap.parse_args()
    over = []
    print(f"{'what':28s} {'tokens':>7s} {'budget':>7s}")
    for name, total, budget, parts in measure():
        flag = "  OVER BUDGET" if total > budget else ""
        print(f"{name:28s} {total:7d} {budget:7d}{flag}")
        if a.detail:
            for k, v in parts.items():
                print(f"    {v:6d}  {k}")
        if total > budget:
            over.append(name)
    if a.check and over:
        print(f"\nOver budget: {', '.join(over)}. Trim what every run loads, or raise the budget on purpose "
              "in tools/token_budget.py and say why in the PR.")
        sys.exit(1)


if __name__ == "__main__":
    main()
