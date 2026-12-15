# Outreach and networking

Referrals and warm introductions convert many times better than cold
applications. One real internal referral can be worth a week of cold applying.
Networking deserves protected time every week, not leftovers.

## Who to approach, best first

1. **Warm contacts:** former colleagues and managers, alumni of the candidate's
   previous employers who now work in the target market.
2. **The hiring principal**, when a posting is written by the actual hiring
   manager rather than HR. Message them, don't just apply.
3. **In-house talent acquisition** at target companies.
4. **Agency consultants** who place the candidate's role family repeatedly. Message
   a named consultant, never a generic inbox.
5. Peers in the target team: ask for insight, not a referral, on first contact.

## Rules

- Respect `guardrails.yaml`: `outreach_connect`, `outreach_message`, `email_send`,
  and the LinkedIn daily caps (~20 connects, ~25 messages, spread out).
- `email.who_sends: candidate` means the agent drafts and the candidate sends from
  their own inbox.
- **No mass-identical messages.** Every message names the person's actual remit and
  one specific thing. Copy-paste gets caught by spam detection and by humans, and
  gets accounts restricted.
- Be honest about a gap when it's relevant and would surface at screening anyway.
- Log every send in `candidate/outreach/YYYY-MM-DD-<name>.md` with `- date:`,
  `- channel:`, `- status:` lines and the exact text. Check acceptances at 3–5 days.
  `python tools/outreach_log.py index candidate` lists everyone contacted;
  `... person --name "<name>"` shows one person's history. Names in any script
  match exactly; an accented name also finds a log under its plain spelling. If two
  logged people could match, it says AMBIGUOUS: confirm which, then use `--exact`.
- Respect `pauses` (holidays, offices closed). Nothing outbound during a pause.

## Templates (fill the brackets; adapt the levers to the candidate)

`[LEVERS]` = the candidate's two or three strongest, cost-removing facts, e.g.
"PMP-certified, trilingual AR/EN/FR, on a family visa: no sponsorship, immediate start".

**Connection note (≤300 characters)**
> Hi [NAME], [ROLE FAMILY] professional in [CITY], [ONE LEVER]. I follow [COMPANY]'s
> work in [SPECIFIC AREA] and would be glad to connect.

**Recruiter DM**
> Hi [NAME], I saw [COMPANY] is hiring a [ROLE]. I'm [LEVERS]. My background is
> [ONE CONCRETE MATCH TO THE ROLE]. I've applied via [CHANNEL]; happy to send my CV here too.

**Hiring-manager DM**
> Hi [NAME], you lead [TEAM] at [COMPANY]. I spent [X] years doing [SPECIFIC THING
> RELEVANT TO THEIR WORK] at [EMPLOYER], and I'm [LEVERS]. I've applied for the [ROLE]
> and would value ten minutes if useful.

**Application email (the candidate sends it)**
> Subject: [ROLE] ([REF]), [NAME], [ONE LEVER]
>
> Dear [NAME],
> I'm applying for the [ROLE] position ([REF/URL]).
> - [YEARS + EMPLOYER + ONE ACHIEVEMENT WITH A VERIFIED NUMBER]
> - [CREDENTIAL]
> - [LANGUAGES / RIGHT TO WORK / AVAILABILITY]
> My CV is attached. I'd welcome a short call at a time that suits you.
> Kind regards, [NAME] · [PHONE] · [EMAIL] · [LINKEDIN]

**Agency consultant**
> Hi [NAME], I see you place [ROLE FAMILY] roles in [CITY]. I'm [LEVERS], targeting
> [TITLES]. I've registered on [AGENCY]'s portal; CV attached. Anything live that fits?

**Former colleague**
> Hi [NAME], I'm now in [CITY] looking for my next [ROLE FAMILY] role. Would you be
> willing to be a reference for my time on [TEAM]? And is there anyone in your network
> here worth me speaking to?

## Follow-up cadence

| When | What |
|---|---|
| Day 5–7 after applying | Short follow-up on the original thread or to the named contact: still interested, still available, is the role still open. |
| Day 12 | Final, useful note: if filled, no problem; open to related roles. |
| Day 21 | Mark `status = silent` in the tracker. Stop. Re-approach only if a new role opens. |
