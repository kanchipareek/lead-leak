# loom demo (~2 min)

the most convincing break for a demo is drill 5: the n8n run is green, n8n says nothing, lead-leak alerts in ~2 min.
it needs a second hubspot user you can deactivate. if you don't have one, use drill 1 (unpublish), which takes ~23 min, so cut the wait.

## before recording

- telegram open on your phone or in telegram desktop, next to the browser
- tabs: n8n lead flow, hubspot users (or n8n for drill 1), github actions → lead-leak
- lead flow published and working

## script

1. **(15s) the problem.** "this is my lead flow: tally form, n8n, hubspot. n8n has an error alert set up.
   but some breaks don't error. watch."
2. **(15s) break it.** deactivate the owner in hubspot (or unpublish the workflow). "i just broke it. n8n doesn't know."
3. **(15s) run lead-leak.** github → run workflow → mode `canary`. say it out loud: "normally this runs on a schedule.
   i'm starting it by hand so you don't have to wait."
4. **(30s) show n8n.** open the n8n executions tab: green run (drill 5) or nothing at all (drill 1). no telegram from n8n.
5. **(20s) the alert.** telegram: `canary: test lead landed but its owner is inactive or deleted <link>`.
   click the link, show the contact in hubspot.
6. **(15s) wrap.** "it checks the result in hubspot, not n8n's status. the full drill, 7 breaks with real numbers,
   is in the readme." fix the break.

be clear on camera that you triggered it by hand. don't let it look like the schedule caught it that fast.
