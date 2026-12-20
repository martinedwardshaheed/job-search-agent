# The Desk local shell · P1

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
