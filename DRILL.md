# the drill

break the lead flow on purpose, one way at a time, and write down what actually happened.
only real numbers from real runs. a blank cell means it hasn't been run yet.

setup under test: tally form → n8n cloud → deepline (placeholder for now) → hubspot (free), owner assigned.
lead-leak on github actions, cron every 2h at :17 utc (:47 past odd hours ist). canary polls hubspot every 60s,
so canary times are accurate to ~1 min. daily checks run once, first run after 08:00 ist.

## how each round works

1. note the exact time you break it (ist, from your phone).
2. leave it broken. don't trigger lead-leak by hand, let the cron find it.
3. note the time of the first lead-leak telegram alert about it, and whether n8n's own error alert fired.
4. fix it right after the alert. note anything weird.
5. minutes to alert = alert time − break time.

## results

| # | what broke | n8n's own alert fired? | lead-leak caught it? (which check) | minutes to alert |
|---|---|---|---|---|
| 1 | lead workflow deactivated (n8n cloud, no container to stop) | | | |
| 2 | n8n's hubspot key revoked | | | |
| 3 | enrichment returns empty | | | |
| 4 | hubspot property n8n writes to removed | | | |
| 5 | owner deactivated | | | |
| 6 | form stops requiring email | | | |
| 7 | same lead submitted twice | | | |

## log

### 2026-11-28 · first live run (no break)
manual run, mode `all`. telegram: `lead-leak [kanchi test] ok · canary ok in 1.0 min · 0 in / 0 landed · fill n/a (no new contacts)`
