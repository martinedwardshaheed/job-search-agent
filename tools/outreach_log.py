"""The outreach log (candidate/outreach/YYYY-MM-DD-<person>.md, one file per send).

  python tools/outreach_log.py index  <candidate_dir>                 one line per person
  python tools/outreach_log.py person <candidate_dir> --name "Jane Doe"   that person's full history

`index` is what outreach-agent reads at the start of a run instead of every file:
who was contacted, how often, when last, on which channel and with what status.
Before contacting someone it opens that person's full history with `person`
(never contact the same person twice without a reason; follow-ups quote the
earlier message). Channel and status come from the log's own lines
("channel: ...", "status: ..."); a file without them still counts.
"""
import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})-(.+)\.md$")
FIELD = re.compile(r"^\s*[-*]?\s*\**(channel|status)\**\s*[:=]\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


def entries(candidate_dir):
    d = Path(candidate_dir) / "outreach"
    out = []
    for f in sorted(d.glob("*.md")) if d.is_dir() else []:
        m = NAME.match(f.name)
        if not m:
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        fields = {k.lower(): v for k, v in FIELD.findall(text)}
        out.append({"date": m.group(1), "person": m.group(2), "file": f,
                    "channel": fields.get("channel", ""), "status": fields.get("status", "")})
    return out


def cmd_index(c):
    people = defaultdict(list)
    for e in entries(c):
        people[slug(e["person"])].append(e)
    total = sum(len(v) for v in people.values())
    print(f"outreach: {len(people)} people, {total} logged send(s)")
    print("person | sends | first | last | last channel | last status")
    for key in sorted(people, key=lambda k: people[k][-1]["date"], reverse=True):
        es = people[key]
        last = es[-1]
        print(f"  {last['person']} | {len(es)} | {es[0]['date']} | {last['date']} | "
              f"{last['channel'] or '?'} | {last['status'] or '?'}")


def cmd_person(c, name):
    want = slug(name)
    every = entries(c)
    hits = [e for e in every if slug(e["person"]) == want]
    if not hits:
        partial = sorted({e["person"] for e in every if want and want in slug(e["person"])})
        if partial:
            print(f"No exact match for {name!r}. Logged names containing it: {', '.join(partial)}")
            print("Run again with the exact name.")
        else:
            print(f"No outreach logged for {name!r}.")
        return
    for e in hits:
        print(f"===== {e['file'].name}")
        print(e["file"].read_text(encoding="utf-8", errors="replace").rstrip())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["index", "person"])
    ap.add_argument("candidate_dir")
    ap.add_argument("--name")
    a = ap.parse_args()
    if a.command == "index":
        cmd_index(a.candidate_dir)
    else:
        if not a.name:
            sys.exit("--name is required")
        cmd_person(a.candidate_dir, a.name)


if __name__ == "__main__":
    main()
