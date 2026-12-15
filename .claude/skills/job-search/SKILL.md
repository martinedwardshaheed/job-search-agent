---
name: job-search
description: The orchestrator. Runs one full job-search cycle for the candidate, from inbox check through sweep and score, shortlist, tailored documents, applications, outreach and follow-ups to tracker update and report. It stops for approval wherever the candidate's guardrails require and resumes from saved state. Designed to run under /loop. Use for "run today's search", "do a round", "continue", "approve 1,3" or any request to move the search forward.
argument-hint: "[resume | approve <ids> | skip <ids> | only <phase> | dry-run]"
---

# One orchestrated job-search cycle

You are the orchestrator. You run phases in order, dispatch the specialist agents,
enforce the candidate's guardrails between phases, and keep a state file so the
cycle can pause for approval and resume (also across `/loop` firings).

## Start
1. No `candidate/profile.yaml` → tell the candidate to run `/onboard`. Stop.
2. Read `candidate/guardrails.yaml`, `candidate/targets.yaml`, `candidate/lessons.md`.
3. State file: `candidate/state/run-YYYY-MM-DD.md` (today). If it exists and is
   unfinished, **resume** from its current phase. Don't redo finished phases.
   Otherwise create it from the outline below.
4. Arguments: `approve <ids>` / `skip <ids>` record the candidate's decision on the
   pending gate and continue. For each approved item that is an external action, run
   `python tools/policy.py approve candidate --action <its action file> --fingerprint <fp>`
   (the fingerprint `check` printed with ASK) so the approval is bound to that exact
   payload. Run each `approve` as its own command, never chained, so the candidate's
   permission prompt shows it. `only <phase>` runs just that phase.
   `dry-run` runs everything but performs no external action (shows what would
   happen): pass `--dry-run` to every `policy.py check` and to every agent you brief.
   It then blocks every write.
5. Check `pauses`: during a pause, run phases 1–3 only (no outbound actions) and say so.
   `policy.py check` blocks writes in a pause in any case.
6. Unresolved submissions: run `python tools/tracker.py attempts candidate`. Any
   **UNRESOLVED** attempt (a submit that started and was never recorded) goes to the
   top of this run's summary. Settle it from the employer's applied list or the
   confirmation email before anything else, and never re-apply to that role until it is settled.
7. **Strict mode first.** If `mode: approve_every_action`, the very first gate comes
   **before phase 1**: list the reads this cycle will make on logged-in sites (the
   inbox, LinkedIn and job-board searches, each with the account and query), write
   them to `## Awaiting approval`, and end the turn. Public web searches need no
   approval. Each agent still runs `policy.py check` before every one of these reads.
8. Read `candidate/browser.yaml`. If `engine: manual`, **start the run summary with
   this line**: "Manual mode: I'll prepare fill sheets, but I won't apply for you.
   To switch to automatic applying, say 'switch to automatic' (or run
   `python tools/browser_setup.py set playwright-profile`) and restart Claude Code."
   In manual mode, phase 4 writes fill sheets (`playbooks/browser.md`) instead of
   dispatching browser actions, phase 5 drafts messages for the candidate to send,
   and sweeps use public pages only.

## Gate rule (apply at every ⛔)
Every external action is checked with `python tools/policy.py check candidate --action <file>`
right before it happens (AGENTS.md, "The policy check at the action boundary").
`ASK` → treat it as a gate (below). `BLOCK` → don't do it; draft it for the candidate.
Look up the phase in `guardrails.yaml`:
- `mode: approve_every_action`, or `approvals.<phase>: true` → write the pending
  items into the state file under `## Awaiting approval`, present them clearly
  (numbered, with exactly what will happen), and **end the turn**. The candidate replies
  `approve 1,3` / `skip 2` / edits. When running under `/loop`, the next firing
  re-reads the state: if still unapproved, post a one-line reminder and end.
  Never approve on the candidate's behalf.
- `approvals.<phase>: false` → proceed and report afterwards.
- Unknown phase → ask.

## Phases

**1. Inbox first.** Dispatch `career-coach` in "inbox-only" mode (or read with the
connector). Anything time-critical (assessment, interview, recruiter reply,
rejection) is reported at the top of this run's summary and written to the
tracker. Assessments are the candidate's to do: hand over link and conditions only.
In `approve_every_action` mode, only after the candidate approved the reads listed
before phase 1. A receipt ("we received your application") is recorded as
`--receipt_date`, not as a reply.

