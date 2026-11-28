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
