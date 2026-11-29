# lead-leak

checks from outside n8n that your leads actually landed in hubspot, with an owner and filled fields.

> work in progress. the drill results below haven't been run yet. no numbers until they're real.

## what it checks

1. **canary** (every 2h): submits a marked test lead through your real tally form in headless chromium, waits up to 20 min for it in hubspot, checks it has an active owner, then deletes it.
2. **leads in vs out** (daily): yesterday's tally submissions vs hubspot, matched by email. flags leads that never landed, have no owner, have an inactive owner, or came in without an email.
3. **fill rate** (daily): % of yesterday's new contacts with your enriched fields filled, vs the 7 days before. flags a big drop (default 30 points), or a field that's blank on everything.

plus a daily heartbeat line. if it stops showing up, lead-leak itself is dead.

## setup

you need: a tally form that posts to n8n by webhook, n8n writing contacts to hubspot, a telegram account.

**1. telegram bot (2 min).** message @BotFather, `/newbot`, copy the token. send your bot any message, then open `https://api.telegram.org/bot<token>/getUpdates` and copy `chat.id`.

**2. hubspot token (3 min).** in hubspot: settings → integrations → private apps (on newer portals this can be under "legacy apps") → create. scopes: `crm.objects.contacts.read`, `crm.objects.contacts.write` (to delete the canary), `crm.objects.owners.read`. use a separate app from the one n8n uses, so revoking n8n's key doesn't blind lead-leak.

**3. tally api key (1 min).** tally → settings → api keys.

**4. tell n8n to skip enrichment for canaries (2 min).** add an IF node before your enrichment step: if email contains `leadleak+canary-`, go around enrichment straight to the hubspot step. canaries then cost 0 enrichment credits. leave owner assignment in the canary's path, that's what it tests.

**5. fork/clone this repo and add settings (5 min).**
- repo → settings → secrets and variables → actions → **secrets**: `HUBSPOT_TOKEN`, `TALLY_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.
- same page → **variables** → `LEAD_LEAK_CONFIG`: paste your filled-in [`config.example.yaml`](config.example.yaml). one config per client: set `client_name` and `timezone` at the top. the daily report time is the second cron line in `.github/workflows/lead-leak.yml` (utc, default 08:17 ist).
- actions tab → lead-leak → run workflow → mode `all`. you should get a heartbeat in telegram.

run locally instead: `cp .env.example .env`, `cp config.example.yaml config.yaml`, fill both, then
`pip install -r requirements.txt && playwright install chromium && python lead_leak.py --mode all --dry-run`.

## tests

`pytest` runs against fake hubspot/tally responses. no keys, no network.

## limits (honest)

- **alert speed is cron speed, and github cron is unreliable.** in our first 12 hours, the 2h cron fired 2 times out of ~6, and both were 46 to 86 min late (see [DRILL.md](DRILL.md)). github calls scheduled runs best effort. so expect "a few times a day", not "every 2h". daily checks can take up to ~24h.
- **github turns off scheduled workflows after 60 days with no repo activity** (public repos). the heartbeat is how you notice.
- tally forms must be single page. fields are found by label text.
- check 2 matches by email. if your flow changes the email before writing to hubspot, those leads will show as missing.
- **for client work, use a private repo or your own server.** actions logs on a public repo are public. lead-leak keeps lead emails and alert text out of the logs, but client config and run history still shouldn't be public.
- a failed run turns red on github, and github emails you about failed scheduled runs. that's a free second alert channel.

## license

mit
