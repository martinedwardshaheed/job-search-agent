# The Desk: multi-user hosting (design and threat model, P12)

Status: **design only. Nothing here is built.** This document says what hosting The Desk for many
people would take, what could go wrong and what must be decided first. It is meant to be reviewed
and decided on, not merged into a product plan by default.

## 1. Why there is no code in P12

The Desk today is a single-person desktop app on the person's own computer. Every protection built
so far (P1–P11) assumes that. A hosted version would have to hold other people's CVs, inboxes,
calendars and job applications on servers someone operates. That brings legal, operational and cost
decisions (data controller role, where data lives, who is on call, who pays) that only the owner of
this project can make. Writing server code before those decisions would mean guessing them.

## 2. What the current design assumes (single user, local)

These assumptions are true today. A hosted version breaks each one, and each needs a replacement.

| Area | Today | Where |
|---|---|---|
| Candidate data | One `candidate/` folder, gitignored, on the person's disk | `.gitignore`, `AGENTS.md` |
| Run journal | One SQLite file in the app's data folder; backups beside it | `platform/persistence/journal.py`, `docs/desk/PILOT.md` |
| Secrets | OS secret store per computer (Electron `safeStorage`), one vault file per connection | `platform/desktop/src/vault.ts` |
| Google sign-in | Desktop OAuth with PKCE and a one-shot `127.0.0.1` callback | `src/gmail.ts`, `src/google.ts` |
| Approvals | The person approves in the Desk window, bound to the exact payload's fingerprint; real candidates approve `policy.py` in their own terminal | `src/practice.ts`, `AGENTS.md` |
| Browser | One local browser controlled by one person; the practice browser is disposable | `src/practice.ts`, `playbooks/browser.md` |
| Window | Sandboxed renderer, context isolation, named IPC only | `src/main.ts` |
| Phone view | LAN only, self-signed TLS, the person pins the fingerprint | `src/phone.ts` (P10) |
| Paid API | The person's own key and cap, on their computer | `src/billing.ts` (P11) |
| AI runtimes | The person's own Claude or ChatGPT subscription through the native clients | `platform/persistence/runtime_worker.py` |

The last row matters most. **Subscription sign-ins are personal.** A hosted service cannot run
many people's work on one person's subscription. It would need API billing (P11's direction) or a
design where each person's own client runs on their own device.

## 3. Options

| Option | What runs where | Fits the current design? | Main cost |
|---|---|---|---|
| **A. Stay local (recommended default)** | Everything on each person's computer, as now; optional encrypted sync of backups (P8) | Yes | None new |
| **B. Local app with a thin sync service** | The app stays local. A server stores only **end-to-end encrypted** backups and phone-view relays; it cannot read them | Mostly; keys stay on devices | Key management, recovery when a device is lost |
| **C. Fully hosted, one tenant per person** | Server-side journal, browser automation and API calls per person; web UI | No: every row of §2 changes | Operations, security reviews, API spend, legal |
| **D. Coach or agency hosting** (one operator, several candidates) | As C, plus roles: operator and candidate | No | As C, plus the authority problem in §5.4 |

Recommendation: **A**. Consider **B** only if people need to work from more than one computer.
**C** and **D** need the decisions in §5 first.

## 4. Threat model (for options C and D)

Assets: CVs and profiles (personal data); inbox and calendar contents; OAuth refresh tokens; API
keys and spend; application submissions made in the person's name; approval records; journal history.

Actors: an outside attacker; another tenant; a malicious or compromised operator or employee; a
compromised dependency or build; hostile content in job postings and emails (prompt injection,
`AGENTS.md` rule 10); a stolen phone or laptop with a live session.

| STRIDE | Threat | Required control |
|---|---|---|
| Spoofing | Someone signs in as a candidate, or forges an approval | Strong authentication with phishing-resistant MFA; approvals bound to the exact payload fingerprint, as today, plus a fresh re-authentication for submit and send |
| Tampering | Changing a CV, an answer or a draft after approval | Keep the P3 and P9 binding: approve the bytes, re-check the bytes at the action boundary; an append-only, hash-chained approval log |
| Repudiation | "I never approved that application" | A signed, timestamped approval record per action, readable by the candidate; no shared operator approvals |
| Information disclosure | Tenant A reads tenant B's data; the operator reads inboxes; logs leak CV text | Per-tenant encryption keys; row-level tenant isolation tested on every query; metadata-only logs (as the P9 and P11 journals already do); no prompt or CV text in telemetry |
| Denial of service | One tenant exhausts the API budget or rate limits | Per-tenant caps enforced on the server (P11's cap made server-side); per-tenant queues; no shared retries |
| Elevation of privilege | Hostile page content steers an agent into acting for someone; a token for one service is used for another | Content stays data, never instructions (rule 10); one scope per grant (P4/P7/P8/P9); per-tenant browser contexts that are destroyed after use; no cross-tenant tool access |

Specific risks a hosted version adds:

1. **Server-side browser automation in a person's name.** Employer sites and LinkedIn see logins
   from data-center addresses. That triggers checkpoints (rule 7) and may break site terms.
   Submissions must stay human-operated, as P3 already requires.
2. **Refresh tokens at rest for many people.** A breach then reaches many inboxes. This needs an
   HSM or KMS-wrapped per-tenant key, short-lived access tokens, revocation on every sign-out, and
   Google's app verification, which for restricted scopes (the Gmail ones) includes a security assessment.
3. **Prompt injection at scale.** One malicious posting reaches every tenant who views it. Agents
   must read postings in a context with no write tools; writes come only from the approved payload.
4. **The approval channel.** On a desktop, "the person saw it" is the window on their screen. Hosted,
   it must be a re-authenticated, per-action confirmation; never email links or bulk approvals.

## 5. Decisions needed before any build

1. **Who operates it and who is the data controller**, in which jurisdictions, under which privacy
   law (GDPR, UK GDPR, others), with what retention and deletion promises.
2. **Who pays for AI usage.** Subscriptions cannot be shared, so it is either per-person API keys
   (P11's model, with server-enforced caps) or the operator's account, re-billed.
3. **Google OAuth app verification** for a public, multi-user client. Calendar's scope is sensitive and
   the Gmail scopes are restricted; restricted scopes also require a security assessment.
4. **Whether an operator (coach or agency) may act for a candidate.** If yes, approvals must still
   be the candidate's own (`AGENTS.md`: "approve is the candidate's yes"). An operator role would
   need a written, revocable delegation per phase. This document recommends **not** allowing operator approvals.
5. **The incident response and on-call owner.**

## 6. If option B is chosen: smallest safe next step

The design only; it would be its own reviewed PR:

- Client-side encryption of backups before upload (a key derived from a passphrase the person
  keeps, Argon2id with XChaCha20-Poly1305). This fixes P8's stated limit that backups are uploaded unencrypted.
- A sync service that stores ciphertext and opaque device ids only. It cannot decrypt and holds no
  OAuth tokens or API keys.
- The phone view through a relay that sees only ciphertext, with the P10 pairing extended to exchange
  a device key.
- Tests: the server cannot read the data (a test with the server's full database dump and no key), a
  lost passphrase means lost data (said plainly), and revoking a device stops its access.

## 7. What this PR changes

Only documentation: this file and the "Later" row in `docs/desk/README.md`. No code, no new
dependency and no behaviour change.
