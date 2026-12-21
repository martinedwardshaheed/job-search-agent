# The Desk local shell · P1–P11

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

## P4 read-only Gmail

Optional. The Desk can read recent job mail through Google's Gmail MCP endpoint (`https://gmailmcp.googleapis.com/mcp/v1`) with `gmail.readonly` only. There is no send, draft, label, filter or trash capability anywhere in the Desk.

### Configure (developer)

Create a Google Cloud **desktop** OAuth client with the Gmail API and Gmail MCP service enabled, then start the shell with:

~~~powershell
$env:DESK_GOOGLE_CLIENT_ID = "<client id>"
$env:DESK_GOOGLE_CLIENT_SECRET = "<desktop client secret, if Google issued one>"
npm --prefix platform/desktop start
~~~

Without a client ID the card shows **Not configured** and the rest of the Desk works unchanged. No developer refresh token is embedded. `DESK_GOOGLE_ENDPOINTS` (loopback URLs only) and `DESK_TEST_MEMORY_VAULT` exist for tests. They are host startup options, never renderer, runtime or email input.

### Consent

**Connect Gmail** creates a one-use state value and a PKCE S256 challenge. It opens Google's authorization page in the default browser, and only that URL may be opened. An ephemeral listener on `127.0.0.1` accepts only `/oauth2callback` on its own Host header with the matching state. A wrong state is ignored, not consumed. The first match closes the listener, and the request expires after five minutes. Denied, expired, failed or partial consent (no `gmail.readonly`) stores nothing. A partial grant is revoked.

The refresh token is encrypted with Electron `safeStorage` (DPAPI on Windows) in `connections/local.gmail.vault`, bound to this workspace and provider. Linux's plaintext fallback is refused. The access token is held in memory only. Neither ever crosses IPC, logs or SQLite. Because the code exchange is plain RFC 7636/8252 over `fetch`, no Google library is added.

### Use

Each session runs `initialize` and lists the tools. Only the pinned read tools `search_threads` and `get_thread` are called. Their argument names are taken from the advertised input schemas. If they cannot be matched, the status is **Incompatible** and reading stops. Every other tool the server offers (send, reply, forward, drafts, labels, filters, spam, trash) is counted as disabled and never called. Requests carry the token only to the configured endpoint, and redirects are refused.

**Read recent job mail** searches the last 14 days, excluding promotions and social mail, keeps at most 20 threads and fetches each thread's latest message. `src/inbox.ts` triages it locally:

- **Category:** offer, assessment, interview, recruiter reply, rejection, receipt or other.
- **Deadline:** quoted in the message's own words, or "none stated".
- **Flags:** instructions aimed at an agent, payment or ID requests, requests to send documents, login links and verification codes.

Flagged mail is shown as *possible scam or manipulation: reported only*. The triage module has no way to act, so mail can never start an application, message, approval or browser action. Assessment links are labelled, never opened. Messages are held in memory for display and are not stored.

### Failure handling

- **Expired access token:** refreshed once, then the read is retried once.
- **Throttling (429):** at most two short back-offs.
- **Revoked grant (`invalid_grant`):** clears the vault and shows **Reconnect needed**. Only Gmail pauses.
- **Disconnect:** cancels in-flight calls and clears local credentials.
- **Disconnect and revoke access:** also revokes the grant with Google.
- **OS lock or closing the shell:** cancels consent and reads.
- **Restart:** a saved credential shows **Saved** until the next read checks it.

### P4 verification

`test/gmail.test.cjs` (connector, against `test/fake-google.cjs`) covers:

- PKCE, scope and state, the one-use listener and the vault
- local triage with injected instructions: only read tools are called
- denial, a forged callback with expiry, and partial consent
- refresh once, and bounded throttling
- a revoked grant, then reconnect
- disconnect during a read, revoke, and restart restore
- incompatible tool schemas and SSE responses
- loopback-only test configuration

`test/gmail-ui.test.cjs` drives the actual window through consent, read, the scam warning, the untouched practice, and revoke. The shell test checks that only the named Gmail actions cross IPC.

