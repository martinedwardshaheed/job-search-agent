# The Desk local shell · P1–P3

P1 implements a local Electron shell with a fake runtime and a durable SQLite event journal. Start, advance, pause, resume and cancel a practice run. Reload history replays journal events. There are no provider calls, connector operations or external application writes in this phase.

## Run from the repository

Requires Node 22+, Python 3.10+ on PATH and a desktop session.

~~~powershell
npm ci --prefix platform/desktop --ignore-scripts
node platform/desktop/node_modules/electron/install.js
npm --prefix platform/desktop run typecheck
npm --prefix platform/desktop start
~~~

SQLite data is saved under the operating system's Electron userData directory as desk.sqlite3. DESK_DATA_DIR selects a separate application data directory for testing. DESK_PYTHON selects the installed Python interpreter. These are host startup options, never renderer-controlled paths. This is a development shell, with the Python worker loaded from the repository. A bundled installer and Python distribution are later release work.

## Implementation split

Dev Claude authored the Electron main process, preload, React interface, styling and build configuration. Sol implemented the shared types, host service, journal, acceptance tests and CI, and integrated the dependency lockfile. Claude ran under the official native client using the existing subscription, with file-edit tools restricted to the assigned shell files.

## Journal behavior

The fake run moves through search, shortlist, documents, review, submitting and receipt. Each accepted command commits the state, event and deduplication outcome in one SQLite transaction. Host-generated request IDs, revision validation and a single active run prevent repeated transitions. A replay cursor returns only events after the last observed sequence.

On startup, an unfinished running run is paused and receives a recovery event. A run interrupted during submitting enters reconciliation and cannot resume. In P1 the user can cancel that simulated run. No external action is replayed. OS locking pauses the run, and unlocking does not resume it.

The journal stores only generated identifiers, simulated phases, status and timestamps. It never copies candidate files, CV text or credentials. Candidate files and the existing policy, tracker and approval ledger remain authoritative for later integrations. P1 uses one local demo workspace per installation.

The renderer exposes only named snapshot, command and replay calls. Electron validates the window, main frame and exact local document URL. The renderer runs sandboxed with Node integration disabled, context isolation enabled and bundled assets protected by CSP. Navigation, popups, webviews and permissions are denied. A single-instance lock prevents competing desktop hosts.

## Verification

~~~powershell
python -m pytest -q
npm ci --prefix platform/p0 --ignore-scripts
npm --prefix platform/p0 test
npm --prefix platform/desktop run typecheck
npm --prefix platform/desktop test
~~~

The Electron test requires the P0 Playwright dependency and Electron's installed binary. Linux CI runs under Xvfb. Python acceptance tests cover replay, duplicate request IDs, stale revisions, transaction rollback, backup restoration and recovery at every unfinished phase. Electron acceptance tests exercise the actual shell, journal persistence, control buttons, renderer isolation and restart recovery.

Provider adapters, live browser controls, candidate approvals and the full candidate workflow will be connected in later phases. P0 fixtures remain available independently.

## P2 native runtime connections

Sol implemented the native adapters, persistent token ledger, cancellation and migration. Dev Claude implemented the connection cards, usage display and named IPC integration.

The shell can inspect an existing official Codex or Claude Code sign-in, run a small fixed subscription diagnostic, refresh reported limits and disconnect locally. It does not log the user out of a shared native client. Native sign-in itself is performed in the installed client. Authentication files and account identities never cross IPC.

Check connection performs no model turn. Run subscription check consumes allowance and exposes no user-supplied prompt or command. It is a diagnostic capability, separate from the fake workflow. Real candidate orchestration and browser actions remain P3 work. There is no API billing fallback or provider switching.

Codex reports its actual quota windows when available. Claude quota is displayed as unknown. Tokens are measured per canonical completed diagnostic, with duplicate request IDs counted once. Total input includes cache reads and writes. Cached input is not added to the total again. The ledger persists across restart and disconnect. Connection state is detached on startup and must be refreshed. Dollar costs are not shown for subscriptions.

Only one runtime operation can be active. Locking the OS or closing the shell cancels its process tree. A timeout or failed request never retries automatically. Explicit paid-provider environment credentials are rejected by the subscription adapters. Managed policies can still prevent native operation.

Validated locally with Codex 0.178.0-alpha.5 using ChatGPT Plus and Claude Code 2.1.353 using Claude Pro. Both completed fixed diagnostic tasks and returned measured usage. Codex quota access was available. No real applications or messages were sent.

The diagnostic uses a disposable working directory and denies permission requests. Claude has no tools and no configured MCP servers. Codex uses read-only sandboxing with no intended tool operations. This diagnostic does not establish general Codex tool isolation for arbitrary prompts. P3 must prove that boundary before candidate tasks are exposed.

Fresh sign-in orchestration, provider account changes, provider-native session resume and arbitrary task execution are outside this connection diagnostic. They must be tested before those controls are enabled. Current disconnect retains usage and does not revoke the native client's shared account.

## P3 practice application

Dev Claude completed the practice controller, human approval path, policy and tracker bridge, recovery and the end-to-end tests, building on Sol's contracts and the review panel from the P3 scaffold.

**Practice application** rehearses one complete supervised application on this computer with fictional data. Start practice creates a disposable workspace under the Desk data folder (`practice/desk-practice-XXXXXX`), copies `examples/sample-candidate`, builds the real tailored CV as a PDF, saves the sample posting and runs the fit check (it must say FITS). It then launches its own mock ATS on a free loopback port and a headless Chromium. The renderer sees screenshots only.

### Who can do what

