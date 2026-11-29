import os

import yaml

WF = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".github/workflows/lead-leak.yml")


def test_workflow_parses_and_uses_secrets_not_literals():
    text = open(WF).read()
    wf = yaml.safe_load(text)
    run_env = wf["jobs"]["check"]["steps"][-1]["env"]
    secrets = {k: v for k, v in run_env.items() if k not in ("MODE", "SINCE")}
    assert all(v.startswith("${{ secrets.") for v in secrets.values())
    assert "${{ inputs.since }}" not in wf["jobs"]["check"]["steps"][-1]["run"]  # via env, not inlined
    assert wf[True]["schedule"][0]["cron"] == "17 */2 * * *"  # yaml reads `on:` as True


def test_daily_mode_comes_from_which_cron_fired():
    wf = yaml.safe_load(open(WF).read())
    crons = [c["cron"] for c in wf[True]["schedule"]]
    mode = wf["jobs"]["check"]["steps"][-1]["env"]["MODE"]
    daily = [c for c in crons if c in mode]
    assert len(daily) == 1 and daily[0] != "17 */2 * * *"
    assert "'all'" in mode and "'canary'" in mode
