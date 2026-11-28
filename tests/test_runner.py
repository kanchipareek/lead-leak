import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import lead_leak as ll  # noqa: E402
from fakes import fake_hubspot, fake_tally  # noqa: E402

CFG = {
    "hubspot": {"portal_id": "42", "owner_property": "hubspot_owner_id", "enriched_fields": ["jobtitle"]},
    "tally": {"form_id": "f1", "form_url": "https://tally.so/r/f1", "email_field_label": "Email"},
    "canary": {"email_domain": "x.com", "timeout_min": 0, "poll_sec": 1},
    "checks": {"daily_hour_utc": 8, "timezone": "UTC", "min_sample": 3, "max_drop_pts": 30, "max_missing": 0},
}


def at(hour):
    return dt.datetime(2026, 11, 28, hour, 17, tzinfo=dt.timezone.utc)


def clients(contacts=None, subs=None):
    return (ll.HubSpot("t", fake_hubspot([] if contacts is None else contacts, {"o1": {"userId": 1, "archived": False}})),
            ll.Tally("k", fake_tally(subs or [])))


def landing_submit(contacts):
    """fake form submit that makes the canary land instantly, like a healthy flow."""
    def submit(cfg, email):
        contacts.append({"id": "c1", "email": email, "hubspot_owner_id": "o1",
                         "createdate": "2026-11-28T08:17:30Z", "lastmodifieddate": "2026-11-28T08:17:30Z"})
    return submit


def test_daily_due_window():
    assert ll.daily_due(at(8), CFG) and ll.daily_due(at(9), CFG)
    assert not ll.daily_due(at(10), CFG) and not ll.daily_due(at(7), CFG)
    assert ll.daily_due(at(0), {"checks": {"daily_hour_utc": 23}})


def test_healthy_off_hours_run_sends_nothing():
    contacts = []
    hs, tally = clients(contacts)
    sent = []
    alerts = ll.run(CFG, hs, tally, at(14), send=sent.append, submit=landing_submit(contacts))
    assert alerts == [] and sent == []


def test_daily_run_sends_heartbeat():
    contacts = []
    hs, tally = clients(contacts)
    sent = []
    ll.run(CFG, hs, tally, at(8), send=sent.append, submit=landing_submit(contacts))
    assert len(sent) == 1
    assert sent[0].startswith("lead-leak ok · canary ok in 0.0 min · 0 in / 0 landed · fill n/a")


def test_broken_flow_alerts_then_heartbeat_counts_problems():
    hs, tally = clients()
    sent = []
    alerts = ll.run(CFG, hs, tally, at(8), send=sent.append, submit=lambda c, e: None)
    assert len(alerts) == 1 and "didn't reach hubspot" in sent[0]
    assert sent[-1].startswith("lead-leak daily: 1 problem(s) above · canary missing")


def test_lead_leak_cant_reach_hubspot_is_an_alert():
    from fakes import FakeSession
    hs = ll.HubSpot("t", FakeSession([("POST", "/contacts/search", (401, {"message": "expired"}))]))
    _, tally = clients(subs=[{"id": "s1", "email": "a@x.com", "submittedAt": "2026-11-27T10:00:00Z"}])
    sent = []
    ll.run(CFG, hs, tally, at(8), mode="daily", send=sent.append)
    assert any(s.startswith("lead-leak itself failed on leads in vs out:") and "401" in s for s in sent)
    assert any(s.startswith("lead-leak itself failed on fill rate:") for s in sent)


def test_mode_canary_skips_daily_even_at_daily_hour():
    contacts = []
    hs, tally = clients(contacts)
    sent = []
    ll.run(CFG, hs, tally, at(8), mode="canary", send=sent.append, submit=landing_submit(contacts))
    assert sent == []


def test_main_exits_2_without_env(monkeypatch, tmp_path, capsys):
    for k in ll.REQUIRED_ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir(tmp_path)
    assert ll.main(["--config", "nope.yaml"]) == 2
    assert "missing env vars: HUBSPOT_TOKEN" in capsys.readouterr().err