### Limits

No real Google account or OAuth client was used. The tests use a loopback fake whose tool names follow Google's published Gmail MCP toolset, but whose response shapes are assumed. Google does not publish per-tool parameters on those pages. The connector reads common shapes leniently, but a smoke test against an opted-in test mailbox remains to be done before pilot use. Reading mail is not yet gated by `policy.py` `inbox_read` in `approve_every_action` mode, because the Desk does not yet run against a candidate workspace. Gmail results are not yet fed into the tracker. Drafts, sending, Calendar and Drive remain out of scope.

## P5 product UI

The shell is now a screen map in the *Midnight & Honey* style. Midnight navigation sits beside the content at desktop widths; on phones it becomes wrapping tabs. Every number on screen is derived from host state. There are no fixture counts.

| Screen | Shows | Derived from |
|---|---|---|
| **Today** | Ordered queue: stated deadlines first, then the waiting decision, security check, recovery, stopped practice, connection problems and flagged mail. "Nothing needs you right now" when empty. | `today.ts` over the practice snapshot, practice history, Gmail and AI connections |
| **Decisions** | The open decision with a link to review it, plus the history of approved, skipped and refused steps. A settled entry has no Approve button. | practice snapshot and stored practice events |
| **Live desk** | The practice: the decision pane is wider during review, the browser pane during filling. Controls are sticky, so **Take control** stays reachable. | practice controller |
| **Jobs** | Practice runs, newest first. Each expands to its receipt (reference, outcome, evidence, time) and timeline. A summary counts runs submitted with a receipt, not submitted and with an unknown outcome. Replies are not counted. | `practice.list` in the local store (no workspace paths) |
| **Inbox** | P4 read-only Gmail. | Gmail connector |
| **Connections** | Codex and Claude Code connections, plus Gmail status. | runtime worker |
| **Activity** | The P1 demo run and its event journal, labelled as a demo. | P1 journal |

A practice submission with an unknown outcome is shown on Today, in a banner on every other screen, in Jobs and in the live desk. The only action offered is **Check the portal record**. **Start practice** stays disabled until that is settled.

**Accessibility:**

- A skip link leads to the content.
- Navigation uses `aria-current`, and counts are spoken as text ("1 waiting").
- Focus moves to the new screen's heading on navigation. Each screen has one visible `h2` under one `h1`.
- Statuses carry text labels as well as colour.
- Palette pairs are checked at WCAG AA (4.5:1) by test.
- Screens are held as `#today` style hashes. IPC accepts the index page only with such a lowercase screen hash.

### P5 verification

- `test/screens.test.cjs`:
  - Today's queue order, counts and de-duplication
  - an empty state with nothing invented
  - decision history
  - palette contrast
- `test/layout-ui.test.cjs`:
  - the skip link
  - keyboard Tab and Enter to every screen, with focus landing on its heading
  - no sideways scrolling, one heading, named controls and visible navigation at 1440 px and 390 px
  - two panes at desktop width, one at phone width
- `test/recovery-ui.test.cjs`: a real practice workspace left *submitting*, with the employer-side log showing the submission. After restart the Desk shows the unknown outcome everywhere, refuses a new start and never contacts the portal again. **Check the portal record** then produces exactly one tracker row, no attempt left and a receipt in Jobs.
- The practice and Gmail UI tests now go through the screens. They check the counts in Today and Decisions, the receipt in Jobs, the decision history without Approve buttons, and that Today puts the stated deadline first with the scam warning.

### P5 limits

These screens are not built, because the Desk does not yet run against a candidate workspace:

- **Setup, Profile and Rules:** audited facts, guardrail editing, and invalidating pending work after a permission change.
- **Documents:** file versions and editing.
- **Preparation and People:** outreach.
- **Analytics** beyond the Jobs summary.

Mobile access to real sessions remains deferred, as the plan says. The 390 px check covers the layout only.

## P6 pilot hardening

See the [pilot guide](../../docs/desk/PILOT.md) for install, data locations, rollback, support instructions, known limits and the sign-off checklist.

