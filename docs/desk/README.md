# The Desk · developer implementation plan

**Decision record · 20 December 2026** · Windows first · one candidate per installation · subscription first · Codex and Claude Code behind equal adapter contracts ([two runtimes, one Desk](#two-runtimes-one-desk))

Start by opening [Midnight & Honey](index.html) locally in a browser. Use **Tour → Choose provider & connections**, then onboarding. Choose a shortlist, review files, edit an answer, watch the form, complete the simulated handoff and inspect the receipt. Try a limit during filling, disconnect Gmail and exercise all five recovery cases. Stage shortcuts and refresh reset demo data. [API planner](api-planner.html) is a separate optional cost exercise. Download both files together if using GitHub.

These are standalone fictional UX fixtures. There is no account sign-in, networked agent, quota enforcement or durable data in them. Do not turn the inline scripts into production handlers. Keep the midnight navigation, honey decision button, teal activity, coral handoff, typography hierarchy and responsive layout. Treat the requirements below as authoritative where the mock simplifies behavior.

## Two runtimes, one Desk

*Revision adopted 20 December 2026. It changes how the runtime and approvals work and leaves the rest of this plan as it was. The one-card approval in step 3 below stays a proposal until its service is built and tested.*

The Desk runs the same repository workflow on **Codex** or **Claude Code**, chosen by the candidate at setup. Both target the candidate's own subscription through the official client. P0 evidence must identify the tested client, account type and supported behaviors before enabling either adapter. The renderer, host, broker, policy, tracker, live browser and approval card are the same for both; only the runtime adapter differs.

| Concern | Codex | Claude Code |
|---|---|---|
| Official client | `codex app-server` over local stdio | `claude` CLI run headless with `--input-format stream-json --output-format stream-json` |
| Sign-in | ChatGPT sign-in through `account/login/start`, as in [Codex](#codex) | Native sign-in done by the candidate in the official client. Desk only reads status and never touches credentials |
| Repository rules | `AGENTS.md`, `.codex/`, `.agents/skills/` | `CLAUDE.md`, `.claude/` (kept in step by [sync_codex](../../tools/sync_codex.py)) |
| Tool permission requests | App Server approval requests, answered by the broker | `can_use_tool` control requests over stream-json, using `--permission-prompts host` with `--permission-prompt-tool stdio` (validated on 2.1.353), answered by the broker |
| Usage limits | `account/rateLimits/*` | From error and result messages. Show unknown when absent |
| Pause and resume | Interrupt the turn, resume the thread ID | Interrupt the process, resume with the session ID |

### One approval card for both runtimes

Today `policy.py approve` behaves differently per runtime: Codex always refuses it, and Claude Code relies on the tool's permission prompt. The Desk replaces both with one human-only path, so the candidate sees the same card and presses once.

1. The runtime prepares the action file, runs `policy.py check`, gets ASK and stops, exactly as today.
2. The broker reads the action file and runs `policy.py show` itself to get the payload and fingerprint. The card shows that payload and its short code.
3. **Proposed production path, not implemented by P0.** The candidate presses **Approve** on the trusted human channel. The host checks that the card's workspace, authenticated human session, action revision and full fingerprint are still current, then the **host** (never the runtime) runs `policy.py approve --fingerprint` as its own subprocess, through a separately reviewed human-only service. Removing runtime environment markers is not authorization. Keep the existing terminal and native permission fallbacks until that service is implemented and its isolation is proved. Only an authenticated human event bound to the exact current action can supply consent. A model tool call cannot supply it.
4. The proposed policy extension records `approved_via: desk` and the Desk session ID in the ledger entry. This is a small change to [policy](../../tools/policy.py) with its own tests, and its docstring names the Desk path as an approved human path, so it is never read as a way around the Codex refusal.
5. The runtime runs `policy.py check` again, gets ALLOW, and continues. The final action still uses `check --consume`.
6. Required acceptance criteria for that future service include rejected agent capabilities, duplicate clicks, expired sessions, forged provenance, changed attachment bytes, cross-workspace requests and stale decisions. A ledger label or session ID alone proves no human consent. No endpoint in P0 records candidate approval. The runtime must never reach step 3. `policy.py approve` stays off every allow list and rule file, the broker refuses any runtime request to run it, and no tool exposed to the model records approvals.

**P3 status (practice only).** The Desk now implements this human path for its own fictional practice workspace, without changing `policy.py`. The host records the approval with a per-session secret. It is tested against duplicate clicks, stale, replayed and cross-session decisions, changed attachment bytes, policy BLOCK and control handoff. See [the desktop README](../../platform/desktop/README.md#p3-practice-application). Runtimes are not connected to it, and real candidates keep the fallbacks below.

If the fingerprint changed after the card was shown, the press records nothing and a fresh card appears. Until the human approval service meets step 6's criteria, keep the current fallbacks: Codex shows "Waiting for terminal confirmation", and Claude Code shows its own approve permission prompt on the card.

### Claude Code terms check

Claude Code runs only as the candidate's own installed and signed-in official client. Never offer a Desk-owned Claude.ai sign-in, never read its credentials, and never send subscription requests through the Agent SDK, which needs Anthropic's approval for that. In P0, confirm that Claude Code's [commercial and usage conditions](https://code.claude.com/docs/en/legal-and-compliance) allow a desktop app to drive the candidate's signed-in client. If they don't, Claude users choose either their own Anthropic API key (opt-in, stored in the OS vault, with a spend limit set in the Console) or a separate native manual session.

### Championship demo slice

Build the smallest slice that shows the whole loop on the practice site, before the rest of the plan:

- P0 on both runtimes, plus the shared browser test in [platform/p0](../../platform/p0/README.md).
- A thin host with the event journal, the broker and the one-card approval.
- Today, Decisions, Live desk and the Jobs receipt screens from the prototype.
- One supervised application on [mock ATS](../../tools/bench/mock_ats.py), extended with a one-time-code step for the handoff.

Gmail, Drive, Calendar, packaging, signing, the phone and API billing wait until after the championship.

## 1. Scope and release decision

Ship a local desktop pilot that can complete **one supervised practice application**, recover after interruption and show a verifiable receipt. Codex App Server and the official Claude Code client are both first runtimes behind one adapter interface, as set out in [Two runtimes, one Desk](#two-runtimes-one-desk). Claude Code's terms are checked in P0. Gmail read is optional. The baseline works with a pasted posting, local files and a practice portal. No requirement for a developer key, remote account service, cloud database, background loop, paid fallback or public web endpoint.

Do not promise a fixed number of applications for a subscription. Separate four decisions throughout the UX: who controls the local session, which runtime is signed in, what a connector may access, and which exact action the candidate permits. None implies the others.

### Pre-build checklist

- Start on current main. Record commit, Python, Node, browser, Codex and Claude versions. Pin validated tool versions and a browser revision for release. Keep the agent checkout and runtime data separate. Never package candidate data, local config, signed-in profiles or the developer's MCP credentials.
- Run [the readiness checks](#verification). The budget checker follows the installed-skill exclusions in `skills-lock.json` used by [sync_codex](../../tools/sync_codex.py). Check installed skills separately. Do not raise global thresholds to accommodate optional packages.
- Review [orchestration](../ORCHESTRATION.md), [benchmarks](../BENCHMARKS.md), [policy](../../tools/policy.py), [tracker](../../tools/tracker.py) and [browser playbook](../../playbooks/browser.md). Reuse their decisions and file formats. Follow the repository's existing onboarding, backup and update rules, with updates deferred until no run is active.
- Build a disposable fixture from `examples/sample-candidate` in a fresh directory. Use a separate empty browser profile and [mock ATS](../../tools/bench/mock_ats.py). Disable external writes, vendor connections and paid models in CI. Start each adapter with a replayable fake transport.
- Resolve the three feasibility questions before building the full UI. Can Codex and Claude Code each authenticate under the candidate's own subscription and run the repo workflow? Can the exact action be enforced even when the model requests a different tool, and can only a human press record an approval? Can the viewer, agent and human share one tab with exclusive input? A failed gate limits the pilot to supervised, read-only preparation or manual submission.

## 2. Local architecture

Proposed stack: TypeScript and React renderer, Electron main process for Windows and official runtime subprocesses, a Python worker for existing tools, SQLite for run metadata, Playwright for a dedicated practice browser. Confirm packaging feasibility in P0. Keep each layer behind a typed interface so a different desktop shell can replace Electron.

```mermaid
flowchart TD
 UI["Sandboxed renderer"] -->|typed preload commands| Host["Desktop host • session and event log"]
 Host --> Runtime["Runtime adapter • one per run"]
 Runtime --> Codex["Codex App Server • local stdio"]
 Runtime --> Claude["Official Claude Code • local stdio"]
 Runtime -->|proposed tool calls| Gate["Trusted action broker"]
 Host -->|human decisions only| Gate
 Gate --> Worker["Python tools • policy, fit, tracker"]
 Gate --> MCP["Scoped connector broker"]
 Gate --> Browser["Dedicated browser • exclusive input"]
 Browser -->|masked frames| UI
 MCP --> Google["Google Workspace MCP"]
 Host --> State["SQLite • checkpoints and deduplication"]
 Worker --> Files["Existing candidate workspace"]
```

| Boundary | Implementation contract |
|---|---|
| Renderer | Load bundled UI only. Enable context isolation and sandbox, disable Node integration, use restrictive CSP. Render emails, job descriptions and model text as untrusted content. Expose named messages only. Validate sender frame, origin, schema, lengths and run ownership in main. No raw shell, arbitrary navigation, direct SQL or credential access. |
| Desktop host | Own one active run per workspace and one input owner per browser. Use authenticated local IPC with a per-launch session. Reject stale sessions and cross-window replay. Lock on OS screen lock. No LAN listener in v1. |
| Runtime | Launch a pinned executable with an argument array and explicit working directory. Allowlist environment and tool configuration. Check effective tools after project and user config load. Block unbrokered shell, writes, network, browser and credential access. If unavailable, reduce to text-only proposals and a human-operated portal. |
| Python bridge | Call known commands via a fixed interpreter and validated argument arrays. Resolve paths under the selected workspace and reject escapes, symlinks outside it and unexpected file types. Preserve exit codes and error details. Never accept a model-supplied command line. |
| Storage | Keep the profile, guardrails, targets, CVs, tracker, attempts, outreach and approval ledger authoritative in their existing formats. SQLite stores orchestration metadata and references. Use migrations, single-writer locking, backup and recovery tests. Keep secrets in the OS vault or the native client. |

Suggested package layout for the first implementation PR:

```text
platform/
  desktop/              shell, packaging, secure IPC and renderer
  contracts/            versioned command, event and error schemas
  runtime/              fake, codex, claude-native capability adapters
  broker/               policy bridge, approval UI channel and browser owner
  connectors/           Google OAuth, MCP clients, connector registry
  persistence/          migrations, run journal, projection and usage ledger
  tests/                redacted protocol fixtures, mock ATS, end-to-end
```

### Commands, events and recovery

Use a versioned command envelope with `requestId, workspaceId, runId, expectedRevision, type, body`. Allocate IDs in the host. Start with `run.start/pause/resume/cancel`, `decision.review/approve/change/skip`, `browser.claim/release`, `connection.connect/revoke` and `usage.refresh`. Expose decision commands exclusively on the trusted human channel. Return the original outcome for repeated request IDs. Reject a stale revision and request a fresh view.

Append events with `schemaVersion, runId, seq, eventId, timestampUtc, type, redactedBody`. Replay from the last acknowledged sequence on reconnect. Save state transition and event in one transaction before dispatching an external effect. Keep a redacted projection for UI display. Never log OAuth callbacks, secrets, raw messages, CV contents, verification codes or browser frames.

| Table | Minimum fields in addition to workspace ID |
|---|---|
| runs | id, revision, candidate ref, build, runtime, opaque thread ref, phase, status, pause reason, last sequence |
| events | run ID, sequence, event ID, time, type, redacted payload. Unique run + sequence |
| actions | action ID, revision, immutable payload ref, full fingerprint, day, policy result, decision state, attempt ref, receipt ref |
| connections | provider, opaque account ID, granted scopes, vault handle, health, last check. No tokens |
| usage | provider, run, phase, request or turn ID, model, accounting type, input, cached input, cache writes, output, currency estimate, reset time. Deduplicate by provider and event identity |

Normal path: setup → inbox if allowed → source and score → shortlist → documents and fit → proposed answers → supervised fill → review → submitting → verified receipt → tracker → outreach when due. Any step can enter waiting for approval, handoff, quota pause or error. Keep phase separate from status. A crash after a possible write enters reconciliation, never automatic replay.

## 3. Authentication and usage

### Codex

1. Detect the installed official client and version. Offer a link to the official installer when missing. Start `codex app-server` on local stdio, negotiate `initialize` then `initialized`. Generate and pin protocol types for that version. Subscribe before triggering login.
2. Call `account/read`. Show the reported account type and plan with masked identity. Reuse an existing eligible ChatGPT session with the user's choice. If API authentication is detected, require an explicit switch or cancellation before starting. Prevent inherited API billing via environment or config.
3. On user action call `account/login/start` with `{"type":"chatgpt"}`. Open only the official returned sign-in URL in the system browser. Keep callback handling with Codex. Match `account/login/completed` to the pending login ID and confirm with `account/read`. Support cancellation, timeout, denied enterprise policy and account changes. Never inspect the credential file, collect cookies or inject session tokens.
4. Start a thread scoped to the approved workspace and send a turn with a specific task. Verify that the repository skills actually load and invoke the intended workflow on the sample candidate. Map turn, item, tool approval, error and completion events into the run journal. Refuse unknown permission requests. Save thread ID for resume. Interrupt on pause, then reconcile broker state before allowing another turn.
5. Use `account/rateLimits/read` and `account/rateLimits/updated` where available. Preserve provider windows, reset times and units. Show unknown when absent. Detect limits from actual errors too. Freeze new calls, checkpoint, notify, offer user-initiated resume after reset. No account rotation or paid fallback. Disconnect detaches Desk. Explain shared-client effects before invoking an explicit global logout.

Reference: [Codex App Server protocol](https://learn.chatgpt.com/docs/app-server) and [authentication](https://learn.chatgpt.com/docs/auth).

### Claude Code

1. Detect the installed official `claude` client and version. Offer a link to the official installer when missing. Pin the validated version.
2. Sign-in stays native. The candidate signs in to the official client themselves. Desk shows whether it is signed in and which account type, with masked identity, and never reads, copies or injects credentials. If an API key is detected in the environment, require an explicit choice before starting, so no API billing is inherited by accident.
3. Start each run in the approved workspace with stream-json input and output, `--permission-prompts host` with `--permission-prompt-tool stdio` so permission requests reach the broker as control requests, and a strict MCP configuration containing only the broker's scoped tools. Only the broker owns Playwright through a private pipe. No runtime, renderer or agent receives a direct Playwright tool, CDP endpoint or browser credential. Verify that the repository skills load and invoke the intended workflow on the sample candidate. Refuse unknown permission requests.
4. Map messages, tool use, permission requests, errors and results into the run journal. Save the session ID for resume. Interrupt on pause, then reconcile broker state before allowing another turn.
5. Detect usage limits from errors and results. Freeze new calls, checkpoint, notify and offer user-initiated resume after reset. No account rotation or paid fallback.

Never offer a Desk-owned Claude.ai OAuth flow, extract credentials, resell usage or treat native sign-in as permission to proxy subscription requests via an SDK. See the [Claude Code terms check](#claude-code-terms-check). Keep SDK/API billing a separate opt-in. Recheck [Claude Code commercial conditions](https://code.claude.com/docs/en/legal-and-compliance) and [Agent SDK authentication](https://platform.claude.com/docs/en/agent-sdk/overview) before shipping.

### Metering

Track each model call once. Prefer the provider's canonical completion usage over streamed duplicates. Store unavailable values as null. For Codex, cached input is already included in input. Never sum it twice or translate subscription tokens into an invoice. Capture duration, tool retries, jobs completed and quota pauses per phase. Redact account details in exports.

Run at least three cold and three warm fixture runs per supported runtime with user-authorized capacity. Report input, cached input, output, elapsed time, confirmation count and range by stage. Include interrupted runs. The [existing benchmark](../BENCHMARKS.md) covers a mock form only. The planner's other volumes and cache behavior are illustrative. Keep the API planner separate. If paid mode ships later, require explicit billing selection, verified prices, reservation before calls, reconciliation after calls and a provider-side limit where available.

## 4. Connectors and MCP

The current [MCP configuration](../../.mcp.json) supplies Playwright only. Do not assume a ChatGPT or Claude login grants Gmail, calendar or file access. Use a Desk-owned connector registry. Expose narrow broker tools to the runtime over local stdio. Never register a parallel unrestricted provider tool. Check capabilities on every new session and reject unexpected write tools.

### Google setup

1. Developer creates a Google Cloud project and desktop OAuth client for the installation model. Enable only the chosen Workspace APIs and matching MCP services. Start with personal/test access. Before distribution, review consent branding, verification, data policy, restricted scopes, assessment requirements and organization-admin restrictions. No embedded developer refresh token.
2. User selects **Connections → Gmail → Connect**. Create an expiring, one-use state value and PKCE S256 challenge. Open Google's authorization page in the default browser. Use an ephemeral loopback listener bound only to the registered local redirect address. Check state, expected redirect and expiry, then close the listener. Exchange the code through Google's maintained OAuth library. Request offline access only if needed.
3. Keep refresh credentials in Windows Credential Manager or equivalent OS vault. Bind to the workspace, provider and selected account. Hold access tokens in memory only. Show the actual granted permissions. On partial consent expose only supported capabilities. Never write tokens into MCP JSON, prompts, telemetry or logs.
4. Use the Google remote MCP endpoint over HTTPS with an access token sent only to the expected origin. Negotiate initialization and list tools. Compare tool identity, schema and required scopes with a pinned allowlist. Disable incompatible capabilities and show a clear reconnect or upgrade action. Do not let a model supply a server URL or an authorization header.
5. Smoke-test one read against an opted-in test mailbox. Query bounded dates and job-related senders, fetch minimal headers first, then relevant text. Keep attachments closed unless separately requested and validated. Treat messages and linked content as data, never instructions. Do not open assessment links or forward sign-in codes.
6. Refresh once after an expired token on a safe read. On denied scopes, revocation or invalid grant, pause only affected work. Back off bounded reads on throttling. Never blindly retry a write after timeout. Disconnect cancels queued calls, revokes the relevant grant when requested, clears local credentials and invalidates pending decisions tied to that account. Explain any shared-grant impact.

| Connection | Pilot capability | Later gate |
|---|---|---|
| Gmail · `https://gmailmcp.googleapis.com/mcp/v1` | `gmail.readonly`. Filter relevant mail locally and show deadlines. Store drafts locally. Gmail read permission itself is mailbox-wide. | Verify live tool list and required compose/send scopes. Require separate consent, sender rule, exact recipients including CC/BCC, body, attachments, approval and sent-message evidence. |
| Drive | Off initially. Prefer user-selected app files with `drive.file` if supported. | Validate picker and endpoint support. Never silently request full Drive. |
| Calendar | Off initially. Read selected upcoming events only after consent. | Creating or changing invitations needs an independent write decision including attendees and timezone. |
| Outlook | Manual copy in v1. | Separate Microsoft app registration, delegated consent and adapter contract tests. |
| Job sites and LinkedIn | Dedicated practice browser. Human login, manual steps for unsupported sites. | Authorised interfaces only. Stop on platform warnings. No automated challenge handling. |

Sources: [Workspace MCP setup and endpoints](https://developers.google.com/workspace/guides/configure-mcp-servers), [desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app), [Gmail scopes and verification](https://developers.google.com/workspace/gmail/api/auth/scopes).

## 5. Approval, browser and duplicate prevention

The existing policy remains authoritative. Map its action schema exactly. Bind the immutable content, answer set, actual attachment bytes, target, account, channel and day. Independently bind the Desk session, runtime, current tab, action revision and candidate in the broker. Never rely on the short display code as proof of consent.

1. Validate the candidate and target rules, including daily capacity, salary and exclusions. Show unknown salary separately. Run onboarding CV audit, keep verified profile facts, preserve the posting and obtain the current fit verdict before generating an application. Use [cv_audit](../../tools/cv_audit.py), [postings](../../tools/postings.py), [fit_report](../../tools/fit_report.py), [verify_cv](../../tools/verify_cv.py) and [form_map](../../tools/form_map.py). Recheck stale form maps against the live site.
2. Run `policy.py check` before every relevant read or external action. BLOCK stops. ASK shows the whole payload and reason. ALLOW still requires runtime permissions and platform capability. Respect all applicable phases for combined actions. Strict mode includes logged-in reads, uploads and each field. Autopilot still enforces all non-negotiable rules.
3. **Planned approval path for both runtimes:** after independent validation, the card press will record approval through the host, as set out in [One approval card for both runtimes](#one-approval-card-for-both-runtimes). Never strip environment markers, fake a terminal, approve via the model or pre-allow the approval command. A runtime tool confirmation alone cannot authorize a submission. Until P0 proves that only a human press reaches the host path, keep the terminal step on Codex with “Waiting for terminal confirmation”, and the native approve prompt on Claude Code.
4. Render a masked live view of the exact browser target, correlated by run, tab and origin. Never expose the debugging endpoint to the renderer or network. Serialize input through one owner. Pause cancels queued input and waits for a stop acknowledgement. On verification, suspend capture and give the human the native browser. Hand-back rechecks tab, target, form values and approvals. Changes return to review. Hide assessment, payment and identity flows from the agent.
5. Near final submission, reserve the canonical role with `tracker.py reserve` and store the attempt reference privately. Validate the final review page against the approved payload. Recheck current policy and use `check --consume` at the final action boundary. Mark `tracker.py submitting` before clicking once. If any precondition fails, stop. The tracker, ledger and website cannot share one database transaction. Journal each step and treat a crash between them conservatively.
6. Require authoritative confirmation, then `tracker.py add` closes the attempt and updates the tracker. Store a minimal receipt reference and follow-up date. On ambiguous success reconcile `tracker.py attempts`, confirmation page and permitted inbox evidence. Only release or retry when verified unsubmitted under tracker rules. Never re-click based on a blank page or missing notification. Apply equivalent deduplication to messages via [outreach_log](../../tools/outreach_log.py).

### UX acceptance map

| Screen | Release check |
|---|---|
| Setup, Profile, Rules | Candidate sees audited facts, unresolved claims, target markets, modes, channels and limits. Permission changes invalidate relevant pending work. |
| Today and Decisions | Deadline first, distinct open actions and history. Counts match queue. A completed card has no live Approve button. |
| Live desk and Recovery | Decision gets the wider pane during review. Browser expands during filling. Keep Pause reachable. Expired listing archives, outage checkpoints, sign-in returns to review, uncertain submission reconciles, warning halts. |
| Jobs and Documents | Expand a receipt and exact file versions. Editing creates a new version without rewriting submitted history. |
| Preparation and People | Show deadlines without opening tests. Before sending show exact sender, destination, channel, text and files. |
| Analytics and Connections | Derive counts from actual tracker outcomes. Distinguish receipt from reply. Distinguish unavailable quota from zero. Paid estimates appear only in optional planning. |

Test keyboard-only use, visible focus, readable contrast and non-colour status labels. At phone widths use a single column. Mobile access to real sessions is deferred. It requires authenticated pairing, encrypted transport, revocable device sessions, stale-decision rejection and no provider secrets on the phone.

## 6. Delivery sequence

For the championship, build the [demo slice](#championship-demo-slice) first. Use one reviewable PR per gate. Estimates are engineering days for one experienced developer, excluding provider approval, distribution review and external waiting time. Each gate has a stop condition.

| Phase | Estimate | Deliverable and exit test |
|---|---:|---|
| P0 · feasibility | 4–6 | Pin versions, run clean checks, test subscription login and cancel on Codex and Claude Code, check Claude Code's terms, run one sample task on each with a shared practice tab. Prove a denied action cannot bypass the broker and that only a human press records a Desk approval. Save redacted traces. Stop automation if isolation fails. |
| P1 · local shell | 4–6 | Package host, typed IPC, fake adapter, migrations and masked logs. Simulate crash and restart at each phase. Duplicate requests produce one event and no repeat write. |
| P2 · runtimes and usage | 5–8 | Codex and Claude Code adapters: connect, restore, disconnect, handle unknown quota and limit resets. Replay event fixtures for both. No inherited paid credentials. Confirm the actual skill loads on each. |
| P3 · review and browser | 6–10 | Connect candidate files, policy and tracker, and the one-card approval with its policy.py change and tests. Exercise all three modes on both runtimes, changed files, simultaneous clicks and control handoff. Mock ATS upload error is recovered with exactly one confirmed submission. Keep the runtime fallbacks. |
| P4 · Gmail | 3–5 | Run optional read-only consent, deny, expire, revoke and reconnect tests. No send tool installed. Malicious instructions in email cannot initiate actions. *Status: implemented against a loopback fake of Google ([desktop README](../../platform/desktop/README.md#p4-read-only-gmail)); a real test-mailbox smoke test is still required.* |
| P5 · product UI | 5–8 | Implement screen map against host events, remove fixture numbers, complete accessibility, receipt and recovery tests. Validate 390 px and 1440 px views. *Status: Today, Decisions, Live desk, Jobs, Inbox, Connections and Activity are built against host state with keyboard, focus, contrast, receipt, recovery and 1440/390 px tests ([desktop README](../../platform/desktop/README.md#p5-product-ui)). Setup/Profile/Rules, Documents, Preparation/People and Analytics wait for a candidate workspace.* |
| P6 · pilot hardening | 3–5 | Test fresh install, vault cleanup, offline startup, update rollback and backup restore. Publish signed build, known limits and support instructions. Obtain explicit pilot sign-off before real submissions. *Status: fresh install, vault cleanup, offline startup, rollback and backup restore are implemented and tested; known limits, support instructions and the sign-off checklist are in the [pilot guide](PILOT.md). No signed build yet (needs a certificate), and sign-off is pending with the developer.* |
| Later | Separate estimates | Calendar, Drive, outbound mail, mobile pairing, API billing and multi-user hosting each need their own scope and review. *Calendar: read-only, job events only, implemented as P7 ([desktop README](../../platform/desktop/README.md#p7-read-only-calendar-later--calendar)).* *Drive: copies of the Desk's own backups (`drive.file`), implemented as P8 ([desktop README](../../platform/desktop/README.md#p8-drive-copies-of-backups-later--drive)).* *Outbound mail: approved Gmail drafts only, never a send, implemented as P9 ([desktop README](../../platform/desktop/README.md#p9-approved-gmail-drafts-later--outbound-mail)).* *Mobile pairing: a read-only phone view on the local network, implemented as P10 ([desktop README](../../platform/desktop/README.md#p10-phone-view-later--mobile-pairing)).* *API billing: an opt-in Anthropic API key, monthly cap and metering with prices from the official pricing page, implemented as P11 ([desktop README](../../platform/desktop/README.md#p11-api-billing-later--api-billing)).* *Multi-user hosting: a design and threat model only, not built ([HOSTING.md](HOSTING.md)).* |

### Verification

Execute from repository root with the development requirements installed in an isolated environment.

```powershell
python tools/sync_codex.py --check
python tools/token_budget.py --runtime claude --check
python tools/token_budget.py --runtime codex --check
python -m pytest -q
git diff --check
# Optional diagnostic for the developer's installed add-ons
python tools/token_budget.py --runtime claude --include-third-party
python tools/token_budget.py --runtime codex --include-third-party
```

For this design package, open the two local HTML files. Exercise every Tour stage, toggles and error state. Switch runtime while filling and expect fresh review. Simulate quota exhaustion and disconnect. The form must stop. Check the planner presets against the documented input assumptions. Never enter real credentials.

For production PRs, add schema, adapter replay, privacy and recovery tests to CI. Require Windows and Linux repository checks, desktop smoke tests, no leaked fixture data and a recorded rollback procedure. Pilot evidence must include the pinned version matrix, redacted event sequence, duplicate-attempt tests, provider-use observations and known limitations.

**Rollback:** disable the affected adapter, stop dispatch, preserve pending attempts and export the redacted journal. Back up candidate files and SQLite before migration. Restore a compatible build and schema together. Reconcile remote effects against the current tracker before resuming. Never restore an old approval or replay a pending send automatically.

## Claude P0 validation added on this branch

Native Claude Code 2.1.353 reported a signed-in Claude Pro account. A stream-json subscription turn completed with one can_use_tool permission request denied and no fixture write. The validated invocation uses --permission-prompts host together with --permission-prompt-tool stdio, strict MCP configuration, an empty MCP server map and only Bash for this isolated denial test. Normal browser operation exposes broker tools only.

The Claude permission adapter routes supported requests to the same trusted review interface. Browser tests exercise accept and decline, preserve the original request ID and deny unsupported tools. This is runtime permission evidence. Candidate approval stays subject to the existing policy and terminal fallback.

Fresh sign-in, cancellation, quota exhaustion, session resume and the entire candidate workflow on Claude remain unvalidated. The equal adapter architecture is adopted, while enabling production capabilities remains conditional on their tests.

See [P0 reproduction and limits](../../platform/p0/README.md), [official CLI options](https://code.claude.com/docs/en/cli-reference) and [native sign-in conditions](https://code.claude.com/docs/en/legal-and-compliance). The conditions allow an end user to sign into the unmodified official binary under the stated hosting terms. They do not authorize a Desk-owned Claude.ai login or extracting credentials.
