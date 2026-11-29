# lead-leak

checks from outside n8n that your leads actually landed in hubspot, with an owner and filled fields.

## the pain

- an n8n instance quietly dropped leads for 30 hours before anyone noticed ([r/n8n](https://www.reddit.com/r/n8n/comments/1xujqlo/))
- an api key expired and credits ran out, nothing errored, enrichment returned blanks, and it "looked like a slow week" for 9 days ([r/gtmengineering](https://www.reddit.com/r/gtmengineering/comments/1xrlu30/))
- most teams find out when a rep complains or pipeline looks light weeks later ([r/revops](https://www.reddit.com/r/revops/comments/1xvyv28/))

n8n's own error alerts can't see a workflow that isn't running, or a run that "succeeded" but wrote blanks or a dead owner.

## the drill: 7 ways to break a lead flow

tally form → n8n cloud → enrichment step → hubspot (free portal). each break was made on purpose, then lead-leak was
**started by hand** right after, so "minutes to alert" is how long the check takes once it runs.
on the real schedule, add the wait for the next cron run (see limits). full log with timestamps: [DRILL.md](DRILL.md).

| # | what broke | n8n's own alert | lead-leak | minutes to alert |
|---|---|---|---|---|
| 1 | lead workflow unpublished | none | caught (canary) | 23 |
| 2 | n8n's hubspot key deleted | yes, 2 min* | caught (canary) | 22 |
| 3 | enrichment returns empty (simulated step) | none, run was green | caught (fill rate) | 5 |
| 4 | n8n writes to a property that doesn't exist | yes, 1 min* | caught (canary) | 21 |
| 5 | contact owner deactivated | none, run was green | caught (canary) | 2 |
| 6 | form stops requiring email | yes, ~1 min | caught (leads in vs out) | 3 |
| 7 | same lead submitted twice (should not alert) | none | no false alarm | n/a |

\* n8n only errors when a lead comes in. here the lead was lead-leak's canary. with real traffic, n8n's alert comes with the next real lead.

what this shows: n8n's alert is faster when something *errors*. it's silent when nothing runs (1) or when the run is
green but the result is wrong (3, 5). those are the ones that cost clients.

<!-- telegram screenshot goes here -->

## what it checks

1. **canary** (every run): fills your real tally form in headless chromium with a marked test lead, waits up to 20 min for it in hubspot, checks it has an **active** owner, then deletes it.
2. **leads in vs out** (daily): yesterday's form submissions vs hubspot, matched by email. flags leads that never landed, have no owner or an inactive owner, or came in without an email.
3. **fill rate** (daily): % of yesterday's form leads with your enriched fields filled, vs the 7 days before. flags a big drop (default 30 points) or a field blank on everything.

plus a daily heartbeat in telegram. if it stops showing up, lead-leak itself is dead.

alerts are one telegram line each, with a link to the hubspot record.

## setup (~15 min)

you need: a tally form, n8n (cloud or self-hosted), a free hubspot portal, a telegram account.

1. **n8n (5 min).** import the two workflows in [examples/n8n](examples/n8n): the lead flow (sends canaries around enrichment, so they cost 0 credits) and an error alert. follow its readme.
2. **telegram bot (2 min).** message @BotFather, `/newbot`, copy the token. message your bot once, then open `https://api.telegram.org/bot<token>/getUpdates` and copy `chat.id`.
3. **hubspot key (2 min).** settings → integrations → service keys (or a private app). scopes: `crm.objects.contacts.read`, `crm.objects.contacts.write` (to delete canaries), `crm.objects.owners.read`. use a different key than n8n's, so a dead n8n key doesn't blind lead-leak.
4. **tally api key (1 min).** tally → settings → api keys.
5. **this repo (5 min).** fork it, then settings → secrets and variables → actions:
   - **secrets**: `HUBSPOT_TOKEN`, `TALLY_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
   - **variables**: `LEAD_LEAK_CONFIG` = your filled-in [config.example.yaml](config.example.yaml). use hubspot *internal* property names.
   - actions → lead-leak → run workflow → mode `all`. you should get a heartbeat in telegram.

daily report time: the second cron line in [.github/workflows/lead-leak.yml](.github/workflows/lead-leak.yml) (utc, default 08:17 ist).
for drills: run workflow with mode `daily` and `since` = the time you broke it.

run locally: `cp .env.example .env && cp config.example.yaml config.yaml`, fill both, then
`pip install -r requirements.txt && playwright install chromium && python lead_leak.py --mode all --dry-run`

## tests

`pytest` runs against fake hubspot and tally responses. no keys, no network.

## things we found running it for real

- **github's free cron is unreliable.** in the first 12 hours the 2h cron fired 2 times out of ~6, and both were 46 to 86 min late.
- **hubspot's sample contacts skew a fill rate**, so check 3 only counts contacts that came through the form.
- **an n8n error workflow that isn't active is skipped silently.** the only trace is a server log line you can't see on n8n cloud.
- **hubspot accepts a deactivated user as contact owner** without any error (drill 5). on a free portal you then can't reactivate that user without a paid seat.

## limits

- **alert speed is cron speed.** on github cron, expect "a few times a day", not "every 2h". for client work, run it on a small server with a real cron.
- github turns off scheduled workflows after 60 days with no repo activity (public repos). the heartbeat is how you notice.
- the canary waits up to 20 min before calling a lead missing, so anything that stops leads landing takes 20+ min to alert.
- check 3 needs at least 3 new leads to judge. low-volume flows can take more than a day.
- it checks that an owner exists and is active, not that it's the *right* owner.
- tally forms must be single page. fields are found by label text.
- check 2 matches by email. if your flow changes the email before hubspot, those leads look missing.
- **use a private repo or your own server for client work.** actions logs on public repos are public. lead-leak keeps lead emails and alert text out of logs, but client config and run history still shouldn't be public.

## prior art

- [ui-d/hubspot-lead-canary](https://github.com/ui-d/hubspot-lead-canary): a cloudflare worker that submits a canary through a hubspot form every 5 min and checks the contact, an active owner, and that the owner was notified. it does the canary better than this repo does (faster cadence, notification check). use it if you're on hubspot forms.
- n8n's [error trigger](https://docs.n8n.io/flow-logic/error-handling/) workflows: inside-n8n alerts. they win when a step errors (drills 2, 4) and can't see the rest.
- uptime monitors on n8n's `/healthz`: tell you n8n is up, not that a workflow ran or wrote the right thing.

what's different here: it watches the business result from outside (did the lead land, with an active owner, with
enriched fields), adds leads-in-vs-out and fill-rate checks, works with tally + n8n, and publishes a drill with real numbers.

## license

mit
