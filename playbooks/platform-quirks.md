# Platform quirks — check these before debugging anything

Each of these cost an hour or more the first time. They are browser-automation
facts, observed on real applications. Sites change; when one stops being true,
update this file.

## Universal

- **Numeric fields strip text.** Salary, notice period and years fields are often
  numeric-formatted. A sentence becomes `.20`, `15,000.` or `410,015,000`; some
  reject it as "Invalid input". **Type plain digits only.**
- **Some sites ignore programmatic input.** Value setters plus synthetic events leave
  validation failing (LinkedIn especially). Use real keystrokes
  (`pressSequentially` / `keyboard.type`).
- **A form that looks dead is usually an overlay or Shadow DOM.** Cookie panels,
  "upload successful" dialogs, or consent modals sit invisibly over the button.
  Walk shadow roots and take a screenshot before concluding a site is broken.
- **Unhandled file-chooser dialogs queue up invisibly** and swallow every later
  upload. Clear them with `browser_file_upload` passing `[]`.
- **Tracking parameters break some ATS pages.** Strip `utm_*` from aggregator
  redirects if the apply form will not render.
- **One shared browser.** Background agents do NOT get separate browsers. Two
  agents in the browser at once steal each other's tabs mid-fill. Run browser work
  sequentially. Re-resolve the target page by URL and `bringToFront()` before each
  click or upload. Use page-scoped file-chooser waits.
- **Verify against the record, not the UI.** A disappearing "Connect" label, a
  button that changed text, or a spinner that stopped is not proof of anything.
  Use the platform's "applied"/"sent" list or the confirmation email.

## LinkedIn

- Easy Apply and messaging ignore programmatic input. Use real keystrokes.
- Send connection requests **from the person's profile page**, not search results.
  Search cards re-render, so a vanished "Connect" label proves nothing. Verify at
  `linkedin.com/mynetwork/invitation-manager/sent/`.
- Connect controls can be obfuscated `<span>`s with no aria-label. Locate them by text.
- The "Add a note?" modal can render outside `[role=dialog]`. Deep-walk the DOM.
- Connection notes are limited to **300 characters**. Count before sending.
- 3rd-degree profiles hide Connect behind "More". Prefer 2nd-degree.
- **Pacing:** ~20 connection requests and ~25 messages per day, spread out. On any
  checkpoint or warning, stop writes for the day. A restricted account costs more
  days than slow pacing ever will.
- "Apply" buttons that look like an off-site redirect are sometimes LinkedIn's own
  hosted form. Check the URL before assuming it's the company portal.
- Keyword **job** search returns poor matches for many profiles. **Post** search
  (`hiring + title + city`, past week, sorted by date) and company pages work better.

## Indeed

- Easy Apply often has **no resume step**. It sends whatever CV is on the profile.
  Keep an employer-neutral CV there and check `profile.indeed.com` before submitting.
- Indeed re-parses the name from the uploaded CV and can truncate it. Check the name
  on every application.
- Confirm submissions at `myjobs.indeed.com/applied`.
- Indeed also emails "invite to apply" matches. The employer label can differ from
  the real company. Read the description and the company link before scoring.

## Workable

- `jobs.workable.com/search` indexes only **open** requisitions. It's the best sweep
  source where it has coverage. The rendered page is client-side; fetch the HTML and
  read the JSON-LD `"description"` field for the full JD.
- Submit can be blocked by the cookie-settings panel. If a cookie overlay is present,
  dispatch a click directly on the submit button element.
- **But** some listings use Cloudflare Turnstile instead. Turnstile ignores synthetic
  events, so a dispatched click hangs on "Submitting…" forever. Use a genuine
  Playwright `.click()` there. Check which blocker is present first.
- A hung submit can create a duplicate. Workable resolves it server-side and the
  confirmation email says "this application has overwritten the previous one".

## Greenhouse / Lever / Workday / SuccessFactors / Oracle / iCIMS / Phenom

- Workday needs an account per employer tenant. Save the login in the candidate's
  password manager, **not** in the repo. Workday tenants have maintenance windows;
  retry later rather than force.
- Greenhouse salary fields mangle text. Digits only.
- Phenom-based portals may refuse to render with aggregator tracking params. Strip them.
- Multi-step portals often have a final "Review" page. Screenshot it into evidence
  before submitting.

## Job boards with custom widgets (Bayt and similar)

- Profile dropdowns can be custom widgets over a hidden `<select>`, so
  `select_option` times out. Set the select's value (and any `data-value`), fire
  `change`, then save.
- "Replace CV" flows may offer to import CV entries as new **duplicates** of the
  existing profile. Decline the import.
- **Stale CVs are everywhere.** Every board holding an old CV may still say "present"
  for a job the candidate has left. Recruiters search these databases. Update or
  remove old CVs during onboarding.

## Email (webmail in the browser)

- Search with the provider's operators (Gmail: `newer_than:3d -category:promotions`).
- Open emails in a **separate page** created from the browser context. Don't navigate
  away from a tab another agent is using.
- Never click links in assessment invitations (see `assessments-and-interviews.md`).
