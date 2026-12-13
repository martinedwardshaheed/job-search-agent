---
name: new-market
description: Add or refresh a job-market pack (a country, region or city) so the agents can search, screen and write documents for it, then add it to the candidate's targets. Use for "I also want jobs in Germany", "add Saudi Arabia", "refresh the UK pack".
argument-hint: "<market id or country>, e.g. europe-de, gulf-sa, canada"
---

1. Work out the pack id: a country inside a shipped region → `<region>-<code>`
   (`europe-de`, `gulf-sa`); otherwise a plain id (`canada`, `india`).
2. If `markets/<id>.md` exists, show `last_reviewed` and ask: refresh or keep?
3. Dispatch `market-researcher` with the id, the candidate's role family and lead
   titles (from `candidate/targets.yaml`). It writes the pack from
   `markets/_TEMPLATE.md` with sources.
4. Show the candidate the essentials: work authorisation (can they work there
   without sponsorship?), the top sources, title vocabulary, CV conventions, salary
   quoting. Flag anything the researcher could not confirm.
5. Ask whether to add it to `targets.yaml → markets`, with locations, arrangements
   and a salary floor for it. Write only after they confirm.
6. If the market needs a document language the candidate hasn't confirmed, ask
   before adding it to `document_languages`.
