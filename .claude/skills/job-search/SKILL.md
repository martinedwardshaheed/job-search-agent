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
   pending gate and continue. `only <phase>` runs just that phase. `dry-run` runs
   everything but performs no external action (shows what would happen).
5. Check `pauses`: during a pause, run phases 1–3 only (no outbound actions) and say so.
6. Read `candidate/browser.yaml`. If `engine: manual`, **start the run summary with
   this line**: "Manual mode: I'll prepare fill sheets, but I won't apply for you.
   To switch to automatic applying, say 'switch to automatic' (or run
   `python tools/browser_setup.py set playwright-profile`) and restart Claude Code."
   In manual mode, phase 4 writes fill sheets (`playbooks/browser.md`) instead of
   dispatching browser actions, phase 5 drafts messages for the candidate to send,
   and sweeps use public pages only.

## Gate rule (apply at every ⛔)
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

**2. Sweep and score.** Dispatch `job-scout` with the targets and today's date.
Respect `limits.score_floor`. Output → `candidate/queue/YYYY-MM-DD-shortlist.md`.

**⛔ Gate `shortlist`.** Present the shortlist (score, company, title, location,
channel, gaps, one-line why) and the rejected count. Approved ids move on.

**3. Documents.** For each approved role (best score first, max
`limits.max_tailored_per_day`), dispatch `cv-tailor`. Roles can run in parallel:
this phase doesn't use the browser.

**⛔ Gate `documents`.** Show each CV/letter path, its title line and summary, and the
verification result.

**4. Apply.** Dispatch `application-agent` **one role at a time** (one shared
browser; parallel application agents steal each other's tabs). Brief each with the
role, URL, channel, CV and letter paths. Stop at `limits.max_applications_per_day`.

**⛔ Gate `submit`** (inside each application). When the agent returns "ready to
submit", present its answers and screenshot. On approval, continue that agent (SendMessage,
if your Claude Code version has it) to submit and verify. Otherwise, dispatch a fresh
`application-agent` with the approved answers, the same files and the
instruction "approved: submit and verify". Re-check that the form still holds
the approved answers before clicking submit. Anything it flags (CAPTCHA, OTP, judgement
question) goes to the candidate as-is.

**5. Outreach.** For priority roles (score ≥ 80) and any role with a findable
hiring manager, dispatch `outreach-agent` to find the named contact and draft the
message. **⛔ Gates `outreach_connect` / `outreach_message` / `email_send`.**

**6. Follow-ups.** Run `python tools/tracker.py due candidate`. Dispatch
`outreach-agent` to draft follow-ups that are due. **⛔ Gate `follow_up`.**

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