| Actor | Can | Cannot |
|---|---|---|
| Person, in the Desk window | Approve or skip the request shown (current revision and full 64-hex fingerprint), take control, complete the portal's human check, hand back, close, settle an unknown submit | Type a selector, URL, script or file path; reach the browser or ledger any other way |
| Practice agent (scripted, inside the host) | Propose the next step, write allowlisted fields, upload the cleared CV, click Next, Review, Submit application | Approve anything, complete the human check, act while the person has control |
| Runtime adapters (Codex, Claude Code) | Nothing here | Reach the practice controller, its browser or its approval path |

Only `PracticeController` (`src/practice.ts`) holds Playwright. Chromium is launched over Playwright's private pipe, so no debugging port exists, and requests outside the portal origin are aborted. Every input passes through one `InputGate` (`src/gate.ts`), with the semantics of P0's tested gate. Taking control invalidates queued agent input at once, waits for the input that is running, then acknowledges the person's control.

### Consent and policy

The review card shows the exact policy payload: kind, target, answers, the CV path with the SHA-256 of its bytes, and the application block, with the full fingerprint. IPC accepts only named commands, a revision count and, for approve only, a 64-hex fingerprint. An approval must match the current session, revision and pending fingerprint, and the agent must own control. Two simultaneous clicks run once; the other gets `PRACTICE_BUSY`.

The host then records the approval with `platform/persistence/practice_worker.py`. That bridge works only on workspaces it set up, and records a ledger entry (`approved_via: desk_practice`) only with the per-session secret generated by the host. `setup` stores just the secret's SHA-256, so neither a runtime nor another local caller that has only the files can record consent. Its fixture checks (marker file and folder name) are restrictions, not evidence of consent. **Real candidates are unchanged:** `tools/policy.py` is not modified, and candidate approvals stay on its terminal fallback. The bridge never removes Codex environment markers and never runs `policy.py approve`.

Every write is checked with `policy.decide` immediately before it runs, and each approval is consumed by that check, so it is single use. BLOCK stops regardless of the Desk approval. That covers a halt, a pause, manual mode and a fit clearance that is no longer current (for example a changed CV). Changed answers, attachment bytes, account, target or day need a fresh decision. Taking control withdraws every unused approval of the session, and each new proposal has a new action ID, so hand-back always asks afresh. A used approval is never revived. The guardrail mode is a host startup option (`DESK_PRACTICE_MODE`: `approve_each_phase` by default, `approve_every_action` or `autopilot`), never a renderer input.

### Final submit

1. `tracker.py reserve` claims the requisition.
2. The review page is reloaded. Its six answers and CV name must equal the approved payload, and the bytes uploaded must have the approved digest.
3. The policy check runs again and consumes the approval.
4. `tracker.py submitting` marks the attempt.
5. Submit application is clicked once.
6. The confirmation page reference and the portal's own log (exactly one submission) are required before `tracker.py add` records one row with the receipt.

A mismatch releases the reservation without clicking. A failure or timeout after the click enters reconciliation and is never retried. **Check the portal record** settles the attempt from the portal log, after stopping the browser and portal. It records one row or releases it as verified not submitted.

The mock ATS has optional practice flags: `--port 0 --announce`, `--watch-stdin` and `--checkpoint`. The checkpoint is a simulated "I am a person" step that stands in for a CAPTCHA or one-time code, and only the person can complete it. Without the flags the site behaves exactly as before, so P0 and the Python suites are unchanged.

### Records, recovery and cleanup

SQLite (schema 3) keeps `practice_runs`, `practice_events` and `practice_receipts`, separate from P1's fake demo run. Events hold codes, step names, short fingerprints and the receipt reference only. They never hold answers, CV text, tokens or secrets. Workspace files (ledger, tracker, attempts) stay authoritative.

Closing the practice, closing the shell, locking the OS or a failed start stops the browser and the portal process. The portal also exits when its stdin closes. A disposable workspace is deleted only after its path and contents are verified. A run that reached `submitting` keeps its workspace and attempt. After a restart it shows **Reconciliation needed**, and Start is refused until it is settled, so no fresh attempt is made at an unresolved role. Unfinished, unsubmitted runs are cleaned up at the next start.

### P3 verification

~~~powershell
python -m pip install -r tools/requirements.txt
npm --prefix platform/desktop run typecheck
npm --prefix platform/desktop test
python -m pytest -q tests/test_desk_practice.py tests/test_desk_journal.py
~~~

`test/practice-ui.test.cjs` drives the actual Desk window through the whole mock application. The first upload fails and its error is shown. The CV is approved and uploaded twice. Every answer is reviewed. A take/hand-back withdraws a pending request and produces a new fingerprint. The person completes the human check. The final approval is recorded after the hand-back. The portal records exactly one submission, and `MOCK-0001` appears once in the tracker. Closing the shell mid-practice leaves no workspace behind.

`test/practice.test.cjs` covers the controller with the real bridge, portal and browser:

- gate ordering, and pause while writes are queued
- wrong, replayed and cross-session fingerprints, stale revisions and simultaneous clicks
- changed CV bytes and policy BLOCK, with nothing reaching the portal
- a changed page after the final approval (`FINAL_MISMATCH`, reservation released, no click)
- an unconfirmed submit that survives restart and is reconciled to exactly one row
- `approve_every_action`, and autopilot with no ledger entries

`tests/test_desk_practice.py` covers the bridge in all three modes, its session checks, revocation and tracker reconciliation.

### Limits

The practice agent is a scripted controller inside the host. Codex and Claude Code are **not** connected to the practice, and this phase proves nothing about isolating an arbitrary native runtime. Until that boundary is demonstrated, real submissions stay human-operated and candidate ledger approvals stay on the existing terminal fallback. The practice browser is headless. The person sees screenshots and acts through named commands only. The Playwright dependency is loaded from `platform/p0` in this development shell.
