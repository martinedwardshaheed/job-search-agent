# How the agents work together

## The picture

```
                         you (the candidate)
                                │  /onboard · /job-search · /today · approvals
                                ▼
┌──────────────────────── orchestrator (main Claude session) ─────────────────────────┐
│  reads guardrails.yaml before every external action · keeps candidate/state/run-*.md │
│                                                                                      │
│  1 inbox ──► 2 sweep & score ──⛔──► 3 documents ──⛔──► 4 apply ──⛔──► 5 outreach ──⛔──► 6 follow-ups ──⛔──► 7 log & report
│     │              │                     │                 │               │                  │                  │
│ career-coach   job-scout            cv-tailor       application-agent  outreach-agent   outreach-agent    pipeline data
│                    │                (parallel OK)    (ONE at a time:                                        (tracker.py)
│             market-researcher                         shared browser)
│             (new markets)                                                                                       │
└──────────────────────────────────────────────────────────────────────────────────────┘
⛔ = guardrail gate: stop and ask, or proceed and report, depending on guardrails.yaml
```

Side doors: `/prep` → `interview-coach` · `/weekly-review` → `pipeline-analyst` ·
`/new-market` → `market-researcher` · `/inbox` · `/follow-ups` · `/guardrails`.

## Why it is built this way

- **Specialists with narrow jobs.** The scout never applies; the application agent
  never chooses roles. Each agent's instructions carry only what its job needs.
- **Gates between phases, not inside agents.** The orchestrator decides whether to
  stop, from one file (`guardrails.yaml`), so changing the candidate's comfort level
  is a one-line edit, not a rewrite of eight agents.
- **State on disk.** Every run writes `candidate/state/run-YYYY-MM-DD.md`. An
  approval can arrive hours later, in a new session, or in the next `/loop`
  firing, and the run resumes where it stopped.
- **Any browser engine.** The browsing agents don't hard-code a browser. They read
  `candidate/browser.yaml` (Playwright separate profile, Playwright in your own
  Chrome/Edge, remote debugging, Claude in Chrome, or manual fill sheets) and use
  that engine's tools. See `playbooks/browser.md`.
- **Sequential browser work.** All agents share one browser. Parallel browser agents
  steal each other's tabs mid-form, and in the source campaign that came one
  mis-click away from the wrong CV going to the wrong employer. Documents are built
  in parallel; applications are submitted one at a time.
- **Inbox first.** Assessments and interview invites expire. Every cycle starts
  by reading mail.

## Loops: keeping the search moving

`/loop` re-runs a prompt in this session. The orchestrator is built for it: each
firing reads the state file and does the next useful thing.

| You want | Run | What happens |
|---|---|---|
| A self-paced day | `/loop /job-search` | The agent picks the next check-in. Pending approvals: 30–60 min. Day finished: next working morning. |
| A fixed rhythm | `/loop 3h /job-search` | A cycle every 3 hours; approvals pending → a one-line reminder. |
| Inbox watch only | `/loop 1h /inbox` | Reads mail hourly; time-critical items first. |
| Daily briefing | `/loop 24h /today` | The candidate's task list each day. |

- Loops last while the Claude Code session is open. For something that survives
  closing the terminal, use Claude Code's scheduled (cloud) routines (`/schedule`).
  They need the browser logins available where they run, so browser-based steps
  usually stay local.
- Stop a loop any time by saying "stop the loop".
- **Approvals never time out into a yes.** A loop only reminds; it never approves.

## Guardrail modes at a glance

| Mode | Research & drafting | Shortlist | Documents | Submit | Messages / email |
|---|---|---|---|---|---|
| `approve_every_action` | public pages free; inbox and logged-in searches ask | asks | asks | asks (also each upload / typed field) | asks |
| `approve_each_phase` (default) | free | asks | asks | asks | asks (connects free) |
| `autopilot` | free | free | free | free within limits | per `approvals` (recommend keeping messages on ask) |

Every external action goes through `python tools/policy.py check` immediately before
it happens: one check, for Claude Code and Codex, that reads the mode, every
applicable phase gate (a follow-up by email needs `follow_up` **and** `email_send`),
channels, pauses, dry-run, manual mode and `email.who_sends`. An approval is bound
to the exact payload, and a changed recipient, text, answer or file asks again.
Applications are reserved in the tracker before Submit, so an interrupted run can't
submit the same role twice.

In every mode the non-negotiable rules hold: no fabrication, no sitting
assessments, no CAPTCHA/OTP solving, no payments, stop on platform warnings.

## Extending

- **A new market:** `/new-market <id>`. It writes `markets/<id>.md` from the template.
- **A new agent:** add `.claude/agents/<name>.md` with a narrow job, and give it a
  phase in `/job-search` with a guardrail key. Add the key to
  `templates/guardrails.template.yaml` and to the table in `CLAUDE.md`.
- **A new rule learned the hard way:** generic → the right `playbooks/` file;
  candidate-specific → `candidate/lessons.md`.