- **Store health at every start** (`journal.py` `store.*`, run by `Host` before anything else):
  - **Damaged file:** quarantined as `desk.sqlite3.damaged-*`, then the newest intact backup is restored. Without one, the Desk starts empty.
  - **Data from a newer build:** left untouched. Every non-store operation returns `STORE_NEWER_VERSION` until the person restores a backup. Restore sets the current file aside as `desk.sqlite3.replaced-*`.
  - **Older data:** copied to a *pre-update* backup before migration.
  - **Daily copy:** taken when the newest is more than 20 hours old.
  - **Rotation:** daily 7, manual 7, pre-update 3. Interrupted `.tmp` backups are removed.
  - Backup names are the only file names that cross IPC. `desk:storeAction` accepts `backup`, or `restore` with a name matching the backup pattern.
- **Vault cleanup:** leftover `.tmp` vault files are removed at start. A credential this computer cannot decrypt is deleted on first read. A locked or absent OS store leaves it for later.
- **UI:** a notice on every screen for restored, damaged or newer records. **Activity → Data and backups** lists backups and offers **Back up now**. With newer records it offers a two-step **Restore…**, and all screens remount on the restored records.
- **Fix:** `journal.connect` now closes its handle before refusing a newer schema. Windows kept the file locked otherwise.

### P6 verification

- `tests/test_desk_journal.py`:
  - a fresh install with one daily backup
  - a damaged file restored from the newest *usable* backup, or started fresh
  - a pre-update copy before migration
  - newer data byte-for-byte untouched until restore, with traversal names refused
  - rotation and `.tmp` cleanup
- `test/pilot-ui.test.cjs`, in the real shell:
  - a fresh install with no warnings
  - an offline restart with zero network calls and no second daily backup
  - manual backup
  - a damaged store restored, with the notice and the kept file
  - rollback: newer records unchanged, writes refused, the pre-update backup restored, the newer file kept intact
  - vault cleanup

### P6 limits

No signed or packaged build, and no auto-update: these need a certificate and a distribution decision. Pilot sign-off is the developer's, using the checklist in the pilot guide. Real submissions stay disabled.

## P7 read-only Calendar (Later · Calendar)

Optional, and off without `DESK_GOOGLE_CLIENT_ID`. It has its own consent, separate from Gmail, for exactly one scope: `calendar.events.readonly`. It also has its own vault file, `connections/local.calendar.vault`, so revoking Calendar never touches Gmail.

- **Shared consent module:** `src/google.ts` `GoogleAccount` has the same rules as P4: PKCE S256, a one-use expiring state, a one-callback `127.0.0.1` listener, a partial grant revoked and stored nothing, the refresh token in the OS vault and the access token in memory. `googleFetch` refreshes once on 401, backs off at most twice on 429 and refuses redirects. The P4 Gmail connector is unchanged; consolidating it onto `GoogleAccount` is a later cleanup.
- **The only call:** `GET calendars/primary/events` for the next 14 days (`singleEvents`, `orderBy=startTime`, at most 100). It uses a `fields` mask that never requests descriptions or attendees.
- **Local triage** (`classifyEvent`): only interviews, assessments and recruiter calls are kept, matched by title. Cancelled and other events are only counted. Meeting links are reduced to "online".
- **Today** lists job events in the next 7 days right after stated deadlines. A dead grant shows *Calendar: reconnect needed*.
- **No write path:** no create, update, respond or delete exists. IPC accepts only `connect`, `cancel`, `read`, `disconnect` and `revoke`.
- **Test endpoints:** `DESK_GOOGLE_ENDPOINTS` may add `calendar` (and later `drive`) loopback URLs. Any service a test leaves out points at a closed loopback port, never at Google.

**Verification:**

- `test/calendar.test.cjs`:
  - the scope on the consent URL
  - job-only triage with no description, guest or link leaking
  - the request parameters
  - deny, partial grant and expiry
  - refresh once, revoked grant and reconnect, revoke
  - bounded throttling
  - Today ordering, loopback-only overrides