def test_daily_hour_is_local_time():
    cfg = {"timezone": "Asia/Kolkata", "daily_hour": 8}
    assert ll.daily_due(dt.datetime(2026, 11, 28, 2, 47, tzinfo=dt.timezone.utc), cfg)      # 08:17 ist
    assert ll.daily_due(dt.datetime(2026, 11, 28, 4, 17, tzinfo=dt.timezone.utc), cfg)      # 09:47 ist
    assert not ll.daily_due(dt.datetime(2026, 11, 28, 4, 47, tzinfo=dt.timezone.utc), cfg)  # 10:17 ist
    assert not ll.daily_due(dt.datetime(2026, 11, 28, 2, 17, tzinfo=dt.timezone.utc), cfg)  # 07:47 ist


def test_client_name_tags_every_message():
    cfg = dict(CFG, client_name="acme")
    hs, tally = clients()
    sent = []
    ll.run(cfg, hs, tally, at(8), send=sent.append, submit=lambda c, e: None)
    assert sent and all(s.startswith("lead-leak [acme]") for s in sent)


def test_top_level_timezone_wins():
    assert ll.client_tz({"timezone": "Asia/Kolkata", "checks": {"timezone": "UTC"}}) == "Asia/Kolkata"
    assert ll.client_tz({"checks": {"timezone": "Europe/Berlin"}}) == "Europe/Berlin"
    assert ll.client_tz({}) == "UTC"


def test_since_window_catches_todays_break():
    # a lead that never landed 30 min ago: invisible to "yesterday", caught with since
    cfg = dict(CFG, timezone="Asia/Kolkata")
    now = dt.datetime(2026, 11, 28, 17, 0, tzinfo=dt.timezone.utc)          # 22:30 ist
    subs = [{"id": "s1", "email": "lost@x.com", "submittedAt": "2026-11-28T16:45:00Z"}]  # 22:15 ist
    hs, tally = clients(subs=subs)
    sent = []
    ll.run(cfg, hs, tally, now, mode="daily", send=sent.append)
    assert not any("never reached" in s for s in sent)
    hs, tally = clients(subs=subs)
    sent = []
    since = ll.parse_since("2026-11-28 22:10", cfg)
    ll.run(cfg, hs, tally, now, mode="daily", send=sent.append, since=since)
    assert any("1 of 1 leads from 2026-11-28 22:10 onwards never reached hubspot: lost@x.com" in s for s in sent)


def test_parse_since_and_labels():
    cfg = {"timezone": "Asia/Kolkata"}
    since = ll.parse_since("2026-11-28 22:10", cfg)
    assert since == dt.datetime(2026, 11, 28, 16, 40, tzinfo=dt.timezone.utc)
    assert ll.window_label(since, since + dt.timedelta(hours=1), cfg) == "2026-11-28 22:10 onwards"
    day_start = ll.parse_since("2026-11-27 00:00", cfg)
    assert ll.window_label(day_start, day_start + dt.timedelta(days=1), cfg) == "2026-11-27"


def test_fill_rate_since_window_uses_7_days_before_as_baseline():
    rows = []
    for i in range(5):  # normal enriched leads, earlier today
        rows.append({"id": f"b{i}", "email": f"b{i}@x.com", "createdate": "2026-11-28T10:00:00Z",
                     "jobtitle": "cto"})
    for i in range(4):  # after the break: blank
        rows.append({"id": f"y{i}", "email": f"y{i}@x.com", "createdate": "2026-11-28T16:50:00Z",
                     "jobtitle": ""})
    cfg = dict(CFG, timezone="Asia/Kolkata")
    hs = ll.HubSpot("t", fake_hubspot(rows))
    since = ll.parse_since("2026-11-28 22:10", cfg)
    now = dt.datetime(2026, 11, 28, 17, 0, tzinfo=dt.timezone.utc)
    alerts, summary = ll.check_fill_rate(hs, cfg, now, (since, now))
    assert summary == {"fill": 0.0, "baseline": 100.0, "n": 4}
    assert "filled on 0% of 4 new contacts from 2026-11-28 22:10 onwards, vs 100% the 7 days before" in alerts[0]
