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
5. Keep an **employer-neutral CV** (`candidate/cv/out/<name>_CV.pdf`) for job-board
   profiles. It must contain no target-company name.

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
