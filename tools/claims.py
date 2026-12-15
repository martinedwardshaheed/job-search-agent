#!/usr/bin/env python3
"""Evidence for every free-text CV claim: each one cites the profile facts it rests on.

    python tools/claims.py check   candidate <variant.yaml>
    python tools/claims.py approve candidate <variant.yaml> --fingerprint <fp>   (the candidate's yes)

What counts as a claim: each summary sentence, each re-worded experience bullet,
and each own-layout line. The title line has its own stricter check in build_cv.py.

How a claim cites its evidence (in the variant):

    summary:
      - text: "PMP-certified PMO professional with 4 years 7 months in dedicated PMO roles."
        facts: [certifications.0, tenure_statements.0]
    experience:
      - employer: "Northwind Telecom"
        bullets:
          - {from: 1, text: "Built Power BI dashboards for leadership.", facts: [skills.tools]}

A re-worded bullet always cites its source bullet and its own role's title,
employer and tools; `facts` adds more. Fact references are paths into
profile.yaml (experience.0.bullets.1, skills.tools, certifications.0, ...).
Identity, salary, private fields, references and gap answers can't be cited.

The automated check is mechanical, and says so: every word of substance in the
claim must appear in the cited facts (after light stemming; function words and
numbers aside: numbers have their own check in build_cv.py). It catches a claim
that brings in something the facts don't mention ("Kubernetes", "expert", "led"
where the bullet says "supported"). It does not understand meaning: a claim made
only of the facts' own words can still mislead, so the agent still reads every
claim and the candidate still reviews the documents.

Every claim gets one status:
  SUPPORTED     cites facts that exist and uses only their words
  REVIEWED      the candidate approved this exact wording against these exact facts
  NEEDS REVIEW  no facts cited, a reference that doesn't exist, or words the facts
                don't contain. build_cv.py and verify_cv.py refuse the CV until each
                one is reworded, cited properly, or approved by the candidate.

An approval is bound to the claim's exact wording, the cited references and the
text of the cited facts (a claim that cites nothing is bound to the whole profile).
Edit any of them and the claim needs review again. Approving never adds anything
to profile.yaml.

`approve` is the candidate's yes: run it as its own command, never chained, never
allow-listed (AGENTS.md). Inside Codex it always refuses and prints the command
for the candidate to run in their own terminal, like policy.py approve.

Exit codes (check): 0 every claim SUPPORTED or REVIEWED, 10 some NEEDS REVIEW,
2 a malformed variant. approve: 0 recorded, 2 refused.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import file_lock, load_yaml, norm  # noqa: E402

SUPPORTED, REVIEWED, NEEDS_REVIEW = "SUPPORTED", "REVIEWED", "NEEDS REVIEW"
SHORT_FP = 12

# Parts of the profile a claim may never cite: they are not achievements, or
# they say what the candidate has NOT done (gap answers).
NOT_CITABLE = {"salary", "private", "references", "notes_for_agents", "gaps", "never_claim_titles"}
CITABLE_IDENTITY = {"city", "country"}

# Words that carry no claim by themselves. Kept deliberately short: verbs,
# adjectives and nouns are claims ("led", "expert", "senior") and must come from
# the facts.
FUNCTION_WORDS = set("""
a an the and or but nor of in on at to for with by from as into onto across within per via
its it's their his her this that these those which who whom whose where when while is are
was were be been being has have had do does did also both each than then there here so such
""".split())

# Citing a credential licenses the words that say you hold it.
CREDENTIAL_WORDS = "certified certification certificate holder credential"
SUFFIXES = ("ational", "ations", "ation", "ments", "ment", "ings", "ing", "ness", "ies", "ied",
            "ers", "er", "ed", "es", "ly", "s")


class ClaimError(Exception):
    pass


# ------------------------------------------------------------ variant shape
def _text_and_facts(item, where):
    if isinstance(item, str):
        return item, []
    if isinstance(item, dict) and isinstance(item.get("text"), str):
        facts = item.get("facts") or []
        if not isinstance(facts, list) or not all(isinstance(f, str) for f in facts):
            raise ClaimError(f"{where}: 'facts' must be a list of profile references, e.g. [experience.0.bullets.1]")
        return item["text"], list(facts)
    raise ClaimError(f"{where}: expected text, or {{text: ..., facts: [...]}}, not {item!r}")


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?;])\s+", text or "") if s.strip()]


def rendered(variant):
    """A new dict: the variant with the text the builder prints (summary and own_lines
    as plain strings). Pure: the variant is never changed, nothing is cached, and keys
    starting with "_" from the file are dropped (they are never trusted)."""
    out = {k: v for k, v in variant.items() if not str(k).startswith("_")}
    summary = variant.get("summary")
    if isinstance(summary, list):
        out["summary"] = " ".join(_text_and_facts(item, f"summary[{i}]")[0].strip()
                                  for i, item in enumerate(summary))
    lines = variant.get("own_lines") or {}
    if lines:
        out["own_lines"] = {k: _text_and_facts(v, f"own_lines.{k}")[0] for k, v in lines.items()}
    return out


def text_claims(variant):
    """Summary sentences and own-layout lines, worked out from the variant's CURRENT
    text every time (never from a cached or serialized list)."""
    out = []
    summary = variant.get("summary")
    if isinstance(summary, list):
        for i, item in enumerate(summary):
            text, facts = _text_and_facts(item, f"summary[{i}]")
            if text.strip():
                out.append({"where": f"Summary sentence {i + 1}", "text": text.strip(), "facts": facts})
    elif summary:
        for i, s in enumerate(sentences(str(summary))):
            out.append({"where": f"Summary sentence {i + 1}", "text": s, "facts": []})
    for key, value in (variant.get("own_lines") or {}).items():
        text, facts = _text_and_facts(value, f"own_lines.{key}")
        if text.strip():
            out.append({"where": f"own_lines.{key}", "text": text.strip(), "facts": facts})
    return out


def bullet_claims(profile, variant):
    """Re-worded bullets, each citing its source bullet and its role."""
    out = []
    roles = profile.get("experience") or []
    for spec in variant.get("experience") or []:
        idx = next((i for i, r in enumerate(roles) if r.get("employer") == spec.get("employer")
                    and (not spec.get("title") or r.get("title") == spec.get("title"))), None)
        if idx is None:
            continue  # build_cv.py refuses an unknown role
        for b in spec.get("bullets") or []:
            if isinstance(b, dict) and "from" in b and "text" in b:
                _, extra = _text_and_facts({"text": b["text"], "facts": b.get("facts")},
                                           f"bullet for {spec.get('employer')}")
                context = [f"experience.{idx}.{k}" for k in ("title", "employer", "employer_description", "tools")]
                out.append({"where": f"Re-worded bullet for {spec.get('employer')}", "text": b["text"].strip(),
                            "facts": [f"experience.{idx}.bullets.{b['from']}"] + extra, "context": context})
    return out


def all_claims(profile, variant):
    return text_claims(variant) + bullet_claims(profile, variant)


# ------------------------------------------------------------ facts
def resolve(profile, ref):
    """The profile value at a dotted path, or raise ClaimError."""
    parts = ref.strip().split(".")
    if not parts or not parts[0]:
        raise ClaimError(f"empty fact reference {ref!r}")
    if parts[0] in NOT_CITABLE:
        raise ClaimError(f"{ref!r}: {parts[0]} can't be cited as evidence")
    if parts[0] == "identity" and (len(parts) != 2 or parts[1] not in CITABLE_IDENTITY):
        raise ClaimError(f"{ref!r}: only identity.city and identity.country can be cited")
    node = profile
    for p in parts:
        if isinstance(node, list) and p.isdigit() and int(p) < len(node):
            node = node[int(p)]
        elif isinstance(node, dict) and p in node:
            node = node[p]
        else:
            raise ClaimError(f"{ref!r} is not in profile.yaml")
    if node in (None, "", [], {}):
        raise ClaimError(f"{ref!r} is empty in profile.yaml")
    return node


def leaves(node):
    if isinstance(node, dict):
        for v in node.values():
            yield from leaves(v)
    elif isinstance(node, list):
        for v in node:
            yield from leaves(v)
    elif node is not None:
        yield str(node)


def stems(word):
    """The word and every form left after removing one common suffix (at least 3
    letters remain): "committees" -> committees, committee, committe."""
    return {word} | {word[: -len(s)] for s in SUFFIXES if word.endswith(s) and len(word) - len(s) >= 3}


def words(text):
    return re.findall(r"[^\W_]+(?:[+#]+)?", norm(text).replace("&", " and "))


def content_words(text):
    return [w for w in words(text) if w not in FUNCTION_WORDS and not w.isdigit()]


def evaluate(profile, claim):
    """Fill in status, reasons, fact_text and fingerprint for one claim."""
    problems, texts = [], []
    claim.setdefault("context", [])
    for ref in claim["facts"] + claim["context"]:
        try:
            node = resolve(profile, ref)
        except ClaimError as e:
            if ref in claim["facts"]:   # a role's own fields (context) may simply be absent
                problems.append(str(e))
            continue
        texts.extend(leaves(node))
        if ref.split(".")[0] == "certifications":
            texts.append(CREDENTIAL_WORDS)
    known = set().union(*(stems(w) for t in texts for w in words(t)))
    missing = []
    for w in content_words(claim["text"]):
        if not stems(w) & known and w not in missing:
            missing.append(w)
    if not claim["facts"]:
        problems.append("cites no profile facts")
    if missing:
        problems.append("words not in the cited facts: " + ", ".join(missing))
    claim["fact_text"] = texts
    bound = {"text": claim["text"], "facts": claim["facts"] + claim["context"], "fact_text": texts}
    if not claim["facts"]:
        bound["profile"] = hashlib.sha256(json.dumps(profile, sort_keys=True, default=str,
                                                     ensure_ascii=False).encode("utf-8")).hexdigest()
    claim["fingerprint"] = hashlib.sha256(json.dumps(bound, sort_keys=True, ensure_ascii=False)
                                          .encode("utf-8")).hexdigest()
    claim["reasons"] = problems
    claim["status"] = NEEDS_REVIEW if problems else SUPPORTED
    return claim


# ------------------------------------------------------------ the ledger
def ledger_path(candidate):
    return Path(candidate) / "cv" / "claim_reviews.jsonl"


def reviewed(candidate):
    p = ledger_path(candidate)
    if not p.exists():
        return set()
    return {json.loads(line)["fingerprint"] for line in p.read_text(encoding="utf-8").splitlines() if line.strip()}


def check(candidate, profile, variant):
    """Every claim of the variant, evaluated, with REVIEWED applied."""
    done = reviewed(candidate) if candidate else set()
    out = []
    for c in all_claims(profile, variant):
        evaluate(profile, c)
        if c["status"] == NEEDS_REVIEW and c["fingerprint"] in done:
            c["status"] = REVIEWED
        out.append(c)
    return out


def open_claims(candidate, profile, variant):
    return [c for c in check(candidate, profile, variant) if c["status"] == NEEDS_REVIEW]


def describe_open(claims):
    lines = [f"{len(claims)} CV claim(s) need evidence or the candidate's review "
             "(python tools/claims.py check candidate <variant>):"]
    for c in claims:
        lines.append(f"  - {c['where']}: {c['text']!r} ({'; '.join(c['reasons'])})")
    return "\n".join(lines)


# ------------------------------------------------------------ CLI
def under_codex(env=None):
    env = os.environ if env is None else env
    return any(env.get(k) for k in ("CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "CODEX_THREAD_ID"))


def approve_command(candidate, variant_file, fp):
    def q(v):
        v = str(v)
        return "'" + v.replace("'", "''") + "'" if os.name == "nt" else shlex.quote(v)
    return (f"python {q(Path(__file__).resolve())} approve {q(Path(candidate).resolve())} "
            f"{q(Path(variant_file).resolve())} --fingerprint {fp}")


def load(candidate, variant_file):
    profile = load_yaml(Path(candidate) / "profile.yaml")
    variant = load_yaml(variant_file)
    return profile, variant


def cmd_check(a):
    profile, variant = load(a.candidate, a.variant)
    claims = check(a.candidate, profile, variant)
    for c in claims:
        print(f"{c['status']:<13} {c['where']}: {c['text']}")
        print(f"              facts: {', '.join(c['facts']) or 'none cited'}")
        if c["status"] == NEEDS_REVIEW:
            for r in c["reasons"]:
                print(f"              - {r}")
            fp = c["fingerprint"][:SHORT_FP]
            print(f"              fingerprint: {fp}")
    need = [c for c in claims if c["status"] == NEEDS_REVIEW]
    print(f"\n{len(claims)} claims: {len(claims) - len(need)} clear, {len(need)} need review. "
          "COVERAGE: mechanical word match against the cited facts; it does not judge meaning.")
    if need:
        print("For each claim that needs review: reword it with the facts' own words, cite the facts "
              "it rests on, or remove it. Only if the candidate confirms the exact wording is true, "
              + ("they run in their own terminal, outside Codex:" if under_codex()
                 else "run as its own command (never chained, never allow-listed):"))
        for c in need:
            print(f"  {approve_command(a.candidate, a.variant, c['fingerprint'][:SHORT_FP])}")
        return 10
    return 0


def cmd_approve(a):
    profile, variant = load(a.candidate, a.variant)
    claims = check(a.candidate, profile, variant)
    given = (a.fingerprint or "").strip().lower()
    hit = [c for c in claims if len(given) >= SHORT_FP and c["fingerprint"].startswith(given)]
    if under_codex():
        print("REFUSED: Codex can't verify the candidate confirmed this claim. Nothing recorded. "
              "The candidate runs, in their own terminal outside Codex:")
        print(f"  {approve_command(a.candidate, a.variant, given or '<fingerprint>')}")
        return 2
    if not hit:
        print(f"REFUSED: no claim in {a.variant} has fingerprint {given!r} now. Its wording or the facts "
              "it cites changed after the candidate saw it. Run check again and show the current claim.")
        return 2
    c = hit[0]
    if c["status"] != NEEDS_REVIEW:
        print(f"nothing to record: {c['where']} is already {c['status']}")
        return 0
    path = ledger_path(a.candidate)
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"fingerprint": c["fingerprint"], "where": c["where"], "text": c["text"], "facts": c["facts"],
             "variant": Path(a.variant).name, "approved_at": dt.datetime.now().isoformat(timespec="seconds")}
    with file_lock(path.with_name(".claim_reviews.lock"), what="The claim reviews"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    print(f"recorded the candidate's review of {c['where']} [{c['fingerprint'][:SHORT_FP]}]: valid for this "
          "exact wording and these exact facts only. Nothing was added to profile.yaml.")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["check", "approve"])
    p.add_argument("candidate")
    p.add_argument("variant")
    p.add_argument("--fingerprint")
    a = p.parse_args(argv)
    try:
        return {"check": cmd_check, "approve": cmd_approve}[a.command](a)
    except ClaimError as e:
        print(f"REFUSED: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
