# n8n workflows

two workflows to paste into n8n (cloud or self-hosted). tested on n8n 2.49.8.

**lead-flow.json**: tally webhook → pick name/email/company → is it a canary?
- canary (`leadleak+canary-` in the email) → straight to hubspot, no enrichment, 0 credits
- real lead → deepline (placeholder) → hubspot

hubspot creates or updates the contact by email, with first/last name, company, owner, job title and `hs_linkedin_url`.

**error-alert.json**: error trigger → telegram. this is n8n's own inside-n8n alert. lead-leak's drill compares against it.

## import (5 min)

1. n8n → create workflow → `...` menu → import from file → `error-alert.json`. open the telegram node:
   pick/create your telegram credential, put your chat id in **chat id**. save, then **activate/publish it**.
   (an error workflow that isn't active is silently skipped. the only trace is a server log line.)
2. import `lead-flow.json`. in the **hubspot contact** node: pick your hubspot app token credential,
   then open additional fields → **contact owner** → pick yourself from the dropdown.
3. lead-flow → settings → **error workflow** → pick "n8n error -> telegram". save.
4. copy the production url from the **tally webhook** node. in tally: integrations → webhooks → paste it.
5. activate lead-flow. submit your form once and check the contact shows up in hubspot with an owner.

the **deepline (placeholder)** node just adds empty `jobtitle` and `linkedin_url`. swap it for the real step
when you build it. keep those two output names, or change the hubspot node to match.