- `test/calendar-ui.test.cjs`: separate Gmail and Calendar consents (one scope each), events on Inbox and Today with private ones hidden, and revoking Calendar leaves Gmail connected. All calls are GET.

**Limits:**

- Tested against the loopback fake only; a real-calendar smoke test is still needed.
- Primary calendar only.
- Matching is by title words (English).
- Event times are shown as Google returns them, converted to local time.
- No reminders or notifications.

## P8 Drive copies of backups (Later · Drive)

Optional, and off without `DESK_GOOGLE_CLIENT_ID`. It has its own consent for exactly one scope, `drive.file`: Google lets The Desk see and change only files it created, never the person's other Drive files. It has its own vault file, `connections/local.drive.vault`.

**What it does** (every action is a button the person presses; nothing runs in the background):

- **Copy to Drive:** uploads one local backup (`desk-…sqlite3`, at most 50 MB, SQLite header checked) into a "The Desk backups" folder the app creates and tags with `appProperties`. Drive's returned MD5 must match the bytes sent, or the copy counts as missing (`DRIVE_UPLOAD_UNVERIFIED`).
- **List Drive copies:** only tagged files whose names match the backup pattern are offered.
- **Download to this computer:** only a copy from the last listing. The bytes must match Drive's MD5. The store (`store.import`) then keeps the file only if SQLite's integrity check passes and the format matches the name. Otherwise the file is removed (`BACKUP_UNUSABLE`). An existing local backup is never overwritten.
- **Restore on a new computer:** restore is now also allowed when the local records have **no runs at all** (`store.empty`), because then nothing can be lost. Records with runs still restore only in the P6 "newer format" case. The replaced file is always kept beside it.

**No delete, update, share or trash path exists.** IPC `desk:driveAction` accepts `upload` only with a backup name and `download` only with a Drive id.

**Verification:**

- `test/drive.test.cjs` and `tests/test_desk_journal.py::test_empty_flag_and_import_of_a_downloaded_backup`:
  - the scope; folder reuse; the decoy file ignored
  - path-traversal names refused
  - checksum mismatches on upload and download
  - a corrupt or mislabelled download removed
  - deny and partial grant
- `test/drive-ui.test.cjs`: computer A copies a backup with a closed practice run to Drive. Computer B (empty) downloads and restores it, sees the run on Jobs, and then can no longer restore over it.

**Limits:**

- Tested against the loopback fake only; a real-Drive smoke test is still needed.
- **Backups are not encrypted by The Desk before upload.** They are protected only by the person's Google account. The PR states this for review.
- Copies are never pruned in Drive; the person manages them there.
- Multipart upload only, which is why the 50 MB cap exists; there is no resumable upload.
- The vault (Gmail, Calendar and Drive credentials) is not backed up. On a new computer the person connects again.

## P9 approved Gmail drafts (Later · outbound mail)

Optional, and off without `DESK_GOOGLE_CLIENT_ID`. **The Desk never sends mail.** It puts one message the person approved into their Gmail drafts, and the person reads, edits and sends it from Gmail.

**Scope:** `gmail.compose`, the narrowest Google scope that can create a draft. **It also permits sending at Google's side.** The Desk's limit comes from its code: it has no send, `messages`, draft-update or draft-delete call, and the URLs are fixed in `src/drafts.ts`. The consent screen will say the app can send mail on the person's behalf; the card says so too. The grant has its own consent and vault file, separate from the read-only Gmail grant (P4).

**Flow:**

1. **Write.** The person types To (1 to 10 distinct addresses), Subject and Message on the **Inbox** screen.
2. **Review the exact message.** This is local only. The Desk builds the exact MIME bytes (UTF-8, base64 body, RFC 2047 subject) and shows every recipient, the subject, the full text and the SHA-256 fingerprint. A line break in an address or subject is refused, never stripped, so header injection (for example a `Bcc:`) is impossible. Today shows *A Gmail draft is waiting for your approval*.
3. **Approve and create Gmail draft.** This needs the full 64-hex fingerprint, within 10 minutes, and once only: one approval creates one draft and is never retried. Any change to the text means a new review. Gmail receives exactly the approved bytes (`users.drafts.create`).
4. **Verify.** The Desk reads the draft back (`users.drafts.get`, metadata) and checks the recipients and subject against Gmail's record. A mismatch shows `DRAFTS_UNVERIFIED`: check it in Gmail before sending.
5. **Activity.** The journal's new `draft_log` holds only the time, a 12-character fingerprint prefix, a recipient count and the outcome. It never holds addresses, subjects or text. The table is additive, so older builds ignore it and the format stays 3.

