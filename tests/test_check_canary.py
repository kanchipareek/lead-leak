import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import lead_leak as ll  # noqa: E402
from fakes import fake_hubspot, fake_tally  # noqa: E402

CFG = {
    "hubspot": {"portal_id": "42", "owner_property": "hubspot_owner_id"},
    "tally": {"form_id": "f1", "form_url": "https://tally.so/r/f1", "email_field_label": "Email"},
    "canary": {"email_domain": "x.com", "timeout_min": 20, "poll_sec": 60},
}
NOW = dt.datetime(2026, 11, 28, 8, 17, 5, tzinfo=dt.timezone.utc)
EMAIL = "leadleak+canary-20261128t081705@x.com"
ACTIVE = {"o1": {"userId": 1, "archived": False}}


class Clock:
    """fake time: sleep() moves the clock, nothing actually waits."""
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def run(lands_after_min=None, owner="o1", owners=ACTIVE, submit_error=None):
    contacts = []
    clock = Clock()
    hs_session = fake_hubspot(contacts, owners)
    tally_session = fake_tally([{"id": "sub9", "email": EMAIL, "submittedAt": "2026-11-28T08:17:10Z"}])

    def submit(cfg, email):
        assert email == EMAIL
        if submit_error:
            raise submit_error

    def sleep(s):
        clock.sleep(s)
        if lands_after_min is not None and clock.t >= lands_after_min * 60 and not contacts:
            contacts.append({"id": "77", "email": EMAIL, "hubspot_owner_id": owner,
                             "createdate": "2026-11-28T08:20:00Z", "lastmodifieddate": "2026-11-28T08:20:00Z"})

    alerts, summary = ll.check_canary(ll.HubSpot("t", hs_session), ll.Tally("k", tally_session),
                                      CFG, NOW, submit=submit, sleep=sleep, clock=clock)
    return alerts, summary, contacts, hs_session, tally_session


def test_canary_email_marker():
    assert ll.canary_email(NOW, "x.com") == EMAIL
    assert ll.is_canary(EMAIL)


def test_lands_with_owner_ok_and_cleans_up():
    alerts, summary, contacts, hs_s, tally_s = run(lands_after_min=3)
    assert alerts == []
    assert summary == {"canary": "OK", "minutes": 3.0}
    assert contacts == []  # archived
    assert any(m == "DELETE" and "/submissions/sub9" in u for m, u, _ in tally_s.calls)


def test_never_lands():
    alerts, summary, *_ = run(lands_after_min=None)
    assert summary["canary"] == "MISSING"
    assert alerts == [f"lead-leak canary: test lead {EMAIL} didn't reach hubspot within 20 min. "
                      "form -> n8n -> hubspot is broken somewhere"]


def test_lands_too_late_counts_as_missing():
    alerts, summary, *_ = run(lands_after_min=25)
    assert summary["canary"] == "MISSING"


def test_no_owner():
    alerts, summary, *_ = run(lands_after_min=2, owner=None)
    assert summary["canary"] == "NO_OWNER"
    assert alerts == ["lead-leak canary: test lead landed in 2.0 min but has no owner "
                      "https://app.hubspot.com/contacts/42/record/0-1/77"]


def test_inactive_owner():
    owners = {"o1": {"userId": None, "userIdIncludingInactive": 1, "archived": False}}
    alerts, summary, *_ = run(lands_after_min=2, owners=owners)
    assert summary["canary"] == "OWNER_INACTIVE"
    assert "owner is inactive or deleted" in alerts[0]


def test_submit_failure_is_an_alert_and_redacted(monkeypatch):
    monkeypatch.setenv("TALLY_API_KEY", "tly-secret-value-123")
    alerts, summary, *_ = run(submit_error=RuntimeError("timeout talking to tly-secret-value-123"))
    assert summary == {"canary": "SUBMIT_FAILED"}
    assert "couldn't submit the test lead" in alerts[0]
    assert "tly-secret-value-123" not in alerts[0]


def test_cleanup_failure_does_not_raise():
    contacts = [{"id": "77", "email": EMAIL, "hubspot_owner_id": "o1",
                 "createdate": "2026-11-28T08:20:00Z", "lastmodifieddate": "2026-11-28T08:20:00Z"}]
    hs = ll.HubSpot("t", fake_hubspot(contacts, ACTIVE))

    class BrokenTally:
        def submissions(self, *a, **k):
            raise ll.ApiError("tally down", 503)

    alerts, summary = ll.check_canary(hs, BrokenTally(), CFG, NOW, submit=lambda c, e: None,
                                      sleep=lambda s: None, clock=lambda: 0.0)
    assert alerts == [] and summary["canary"] == "OK"
