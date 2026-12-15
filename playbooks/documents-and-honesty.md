# CVs, cover letters and honesty

## The rule

**Same verified facts every time. Only emphasis, order and keywords change.**
Every line traces to `candidate/profile.yaml`. The job is repositioning and
translation, never invention.

Things that have been proposed in real campaigns and must always be declined:
an invented "remote contract" to fill a gap, a title the candidate never held,
a skill level rounded up, a team size or budget that was never owned.

## Positioning

- **Lead with the target title, then the candidate's identity anchors**
  (credential, domain, language, availability). Recruiters skim the first two lines.
- **Never claim a title the candidate has not held** (`never_claim_titles`).
  Describe the work instead: "requirements documentation and process mapping"
  rather than "Business Analyst".
- **Mind salary anchoring.** In some markets one title anchors a far lower band
  than another for the same work (in the Gulf campaign, one coordinator title
  anchored about half the pay of an analyst title for the same duties). Keep
  low-anchor titles as background keywords, not the headline. See the market pack.
- **Lead with whatever removes hiring cost or risk.** In the source campaign the
  single highest-value sentence was the visa line: "on a family visa: no
  sponsorship needed, available immediately". Every market has an equivalent
  (right to work, notice period, local presence). Find it during onboarding.

## Tailoring a CV (cv-tailor)

1. Read the JD and the scout's notes: must-haves, keywords, gaps, language.
2. Pick the builder mode (`tools/build_cv.py`):
   - **template**: generate from `profile.yaml` into the clean ATS template
     (single column, no tables or graphics, selectable text).
   - **own**: keep the candidate's own Word layout and swap the text sections.
3. Write a **variant file** in `candidate/cv/variants/<company>_<role>.yaml`: the
   title line, summary and ordered/filtered bullets. Never edit a .docx by hand.
4. Build (the builder refuses never-claim titles anywhere, "certified" next to
   anything that isn't a credential on file, work-authorisation wording that isn't
   the profile's own, and an availability line the candidate didn't approve word for
   word), convert to PDF, then **verify** with `tools/verify_cv.py --variant`. It re-runs
   those fact checks and then checks the document:
   - the page count fits the market norm (see market pack)
   - the full name, credential IDs and correct end dates are present
   - no placeholders (`[END DATE]`, `XX`, `TBD`, `[`)
   - **no other employer's name leaked in from a previous variant**
   - **no gap word the candidate can't defend** (from `gaps[].keywords`)
   - **every summary sentence and re-worded bullet cites the profile facts it rests
     on and uses their words** (`tools/claims.py`, below)
5. Keep an **employer-neutral CV** (`candidate/cv/out/<name>_CV.pdf`) for job-board
   profiles. It must contain no target-company name.

## Evidence for every claim: who checks what

A CV passes through three different checks. None of them alone proves a CV is true.

| Check | Who | What it establishes | What it can't |
|---|---|---|---|
| Rules (`build_cv.py`, `verify_cv.py`) | tool | no never-claim title, no unheld certification, no invented number, the profile's own work-authorisation wording, document hygiene | meaning |
| Evidence (`claims.py check`) | tool | each summary sentence and re-worded bullet cites real profile facts and uses only their words (light stemming; function words and numbers aside) | whether a sentence built from the facts' words still misleads |
| Reading the claims | agent | the sentence means what the facts say: no inflation, no merged facts that imply more | it's a judgement; the candidate sees the result |
| Confirmation (`claims.py approve`) | candidate | this exact wording is true, although the profile doesn't say so in these words | anything else: it binds one wording against the cited facts' current text |

- Write from the facts' own words. "Led" for a bullet that says "supported",
  "expert in" for a tool the profile only lists, a technology the profile never
  names: all of these need the candidate's confirmation, and usually the right
  move is to drop them.
- A claim the candidate confirms is recorded in `candidate/cv/claim_reviews.jsonl`.
  It is never added to `profile.yaml`. If it states a new fact, the candidate adds
  that fact to the profile in their own words, then the claim can cite it.
- Changing the claim's words, or the text of a fact it cites, needs a new
  confirmation. A claim that cites nothing is bound to the whole profile.
- Gap answers, salary, private fields and references can never be evidence.
- A PASS from the verifier means these checks passed. It is not proof that every
  sentence is true: the candidate still reviews the documents.

## The fit check: is this CV right for this posting?

A CV can contain only true claims and still be the wrong CV for the job. After it
verifies, `cv-tailor` writes a fit report (`tools/fit_report.py`) against the
**saved** posting:

- every requirement **quoted word for word**, so none is invented, and every bullet or
  must/required sentence accounted for, so none is quietly dropped (`[checked]`);
- for each: mandatory, preferred or eligibility, and met, unmet or unknown, with the
  profile facts and the CV text that show it (`[judgement]`: the agent's reading);
- **an unmet must-have means don't apply, whatever the score**; an unknown one goes
  to the candidate; a met must-have the CV doesn't show means tailor again.

The verdict is tied to the exact posting text, profile, variant, CV and report.
Change any of them and it is stale. It is not an employer ATS score and predicts
nothing about hiring.

## Cover letters and application emails

- Use the `cover-letter-generator` skill. Short: about 250–350 words; three paragraphs.
- Name the role and one specific thing about the employer's actual work.
- **State a relevant gap plainly when it will surface at screening anyway.** It reads
  as judgement. But **never as a question** that gates the application ("if X is
  required, let me know…"). Present the profile, attach the CV, stop. Gap discussion
  happens after the recruiter replies. In the source campaign, question-first emails
  correlated with low interview conversion.
- Subject line names the role, not a question.
- No salary figure in a first message unless the posting or an agency asks for one.

## Screening-question answers

- Pull the answer from `profile.yaml → gaps[].screener_answer` so it's identical
  across employers.
- Years questions: use the exact `tenure_statements`. Never round up.
- Yes/No capability questions the candidate can't truthfully answer "yes" to get "No".
  If that kills the application, the role failed the mandatory gate. That's the system
  working.
- Salary fields: `salary.single_number` in digits; use a `locked_quotes` figure if
  one exists for that employer.
- If a question can't be answered truthfully, or needs a judgement call (relatives
  at the company, criminal record wording, disability disclosure, unusual legal
  attestations): **stop before submitting and ask the candidate**.

## Languages

Write in the language the posting is written in, if it is one of
`targets.yaml → document_languages`. Never claim a level above `profile.yaml →
languages`. A CV in a second language must carry the same facts as the main one.
Do not translate job titles into something the employer never called them.