**Verification:**

- `test/drafts.test.cjs`:
  - review contacts nothing
  - a partial, wrong, changed, expired or reused fingerprint is refused
  - Gmail stores exactly the approved bytes (SHA-256 equal)
  - only drafts.create and drafts.get are ever called
  - an unverified copy is reported
  - header injection and malformed input are refused
  - the MIME is deterministic
- `test/drafts-ui.test.cjs`: the full flow in the window, including the Today item, the verified draft, a log without addresses, and no message text in the journal file.
- `shell.test.cjs`: `send` and a short fingerprint are rejected at IPC.

**Limits:**

- Tested against the loopback fake only; a real-Gmail smoke test is still needed.
- Plain text only: no attachments, no HTML, no CC or BCC, and no reply threading (`threadId`, `In-Reply-To`).
- The Desk does not write the message. No AI drafting is wired in; the person writes or pastes it.
- The candidate's guardrails (`email_send`, `follow_up`) are not consulted. Creating a draft is not sending, and sending stays with the person in Gmail.

## P10 phone view (Later · mobile pairing)

Optional and **off by default**. When the person turns it on (**Connections → Phone view**), their own phone on the same Wi-Fi can open a **read-only** status page: Today's list, by kind and title.

- **The phone can do nothing:** no approval, start, stop, send or connect. Approvals stay on the computer.
- **Nothing private reaches the phone:** no provider credentials, no item details, no message text.
- **While the Desk is locked**, the page shows only "The Desk is locked".

**Transport:**

- HTTPS (TLS 1.2 or later) on one **private** IPv4 address of this computer (10/8, 172.16/12 or 192.168/16) and a random port. It is never bound to a public address.
- The certificate is self-signed (ECDSA P-256, `src/x509.ts`), with the address as its IP SAN. It is kept with the devices in the OS vault (`connections/local.phone.vault`).
- The phone's browser will warn that the certificate is not trusted. The Desk shows the certificate's **SHA-256 fingerprint**, and the person continues only if the phone shows the same.
- The server answers only its own `Host` (anything else gets 421, which blocks DNS rebinding). Responses carry `Content-Security-Policy: default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'`, `no-store` and `nosniff`. The page has no scripts.

**Pairing and sessions:**

- **Pair a phone** shows a 10-character one-time code (an alphabet of 31 characters, about 49 bits). It is valid for 5 minutes and for 5 tries in total, after which it is burned. It works only once.
- Pairing is a same-origin form POST (`Origin` is checked).
- The phone receives a random 256-bit token in an `HttpOnly; Secure; SameSite=Strict` cookie. The Desk stores only its SHA-256.
- At most 5 devices. Each expires after 30 days, can be **removed** in the Desk, and can unpair itself from the page.
- **Forget all phones** deletes the devices and the certificate; the next start makes a new certificate.
- Restarting the app keeps both. Quitting stops the server.

**Verification:**

- `test/phone.test.cjs`, with a real TLS client pinned to the certificate:
  - the fingerprint shown matches; unpinned clients and plain HTTP fail
  - wrong `Host`; missing or foreign `Origin`
  - a one-use code; five wrong tries burn it; expiry
  - the cookie flags; the token is never stored
  - titles are escaped; the locked page; no action endpoints
  - the 5-device cap, revocation, self-unpair, restart, 30-day expiry, an oversized body, reset
- `test/phone-ui.test.cjs`: the whole flow from the window. The test "phone" compares the peer certificate with the fingerprint the Desk displays, pairs with the displayed code, reads Today, sees "locked" during a screen lock, and loses access when removed or when the view is turned off.

