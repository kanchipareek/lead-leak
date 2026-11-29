# the drill

break the lead flow on purpose, one way at a time, and write down what actually happened.
only real numbers from real runs. a blank cell means it hasn't been run yet.

setup under test: tally form → n8n cloud → enrichment step → hubspot (free), owner assigned.

## how the runs were triggered (read this before the numbers)

for speed, every row below was triggered **by hand** right after the break ("run workflow" in github actions),
not by the 2h cron. so "minutes to alert" = how long lead-leak's check takes once it runs.

on the real schedule (cron every 2h) add the wait for the next run: **0 to ~2h, plus whatever delay github adds**.
the canary waits up to 20 min for a lead before calling it missing, so anything that stops leads landing
takes ~20+ min to alert even when triggered by hand.

daily checks normally look at yesterday. for the drill they were run with `since` = the break time,
so they look at everything from the break until the run.

## how each round works

1. note the exact time you break it (ist, from your phone).
2. right away: actions → lead-leak → run workflow, with the mode below. for daily-check rounds, put the break time in `since`.
3. note the time of the first lead-leak telegram alert about it, and whether n8n's own error alert fired.
4. fix it right after. note anything weird.
5. minutes to alert = alert time − break time.

## results

| # | what broke | how run | n8n's own alert fired? | lead-leak caught it? (which check) | minutes to alert |
|---|---|---|---|---|---|
| 1 | lead workflow unpublished (n8n cloud, no container to stop) | manual, `canary` | no | yes, canary | 23 |
| 2 | n8n's hubspot key deleted | manual, `canary` | yes, 2 min (needs a lead to come in) | yes, canary | 22 |
| 3 | enrichment returns empty (simulated step, not live deepline) | manual, `daily` + `since` | no (run was green) | yes, fill rate | 5 |
| 4 | n8n writes to a hubspot property that doesn't exist | manual, `canary` | yes, 1 min (needs a lead to come in) | yes, canary | 21 |
| 5 | owner deactivated | manual, `canary` | no (run was green) | yes, canary | 2 |
| 6 | form stops requiring email | manual, `daily` + `since` | yes, ~1 min | yes, leads in vs out | 3 |
| 7 | same lead submitted twice | manual, `daily` + `since` | none (correct) | no false alarm (correct) | n/a |

## log

### 2026-11-28 · first live run (no break)
manual run, mode `all`. telegram: `lead-leak [kanchi test] ok · canary ok in 1.0 min · 0 in / 0 landed · fill n/a (no new contacts)`

### 2026-11-29 · first scheduled daily run (no break)
cron, ~09:47 ist. two messages:
- `hs_linkedin_url blank on all 3 new contacts from 2026-11-28 and the 7 days before`. true: the enrichment step is still a placeholder that writes blanks.
- heartbeat: `daily: 1 problem(s) above · canary ok in 1.0 min · 1 in / 1 landed · fill 0% of 3 (7d n/a)`

finding: 2 of the 3 "new contacts" were hubspot's sample contacts (brian halligan, maria johnson), not form leads.
fix: fill rate now only counts contacts whose email came through the form (`fill_scope: form`, the default).
also confirmed: no leftover canary contact in hubspot from the overnight runs, so canary cleanup works there.

finding: the daily report came at 08:35 ist, not 09:47. github started the 07:47 run ~45 min late, which put it inside
the "8 to 10am" window, so a late run plus an on-time run could both send a daily report.
fix: the daily checks now have their own cron line and the run decides by which cron fired, not by the clock.

### 2026-11-29 · drill 1: lead workflow unpublished
- 09:32 ist: unpublished the lead flow in n8n cloud. started lead-leak by hand (mode `canary`) right after.
- 09:35: canary submitted (its email stamp: `20261129t040500` utc). github took ~3 min to start the run.
- 09:55: telegram `canary: test lead ... didn't reach hubspot within 20 min`. github also emailed "run failed" at 09:55.
- n8n's own error alert: nothing. a workflow that isn't running can't error.
- minutes to alert: 23 (3 to start + 20 canary wait). on the 2h cron, add up to ~2h plus github's delay.

### 2026-11-29 · finding: github's 2h cron dropped most runs
from the actions list, 28 nov 23:16 ist to 29 nov 11:26 ist. the 2h cron should have fired ~6 times
(23:47, 01:47, 03:47, 05:47, 07:47, 09:47 ist). it fired twice:
- 03:13: the 01:47 slot, ~86 min late
- 08:33: the 07:47 slot, ~46 min late
the other 4 never ran. github says scheduled runs are best effort and can be delayed or dropped.
so on free github cron, "every 2h" really means "a few times a day, often an hour or more late".
the daily heartbeat is how you notice if it stops completely.

