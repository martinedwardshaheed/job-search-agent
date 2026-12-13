---
id: gulf
name: Gulf (GCC)
countries: [United Arab Emirates, Saudi Arabia, Qatar, Kuwait, Bahrain, Oman]
currency: AED, SAR, QAR, KWD, BHD, OMR
salary_period: month
last_reviewed: 2026-12-13
---

# Gulf (GCC) market pack

This pack carries the most field-tested knowledge in the repo. It was built from a
long UAE campaign. KSA/Qatar/Kuwait/Bahrain/Oman sections are thinner. Run
`/new-market` to deepen a specific country before relying on it.

## 1. Work authorisation

- Employment is normally **employer-sponsored**: the employer arranges the work
  permit and residence visa. Postings rarely say this; assume it unless the posting
  says "own visa" or "visa provided".
- **A candidate already resident on a family/spouse visa is a strong selling point.**
  The employer still arranges a work permit, but no residence sponsorship, relocation
  or long visa wait. Lead with it: "on a family visa: no sponsorship needed,
  available immediately". (verify the current rules per country)
- **Nationalisation programmes** reserve roles for citizens: Emiratisation (UAE),
  Saudisation / Nitaqat (KSA), Qatarization, Kuwaitization, Bahrainisation,
  Omanisation. Hard-reject postings that say "UAE Nationals only", "Saudi nationals",
  "Emirati", "Qatari", "Nafis" or similar. One sweep in the source campaign surfaced
  six such roles; this gate saves hours a week.
- Some roles require a visa type the candidate can't get (e.g. "must hold own Golden
  visa / freelance permit"). Reject unless the candidate has it.
- A candidate who is **not** resident should state the visa they would need and their
  notice period plainly. Many employers filter out candidates abroad.

## 2. Where to search (ranked by real yield in the UAE campaign)

| Rank | Source | Use for | Notes / traps |
|---|---|---|---|
| 1 | `jobs.workable.com/search` | Sweeping | Indexes **only open** requisitions. Full JD in JSON-LD. |
| 2 | **Company career portals** | Applying | Highest conversion. Check target employers directly every run. |
| 3 | Indeed (`ae.indeed.com`, `sa.indeed.com` …) | Volume | Easy Apply often has no CV step. See platform quirks. |
| 4 | LinkedIn **posts** | Fresh leads | Search `hiring + title + city`, past week, by date. Keyword *job* search yields poor matches. |
| 5 | GulfTalent | Professional roles | Good matches but **unreliable inventory**: follow the redirect; many are closed at source. |
| 6 | Naukrigulf, Bayt | Inbound + volume | **CV databases recruiters search.** A complete profile produces inbound leads. Easy Apply here produced weak outcomes; prefer the employer's portal. |
| — | Dubizzle, Monster Gulf, Laimoon, Qureos, TalentMate | Low | Little usable yield for professional roles in the source campaign. |

**UAE extras:** free-zone career pages (DIFC, DMCC, Dubai Internet City/TECOM,
JAFZA, Dubai South, Dubai Silicon Oasis, ADGM) and semi-government employers
(Emirates Group, DP World, Emaar, ENOC, DEWA, RTA). `jobs.dubaicareers.ae` lists
Dubai-government roles. (verify URLs)
**KSA extras:** large employers' own portals (Aramco, SABIC, STC, PIF portfolio
companies), Tanqeeb. Many roles are nationals-only. (verify)

Glassdoor and Indeed company reviews are **research-only** in the Gulf: thin on
listings, useful for salary and reported interview questions.

## 3. Search tactics that work here

- **Title anchoring is real.** In the UAE campaign, "Project Coordinator" searches
  returned construction and joinery roles paying roughly AED 2,000–6,000/month. The
  same governance work under "PMO Analyst / Project Analyst" was advertised at
  roughly AED 8,000–14,000 (2026 observation, one role family). Find the
  equivalent for the candidate's family and lead with the better-anchored title.
- Search by **company name** and **domain vocabulary** (e.g. "RAID", "PMO",
  "transformation portfolio"), not only by title.
- Recency matters: popular LinkedIn listings pass 100+ applicants within a day.
- **Abu Dhabi vs Dubai vs Sharjah:** the cities are a commute apart, and many
  candidates won't commute between them. Capture the candidate's exact city and
  arrangement rules at onboarding.

## 4. CV and application conventions

- 2 pages is normal for mid-career. Photo, nationality and visa status are
  **commonly included** and often asked on forms. Date of birth and marital status
  are sometimes asked. Include only what the candidate agrees to (`profile.yaml → private`).
- Put **visa status and availability in the header**. It's the first filter.
- English is standard. **Arabic** is a differentiator (sometimes required in
  government / customer-facing roles). **French** opens francophone-account roles.
- Forms often ask: current/last salary, expected salary, notice period, visa status,
  relatives at the company (answer truthfully; ask the candidate), driving licence.
- Salary and notice fields are numeric. Digits only.

## 5. Salary norms (verify)

- Quoted **monthly**, usually as a **total package** (basic + housing + transport).
  Clarify basic vs total when a form asks.
- No personal income tax in the GCC.
- Benchmark with: recruiter salary guides (Hays, Michael Page, Robert Walters Gulf
  guides), Glassdoor/Bayt salary pages, and the bands in live postings. Record the
  sources in `candidate/targets.yaml → salary.note`.

## 6. Working week, holidays, hiring rhythm (verify every year)

- **UAE:** Monday–Friday (government Friday half-day). **KSA, Qatar, Kuwait,
  Bahrain, Oman:** Sunday–Thursday.
- Offices close for **Eid al-Fitr** and **Eid al-Adha** (lunar dates, move about
  11 days earlier each year), Islamic New Year, the Prophet's Birthday, and National
  Days (UAE 2 December, KSA 23 September, Qatar 18 December; check the others).
  Add these to `guardrails.yaml → pauses` so follow-ups don't land on closed offices.
- **Ramadan** shortens working hours and slows hiring decisions. **July–August**
  is slow while decision-makers travel.

## 7. Scam and risk signals

- Fees for visas, medicals, training or "processing", always.
- WhatsApp-only recruiters, free-mail addresses for big brands, offers with no interview.
- Passport copies requested before an offer.
- Salaries far above market for a junior title.

## 8. Reply-rate expectations

The source campaign assumed a 3–5% response to cold applications in Dubai, and
real results came in **below** that for cold portal applications. Named contacts
and referrals did much better. Use the honest-math test: under 2% after 100
applications means fix the positioning, not the volume.