**Limits:**

- Tested on loopback only (`DESK_PHONE_BIND=127.0.0.1`), not with a real phone on Wi-Fi.
- Windows asks for firewall permission the first time.
- Trust depends on the person comparing the fingerprint. A person who clicks through without comparing is exposed to an active attacker on the same network during pairing.
- No QR code; the address and code are typed.
- The phone page refreshes every 30 seconds; there is no push.
- Single-user; a guest network that isolates clients blocks it.

## P11 API billing (Later · API billing)

Optional and **off by default**. The Desk's runtimes stay on the person's subscriptions (P2), which still refuse to start when paid credentials are present in the environment. P11 adds a separate, opt-in **Anthropic API key** on the **Connections** screen.

**Key:**

- Typed once into a password field and stored in the OS vault (`connections/local.anthropic-api.vault`). It is never returned to the window (only `…` and the last 4 characters), never written to the journal, and never put in the environment.
- Calls use the official SDK (`@anthropic-ai/sdk` 1.23.0, pinned) with an **explicit** key and base URL, so `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` and saved `ant` profiles cannot replace or redirect them.
- `maxRetries: 0`: one press is at most one request.

**Free check:** *Check key* lists models (`GET /v1/models`), which uses no tokens.

**The only paid call:** *Run paid diagnostic…* then *Yes, make one paid call*. This is one Messages request: the prompt "Reply exactly THE_DESK_OK.", `max_tokens` 1024 and effort `low`, to a model chosen from the price table.

**Cap:**

- It is refused before any network call unless a monthly cap is set (USD, 0 to 1,000).
- Before each call, the estimated spend this month plus the call's worst case (200 input and 1,024 output tokens, at US-inference prices) must fit under the cap.
- A month with any unpriced entry blocks further paid calls.

**Metering:**

- Every paid response's `usage` is recorded in the journal's new additive `api_usage` table: model, input, 5-minute and 1-hour cache writes, cache reads, output, outcome and price-table date. A refusal is metered too.
- **The USD estimate** comes from `src/prices.ts`. It is priced by the model that answered (`response.model`) and multiplied by 1.1 when `usage.inference_geo` is `us`. Claude Haiku 5.5 uses its higher prices once the whole prompt, cache included, is over 100,000 tokens.

**Prices:**

- Copied by hand on **2026-12-21** from the official pricing page (`https://platform.claude.com/docs/en/about-claude/pricing`, "Model pricing"), for Claude Opus 5.5, Sonnet 5.5, Haiku 5.5 and Fable 5.2.
- They are never fetched at run time and never guessed. A model that is not in the table has no estimate and cannot be called.
- The window shows the source and the date, and says that **the Anthropic bill is authoritative**.

**Verification:**

- `test/billing.test.cjs` (against `test/fake-anthropic.cjs`):
  - key format; the key never returned; check is free
  - no call without a cap, for an unpriced model or over the cap
  - one request with the exact parameters; usage metered and priced
  - 401, 403, 400 and 429 coded and **not retried**
  - a refusal metered at US prices
  - environment credentials and base URL ignored
  - price-table values and the pricing rules
- `test/billing-ui.test.cjs`: the whole flow in the window. The key is absent from window state and the journal file, there is no paid call before confirmation, and the metered row shows $0.000320.
- `shell.test.cjs`: IPC argument rules.
- pytest: `api_usage` validation and the month total.

**Limits:**

- Not run against the real API: no paid call was made in development or CI. A single real diagnostic (a few hundredths of a cent) is the person's call.
- Only the diagnostic uses the key. No Desk workflow runs on the API yet.
- Anthropic only; OpenAI API billing is out of scope.
- The price table is manual and dated, and must be updated by hand when prices change.
- The estimate ignores Batch, fast mode, server tools and negotiated discounts, none of which the diagnostic uses.
- Months are UTC calendar months.
- The key format check (`sk-ant-…`) is a typing aid, not validation; *Check key* is the real test.
