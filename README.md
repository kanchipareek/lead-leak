# lead-leak

a small checker that sits outside my n8n lead flow and tells me when leads stop landing in hubspot.

## why i built this

i kept reading the same story. someone's n8n instance [drops leads for 30 hours](https://www.reddit.com/r/n8n/comments/1xujqlo/) and they lose a client.
someone's api key expires, enrichment quietly returns blanks, and for [nine days it just looks like a slow week](https://www.reddit.com/r/gtmengineering/comments/1xrlu30/).
and most people [find out when a rep complains](https://www.reddit.com/r/revops/comments/1xvyv28/).

n8n has error alerts, but they live inside n8n. if the workflow isn't running, or it runs fine and writes garbage, nobody tells you.
so lead-leak doesn't look at n8n at all. it looks at hubspot and asks: did the lead show up, does it have an owner, did enrichment actually fill anything.

## i broke my own flow 7 times

my setup: tally form → n8n cloud → enrichment step → free hubspot. i broke it on purpose, one way at a time,
and wrote down what happened. full timestamps are in [DRILL.md](DRILL.md).

one thing to be upfront about: i started lead-leak by hand right after each break. so these minutes are how long the check
takes once it runs, not how fast the schedule would catch it. on the real schedule you add the wait for the next run.

| # | what i broke | n8n's own alert | lead-leak | minutes |
|---|---|---|---|---|
| 1 | unpublished the workflow | nothing | caught it | 23 |
| 2 | deleted n8n's hubspot key | 2 min* | caught it | 22 |
| 3 | made enrichment return empty | nothing, run was green | caught it | 5 |
| 4 | pointed n8n at a property that doesn't exist | 1 min* | caught it | 21 |
| 5 | deactivated the contact owner | nothing, run was green | caught it | 2 |
| 6 | made email optional on the form | ~1 min | caught it | 3 |
| 7 | sent the same lead twice (shouldn't alert) | nothing | no false alarm | - |

\* n8n only errors when a lead comes in. in my test that lead was lead-leak's own test lead.

honestly, n8n wins whenever something actually errors. where it goes quiet is when nothing runs at all (1) or when the run
is green but the result is wrong (3 and 5). 5 was the one that got me. hubspot happily gave the lead to a deactivated user,
n8n said everything was fine, and this showed up 2 minutes later:

![telegram alert: test lead landed but its owner is inactive or deleted](docs/drill5-alert.jpg)

## what it checks

1. **test lead.** it fills my real tally form with a fake lead (headless browser), waits up to 20 min for it to show up in hubspot, checks the owner is an active user, then deletes it.
2. **leads in vs leads out.** once a day it takes yesterday's form submissions and looks each email up in hubspot. it flags anything that never landed, has no owner, or came in without an email.
3. **fill rate.** once a day it checks how many of yesterday's form leads actually got the enriched fields filled, compared to the week before. if it drops hard (like 95% to 10%), i hear about it.

every alert is one line in telegram with a link to the record. there's also a short "all good" message every morning, so if that stops coming i know lead-leak itself died.

## stuff i learned running it for real

- **github's free scheduler is flaky.** i set it to run every 2 hours. in the first 12 hours it ran twice, and both runs were 46 to 86 min late.
- **hubspot's sample contacts mess up the numbers**, so the fill rate only counts leads that came through the form.
- **an n8n error workflow that isn't switched on just gets skipped.** no warning anywhere you'd see on n8n cloud.
- **hubspot lets you assign leads to a deactivated user** with zero errors. and on a free portal you can't reactivate that user without paying for a seat.

## setting it up (~15 min)

you need a tally form, n8n, a free hubspot portal and telegram.

1. **n8n.** import the two workflows from [examples/n8n](examples/n8n). one is the lead flow (it skips enrichment for test leads so they don't cost credits), the other sends n8n's errors to telegram. there's a short readme in there.
2. **telegram.** message @BotFather, `/newbot`, copy the token. send your bot a message, then open `https://api.telegram.org/bot<token>/getUpdates` and grab `chat.id`.
3. **hubspot key.** settings → integrations → service keys. give it `crm.objects.contacts.read`, `crm.objects.contacts.write` and `crm.objects.owners.read`. make it separate from n8n's key, otherwise one dead key takes out both.
4. **tally key.** tally → settings → api keys.
5. **this repo.** fork it, then settings → secrets and variables → actions:
   - secrets: `HUBSPOT_TOKEN`, `TALLY_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
   - variable: `LEAD_LEAK_CONFIG`, which is your filled in [config.example.yaml](config.example.yaml). use hubspot's internal property names, not the labels.
   - then actions → lead-leak → run workflow → mode `all`. you should get a message in telegram.

the morning report time is the second cron line in [the workflow file](.github/workflows/lead-leak.yml). it's in utc, default is 8:17am ist.
if you want to run your own drill, use mode `daily` and put the time you broke it in `since`.

to run it on your own machine: copy `.env.example` to `.env` and `config.example.yaml` to `config.yaml`, fill them in, then
`pip install -r requirements.txt && playwright install chromium && python lead_leak.py --mode all --dry-run`.

`pytest` runs the tests against fake hubspot and tally responses, no keys needed.

## what it doesn't do

- it's only as fast as the scheduler, and github's isn't reliable. if this is watching a client's leads, run it on a small server with a normal cron.
- the test lead waits 20 min before calling it missing, so anything that stops leads landing takes 20+ min to show up.
- the fill rate needs at least 3 new leads to judge. low volume flows can take a day or more.
- it checks that a lead has an active owner, not that it's the right owner.
- tally forms have to be single page.
- it matches leads by email. if your flow changes the email on the way, those leads will look missing.
- github turns off scheduled workflows after 60 days of no activity on a public repo. the morning message is how you'd notice.
- don't run it for clients from a public repo. the logs are public. i keep lead emails and alert text out of them, but client setup still shouldn't be out there.

## other stuff that does something similar

- [ui-d/hubspot-lead-canary](https://github.com/ui-d/hubspot-lead-canary) sends a test lead through a hubspot form every 5 min and checks the contact, the owner and whether the owner got notified. it's better at the test lead part than mine. if you use hubspot forms, look at that first.
- n8n's [error trigger](https://docs.n8n.io/flow-logic/error-handling/). good when a step errors (drills 2 and 4), can't see the rest.
- uptime monitors on n8n's `/healthz`. they tell you n8n is up, not that your workflow did anything.

the difference with lead-leak is that it only cares about the end result in hubspot, it also checks leads in vs out and the
fill rate, it works with tally and n8n, and i actually broke things to see what it catches.

mit license