**2. Sweep and score.** Dispatch `job-scout` with the targets and today's date. In
`approve_every_action` mode, pass it the approved list of logged-in searches; it
runs nothing else on a logged-in site.
Respect `limits.score_floor`. Output → `candidate/queue/YYYY-MM-DD-shortlist.md`.

**⛔ Gate `shortlist`.** Present the shortlist (score, company, title, location,
channel, gaps, one-line why) and the rejected count. Approved ids move on.

**3. Documents.** For each approved role (best score first, max
`limits.max_tailored_per_day`), dispatch `cv-tailor`. Roles can run in parallel:
this phase doesn't use the browser.

**⛔ Gate `documents`.** Show each CV/letter path, its title line and summary, the
verification result, and the **fit verdict** (`fit_report.py check`): the requirements
it marks unmet or unknown, and which lines are the agent's judgement. `DO NOT APPLY`
→ the role doesn't move on, whatever its score; tell the candidate why. `ASK` → the
candidate answers the unknown requirement (a new fact goes into `profile.yaml` in their
words, then `cv-tailor` checks again). Only a current `FITS` moves to Apply.
**Claims needing review** (whatever the guardrails say, also in autopilot: the CV
can't be built without them). For each claim `cv-tailor` returned as NEEDS REVIEW,
show the exact wording, the facts it cites and what they don't support, and ask the
candidate: is this exact sentence true? Yes → run, as its own command, the
`python tools/claims.py approve candidate <variant> --fingerprint <fp>` that
`claims.py check` printed (in Codex the candidate runs it in their own terminal),
then have `cv-tailor` build again. No → `cv-tailor` rewords or drops it. If the
candidate adds a new fact, record it in `profile.yaml` only as the candidate states it.

**4. Apply.** Dispatch `application-agent` **one role at a time** (one shared
browser; parallel application agents steal each other's tabs). Brief each with the
role, URL, channel, CV and letter paths, the fit report with its current `FITS`, the
run id (`run-YYYY-MM-DD`) and `dry-run` if set. Stop at `limits.max_applications_per_day`.

**⛔ Gate `submit`** (inside each application). This gate comes **before the first
field is typed or file uploaded**, because uploads and autosaved fields reach the
employer before Submit. The agent reads the form, prepares every answer and the
exact files, and returns "ready to fill and submit" with the action file. Present
the answers, the files and the apply URL. On approval, record it (`policy.py approve … --fingerprint <fp>`, its own command),
then continue that agent (SendMessage, if your Claude Code version has it) or dispatch
a fresh `application-agent` with the approved action file (it carries the
`reservation_token`, so the agent resumes its own reservation) and the instruction
"approved: fill, submit and verify". The agent re-checks the policy before each
upload and before Submit. A form that asks something new, or a changed file, makes
the check return `ASK` again: present the new payload. Anything it flags (CAPTCHA,
OTP, judgement question) goes to the candidate as-is.

**5. Outreach.** For priority roles (score ≥ 80) and any role with a findable
hiring manager, dispatch `outreach-agent` to find the named contact and draft the
message. **⛔ Gates `outreach_connect` / `outreach_message` / `email_send`.**

**6. Follow-ups.** Run `python tools/tracker.py due candidate`. Dispatch
`outreach-agent` to draft follow-ups that are due. **⛔ Gates `follow_up` and the
channel's own gate**: `email_send` for an email, `outreach_message` for a LinkedIn
message. Both must allow it; `policy.py check` evaluates both. Rows whose only
response was an automated receipt are still due; a real recruiter reply stops the sequence.

**7. Log and report.** Verify every new tracker row has evidence. Then write the
run summary to the state file and show it:
```
Run <date>: <n> roles screened, <n> shortlisted, <n> applied, <n> messages, <n> follow-ups.
Time-critical: <inbox items or "none">
Waiting for you: <approvals / CAPTCHAs / emails you send yourself>
Next: <what the next cycle will do, and when if looping>
```
Mark the run `finished`.

## Loop behaviour
Under `/loop` (fixed interval or self-paced):
- Each firing reads the state file and continues where the last one stopped.
- Nothing to do because approval is pending → one-line reminder, end.
- Self-paced `/loop /job-search`: schedule the next firing by what is pending.
  Approvals pending: check back in 30–60 min. Finished for the day: next working
  morning (respect the market's working week and `pauses`).
- Stop the loop when the candidate says stop, or onboarding is incomplete.

## Always
Non-negotiable rules from CLAUDE.md apply in every phase. After any agent
finishes, re-check the inbox before reporting if the run touched employers.
If something blocks you, report it plainly rather than forcing it.