### 2026-11-29 · drill 2: n8n's hubspot key deleted
- 11:30 ist: deleted the service key n8n uses (lead-leak has its own key). started lead-leak by hand (mode `canary`).
- 11:32: n8n's own alert: `n8n error: lead flow (tally -> hubspot) failed at hubspot contact: Authorization failed - please check your credentials`
- 11:32: canary submitted (stamp `20261129t060201` utc).
- 11:52: lead-leak `canary: test lead ... didn't reach hubspot within 20 min`.
- n8n won this one, 2 min vs 22. honest caveat: n8n only errored because the canary sent a lead at 11:32.
  n8n can only notice a dead key when a lead comes in, so with real traffic its alert comes with the next real lead.
  the canary makes that happen on a schedule.

### 2026-11-29 · drill 4: n8n writes to a property that doesn't exist
hubspot doesn't let you rename a property's internal name, so the real version of this break is n8n writing to a
wrong or deleted property. done by changing the custom property in n8n's hubspot node from `hs_linkedin_url`
to `linkedin_link` (expression mode, n8n's editor warns but still publishes).
- 12:04 ist: published the change. started lead-leak by hand (mode `canary`).
- 12:05: canary submitted (stamp `20261129t063542` utc = 12:05:42 ist).
- 12:05: n8n's own alert: `failed at hubspot contact: Bad request - please check your parameters`. hubspot rejected the whole contact, not just the field.
- 12:25: lead-leak `canary: test lead ... didn't reach hubspot within 20 min`.
- n8n won again, 1 min vs 21, same caveat as drill 2: n8n only fires when a lead comes in.

### 2026-11-29 · drill 5: owner deactivated
setup: a second hubspot user (free portal allows 2) set as contact owner in n8n.
- 12:30 ist: deactivated that user in hubspot. started lead-leak by hand (mode `canary`).
- hubspot accepted the new contact with the deactivated user as owner. n8n's run was green, no error, no alert.
- 12:32: lead-leak `canary: test lead landed in 1.0 min but its owner is inactive or deleted <record link>`.
- this is the "green execution, lead goes nowhere" case. it also confirmed live that a deactivated owner shows up
  in hubspot's owners api with no active userId, which is how lead-leak spots it.

### 2026-11-29 · drill 3: enrichment returns empty
the enrichment step is a placeholder set node in n8n (no live deepline yet). "working" = it fills
jobtitle + linkedin url with test values; 5 test leads went through it earlier in the day.
side note: the second owner from drill 5 could not be reactivated on the free portal (hubspot wanted a paid seat),
so contact owner in n8n was switched back to the main user first.
- 12:45 ist: cleared both values in the placeholder and published. the run stays green.
- ~12:46 to 12:50: submitted 3 leads through the form, then started lead-leak by hand (mode `daily`, since `2026-11-29 12:45`).
- 12:50: lead-leak `enriched fields filled on 0% of 3 new contacts from 2026-11-29 12:45 onwards, vs 83% the 7 days before. emptiest: jobtitle (3/3 blank)`
  plus heartbeat `3 in / 3 landed · fill 0% of 3 (7d 83%)`.
- n8n's own alert: none. blank fields aren't an error to n8n.
- honest caveat: the 5 min includes me filling the form 3 times. check 3 needs at least 3 new leads before it
  judges (min_sample), and on the schedule it runs once a day. a low-volume client could wait a day or more.

### 2026-11-29 · drill 6: form stops requiring email
- 16:30 ist: turned "required" off on the email question in tally and published.
- 16:31: submitted the real form with name + company only.
- ~16:31: n8n's own alert: `failed at hubspot contact: Invalid identifier: "" is not allowed`. hubspot won't create a contact without an email.
- 16:31 to 16:33: started lead-leak by hand (mode `daily`, since `2026-11-29 16:30`).
- 16:33: lead-leak `1 form submissions from 2026-11-29 16:30 onwards had no email, so they can't be matched or routed <tally submissions link>`
  plus heartbeat `1 in / 0 landed`.
- both caught it. n8n first, because the lead itself made the step fail.

### 2026-11-29 · drill 7: same lead submitted twice
not a break. this checks lead-leak doesn't cry wolf.
- 16:36 ist: submitted the form twice with the same name, email and company. hubspot kept one contact.
- started lead-leak by hand (mode `daily`, since `2026-11-29 16:36`, after drill 6's lead).
- 16:38: lead-leak `ok · 1 in / 1 landed · fill 100% of 1 (7d 56%)`. no problem alert.
  "1 in" counts unique emails, so the two submissions count as one lead.
- n8n's own alert: none. hubspot updated the existing contact.
