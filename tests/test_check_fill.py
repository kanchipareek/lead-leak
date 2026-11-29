import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import lead_leak as ll  # noqa: E402
from fakes import fake_hubspot  # noqa: E402

CFG = {
    "hubspot": {"portal_id": "42", "enriched_fields": ["jobtitle", "company"]},
    "tally": {"form_id": "f1", "email_field_label": "Email"},
    "checks": {"min_sample": 3, "max_drop_pts": 30, "timezone": "UTC"},
}
NOW = dt.datetime(2026, 11, 28, 8, 17, tzinfo=dt.timezone.utc)
YDAY = "2026-11-27T10:00:00Z"


def contacts(n, created, filled, start_id=0, email="lead{}@x.com"):
    """n contacts created at `created`; the first `filled` have both fields, the rest have blank jobtitle."""
    out = []
    for i in range(n):
        cid = start_id + i
        out.append({"id": str(cid), "email": email.format(cid), "createdate": created,
                    "jobtitle": "cto" if i < filled else "", "company": "acme"})
    return out


def baseline(n=20, filled=19):
    # spread over the 7 days before yesterday
    out = []
    for i in range(n):
        day = 20 + (i % 7)
        out += contacts(1, f"2026-11-{day:02d}T12:00:00Z", 1 if i < filled else 0, start_id=1000 + i)
    return out


def run(rows, cfg=CFG):
    return ll.check_fill_rate(ll.HubSpot("t", fake_hubspot(rows)), cfg, NOW)


def test_normal_day_no_alert():
    alerts, summary = run(baseline() + contacts(10, YDAY, 9))
    assert alerts == []
    assert summary == {"fill": 90.0, "baseline": 95.0, "n": 10}


def test_big_drop_alerts_with_worst_field_and_link():
    alerts, summary = run(baseline() + contacts(10, YDAY, 1))
    assert len(alerts) == 1
    a = alerts[0]
    assert "filled on 10% of 10 new contacts from 2026-11-27, vs 95% the 7 days before" in a
    assert "emptiest: jobtitle (9/10 blank)" in a
    assert "https://app.hubspot.com/contacts/42/record/0-1/1" in a
    assert summary["fill"] == 10.0


def test_small_sample_is_skipped():
    alerts, summary = run(baseline() + contacts(2, YDAY, 0))
    assert alerts == [] and summary["n"] == 2


def test_no_baseline_yet_no_drop_alert():
    alerts, _ = run(contacts(5, YDAY, 1))
    assert alerts == []


def test_canaries_are_excluded():
    canaries = contacts(10, YDAY, 0, start_id=500, email="leadleak+canary-{}@x.com")
    alerts, summary = run(baseline() + contacts(5, YDAY, 5) + canaries)
    assert alerts == [] and summary["n"] == 5


def test_field_blank_everywhere_means_property_gone():
    rows = [dict(c, company="") for c in baseline() + contacts(5, YDAY, 5)]
    alerts, _ = run(rows)
    assert len(alerts) == 1
    assert "company blank on all 5 new contacts from 2026-11-27 and the 7 days before" in alerts[0]


def test_today_does_not_count_as_yesterday():
    today = contacts(10, "2026-11-28T07:00:00Z", 0, start_id=700)
    alerts, summary = run(baseline() + contacts(5, YDAY, 5) + today)
    assert alerts == [] and summary["n"] == 5


def test_only_form_leads_count_by_default():
    from fakes import fake_tally
    # 4 form leads, all enriched. plus hubspot sample contacts with blank fields, not from the form
    form = contacts(4, YDAY, 4)
    samples = [{"id": "s1", "email": "bh@hubspot.com", "createdate": YDAY, "jobtitle": "", "company": ""},
               {"id": "s2", "email": "emailmaria@hubspot.com", "createdate": YDAY, "jobtitle": "", "company": ""}]
    subs = [{"id": f"t{i}", "email": c["email"], "submittedAt": YDAY} for i, c in enumerate(form)]
    hs = ll.HubSpot("t", fake_hubspot(baseline() + form + samples))
    tally = ll.Tally("k", fake_tally(subs))
    alerts, summary = ll.check_fill_rate(hs, CFG, NOW, tally=tally)
    assert summary["n"] == 4 and summary["fill"] == 100.0
    assert alerts == []

    cfg_all = dict(CFG, checks=dict(CFG["checks"], fill_scope="all"))
    hs = ll.HubSpot("t", fake_hubspot(baseline() + form + samples))
    _, summary = ll.check_fill_rate(hs, cfg_all, NOW, tally=ll.Tally("k", fake_tally(subs)))
    assert summary["n"] == 6
