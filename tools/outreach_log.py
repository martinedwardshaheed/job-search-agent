"""The outreach log (candidate/outreach/YYYY-MM-DD-<person>.md, one file per send).

  python tools/outreach_log.py index  <candidate_dir>                 one line per person
  python tools/outreach_log.py person <candidate_dir> --name "Jane Doe"   that person's full history

`index` is what outreach-agent reads at the start of a run instead of every file:
who was contacted, how often, when last, on which channel and with what status.
Before contacting someone it opens that person's full history with `person`
(never contact the same person twice without a reason; follow-ups quote the
earlier message). Channel and status come from the log's own lines
("channel: ...", "status: ..."); a file without them still counts.

Names are matched on two keys:
- the EXACT key keeps every letter, digit and combining mark in any script
  (ليلى and سارة stay two people; José keeps its accent), with case and separators
  normalised ("José García", "josé-garcía" and "JOSÉ_GARCÍA" are one key);
- the ASCII key drops accents ("jose-garcia"), so a log written under a plain-ASCII
  spelling is still found. It exists only when every letter and digit is Latin once
  accents are dropped: 王 Wei or ليلى have none, so 李 Wei never matches 王 Wei.

`person` prints a history only when exactly one person matches. If more than one
logged person could be the one asked for (an exact match plus a different spelling
that reads the same in ASCII, or two such spellings), it prints AMBIGUOUS with the
candidates and exits 4: confirm which person it is, then run again with that
logged name and --exact. `index` flags logged names that may be one person.
"""
import argparse
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

# Windows consoles/pipes may default to a legacy code page; names in any script must print.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})-(.+)\.md$")
FIELD = re.compile(r"^\s*[-*]?\s*\**(channel|status)\**\s*[:=]\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)


def exact_key(text):
    """Letters, digits and combining marks in any script, case-folded; anything else
    is a separator."""
    t = unicodedata.normalize("NFKC", text or "").casefold()
    keep = "".join(ch if ch.isalnum() or unicodedata.category(ch) in ("Mn", "Mc") else " " for ch in t)
    return "-".join(keep.split())


def ascii_key(text):
    """The plain-ASCII spelling with accents dropped ("José" -> "jose"). Only when every
    letter and digit survives that fold: if any non-ASCII letter or digit is left
    (王 Wei, ليلى), there is no ASCII key, because dropping it would leave a different
    name ("wei") that could match someone else."""
    t = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text or "").casefold())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    if any(ch.isalnum() and not ch.isascii() for ch in t):
        return ""
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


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


def people(c):
    """Logged sends grouped by person (exact key), oldest first."""
    out = defaultdict(list)
    for e in entries(c):
        out[exact_key(e["person"])].append(e)
    return out


def cmd_index(c):
    ppl = people(c)
    total = sum(len(v) for v in ppl.values())
    print(f"outreach: {len(ppl)} people, {total} logged send(s)")
    print("person | sends | first | last | last channel | last status")
    for key in sorted(ppl, key=lambda k: ppl[k][-1]["date"], reverse=True):
        es = ppl[key]
        last = es[-1]
        print(f"  {last['person']} | {len(es)} | {es[0]['date']} | {last['date']} | "
              f"{last['channel'] or '?'} | {last['status'] or '?'}")
    by_ascii = defaultdict(list)
    for key, es in ppl.items():
        if ascii_key(es[-1]["person"]):
            by_ascii[ascii_key(es[-1]["person"])].append(es[-1]["person"])
    for names in by_ascii.values():
        if len(names) > 1:
            print(f"MAYBE ONE PERSON (same name without accents): {', '.join(sorted(names))}")


def cmd_person(c, name, exact=False):
    ppl = people(c)
    want, want_ascii = exact_key(name), ascii_key(name)
    if not want:
        print(f"No usable name in {name!r}.")
        return 0
    match = [k for k in ppl if k == want]
    if not exact and want_ascii:
        match += [k for k in ppl if k != want and ascii_key(ppl[k][-1]["person"]) == want_ascii]
    if len(match) > 1:
        print(f"AMBIGUOUS: {len(match)} logged people could be {name!r}. Confirm which person this is "
              "before using any history, then run again with that logged name and --exact:")
        for k in match:
            es = ppl[k]
            print(f"  {es[-1]['person']} | {len(es)} send(s) | last {es[-1]['date']} | "
                  f"{es[-1]['channel'] or '?'} | {es[-1]['status'] or '?'}")
        return 4
    if not match:
        partial = sorted({es[-1]["person"] for k, es in ppl.items()
                          if want in k or (want_ascii and want_ascii in ascii_key(es[-1]["person"]))})
        if partial:
            print(f"No exact match for {name!r}. Logged names containing it: {', '.join(partial)}")
            print("Run again with the exact name.")
        else:
            print(f"No outreach logged for {name!r}.")
        return 0
    es = ppl[match[0]]
    if match[0] != want:
        print(f"(logged under the spelling {es[-1]['person']!r})")
    for e in es:
        print(f"===== {e['file'].name}")
        print(e["file"].read_text(encoding="utf-8", errors="replace").rstrip())
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["index", "person"])
    ap.add_argument("candidate_dir")
    ap.add_argument("--name")
    ap.add_argument("--exact", action="store_true", help="only the logged name given, no other spelling")
    a = ap.parse_args()
    if a.command == "index":
        cmd_index(a.candidate_dir)
    else:
        if not a.name:
            sys.exit("--name is required")
        sys.exit(cmd_person(a.candidate_dir, a.name, a.exact))


if __name__ == "__main__":
    main()
