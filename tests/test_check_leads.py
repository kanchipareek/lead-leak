import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import lead_leak as ll  # noqa: E402
from fakes import fake_hubspot, fake_tally  # noqa: E402

CFG = {
    "hubspot": {"portal_id": "42", "owner_property": "hubspot_owner_id"},
    "tally": {"form_id": "f1", "email_field_label": "Email"},
    "checks": {"max_missing": 0},
}
SINCE = dt.datetime(2026, 11, 27, tzinfo=dt.timezone.utc)
UNTIL = dt.datetime(2026, 11, 28, tzinfo=dt.timezone.utc)
ACTIVE = {"o1": {"userId": 1, "archived": False}}


def contact(cid, email, owner="o1", modified="2026-11-27T10:05:00Z"):
    return {"id": cid, "email": email, "hubspot_owner_id": owner,
            "createdate": "2026-11-27T10:05:00Z", "lastmodifieddate": modified}


def sub(sid, email, at="2026-11-27T10:00:00Z"):
    return {"id": sid, "email": email, "submittedAt": at}


def run(subs, contacts, owners=ACTIVE):
    hs = ll.HubSpot("t", fake_hubspot(contacts, owners))
    tally = ll.Tally("k", fake_tally(subs))
    return ll.check_leads_in_vs_out(hs, tally, CFG, SINCE, UNTIL)


def test_all_landed_no_alert():
    alerts, summary = run([sub("s1", "a@x.com"), sub("s2", "b@x.com")],
                          [contact("1", "a@x.com"), contact("2", "b@x.com")])
    assert alerts == []
    assert summary == {"in": 2, "landed": 2}


def test_lead_never_landed():
    alerts, summary = run([sub("s1", "a@x.com"), sub("s2", "lost@x.com")], [contact("1", "a@x.com")])
    assert len(alerts) == 1
    assert "1 of 2 leads from 2026-11-27 never reached hubspot: lost@x.com" in alerts[0]
    assert summary["landed"] == 1


def test_old_contact_not_touched_counts_as_missing():
    # returning lead submits again while n8n is down: contact exists but nothing updated it
    alerts, _ = run([sub("s1", "back@x.com")], [contact("1", "back@x.com", modified="2026-10-01T00:00:00Z")])
    assert "never reached hubspot: back@x.com" in alerts[0]


def test_no_owner():
    alerts, summary = run([sub("s1", "a@x.com")], [contact("7", "a@x.com", owner=None)])
    assert alerts == ["lead-leak: 1 leads from 2026-11-27 have no owner: "
                      "https://app.hubspot.com/contacts/42/record/0-1/7"]
    assert summary["landed"] == 0


def test_deactivated_owner():
    owners = {"o2": {"userId": None, "userIdIncludingInactive": 5, "archived": False}}
    alerts, _ = run([sub("s1", "a@x.com")], [contact("7", "a@x.com", owner="o2")], owners)
    assert "owned by an inactive or deleted user" in alerts[0]


def test_deleted_owner():
    alerts, _ = run([sub("s1", "a@x.com")], [contact("7", "a@x.com", owner="gone")])
    assert "owned by an inactive or deleted user" in alerts[0]


def test_submission_without_email():
    alerts, summary = run([sub("s1", None)], [])
    assert len(alerts) == 1 and "1 form submissions from 2026-11-27 had no email" in alerts[0]
    assert summary == {"in": 1, "landed": 0}


def test_duplicate_submission_is_not_a_gap():
    alerts, summary = run([sub("s1", "a@x.com", "2026-11-27T10:00:00Z"),
                           sub("s2", "A@x.com", "2026-11-27T10:01:00Z")],
                          [contact("1", "a@x.com")])
    assert alerts == []
    assert summary == {"in": 1, "landed": 1}


def test_canary_is_ignored():
    alerts, summary = run([sub("s1", "leadleak+canary-20261127T1000@x.com")], [])
    assert alerts == [] and summary == {"in": 0, "landed": 0}


def test_max_missing_threshold():
    cfg = dict(CFG, checks={"max_missing": 1})
    hs = ll.HubSpot("t", fake_hubspot([], ACTIVE))
    tally = ll.Tally("k", fake_tally([sub("s1", "lost@x.com")]))
    alerts, _ = ll.check_leads_in_vs_out(hs, tally, cfg, SINCE, UNTIL)
    assert alerts == []


def test_day_window_in_local_timezone():
    now = dt.datetime(2026, 11, 28, 3, 0, tzinfo=dt.timezone.utc)  # 08:30 in kolkata
    start, end = ll.day_window(now, "Asia/Kolkata")
    assert start == dt.datetime(2026, 11, 26, 18, 30, tzinfo=dt.timezone.utc)
    assert end == dt.datetime(2026, 11, 27, 18, 30, tzinfo=dt.timezone.utc)


def test_day_label_uses_local_timezone():
    cfg = dict(CFG, checks={"max_missing": 0, "timezone": "Asia/Kolkata"})
    since = dt.datetime(2026, 11, 26, 18, 30, tzinfo=dt.timezone.utc)
    until = dt.datetime(2026, 11, 27, 18, 30, tzinfo=dt.timezone.utc)
    hs = ll.HubSpot("t", fake_hubspot([], ACTIVE))
    tally = ll.Tally("k", fake_tally([sub("s1", "lost@x.com", "2026-11-27T05:00:00Z")]))
    alerts, _ = ll.check_leads_in_vs_out(hs, tally, cfg, since, until)
    assert "from 2026-11-27" in alerts[0]
