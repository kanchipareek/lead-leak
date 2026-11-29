import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import lead_leak as ll  # noqa: E402
from fakes import FakeSession  # noqa: E402

FAKE_TG = "1234567890:AAH" + "x" * 32
FAKE_HS = "pat-na1-" + "0123abcd-" * 4


def utc(*args):
    return dt.datetime(*args, tzinfo=dt.timezone.utc)


# ---- redaction

def test_redact_env_values(monkeypatch):
    monkeypatch.setenv("TALLY_API_KEY", "tly-supersecretvalue")
    assert "supersecret" not in ll.redact("key=tly-supersecretvalue in url")


def test_redact_patterns_without_env():
    text = f"POST https://api.telegram.org/bot{FAKE_TG}/sendMessage auth Bearer {FAKE_HS}"
    out = ll.redact(text)
    assert FAKE_TG not in out and FAKE_HS not in out
    assert "[redacted]" in out


def test_api_error_never_contains_telegram_token():
    s = FakeSession([("POST", "sendMessage", (401, {"description": "Unauthorized"}))])
    with pytest.raises(ll.ApiError) as e:
        ll.send_alert("hi", token=FAKE_TG, chat_id="1", session=s)
    assert FAKE_TG not in str(e.value)
    assert e.value.status == 401


def test_log_redacts(capsys, monkeypatch):
    monkeypatch.setenv("HUBSPOT_TOKEN", FAKE_HS)
    ll.log(f"oops {FAKE_HS}")
    assert FAKE_HS not in capsys.readouterr().out


# ---- hubspot

def test_search_follows_paging():
    pages = iter([
        {"results": [{"id": "1"}], "paging": {"next": {"after": "1"}}},
        {"results": [{"id": "2"}]},
    ])
    s = FakeSession([("POST", "/contacts/search", lambda kw: next(pages))])
    rows = ll.HubSpot("t", s).search([], ["email"])
    assert [r["id"] for r in rows] == ["1", "2"]
    assert s.calls[1][2]["json"]["after"] == "1"


def test_by_emails_lowercases_and_maps():
    s = FakeSession([("POST", "/contacts/search", {"results": [
        {"id": "9", "properties": {"email": "Ana@X.com"}}]})])
    found = ll.HubSpot("t", s).by_emails(["ANA@x.com", None], [])
    assert list(found) == ["ana@x.com"]
    assert s.calls[0][2]["json"]["filterGroups"][0]["filters"][0]["values"] == ["ana@x.com"]


@pytest.mark.parametrize("routes,expected", [
    ([("GET", "archived=false", {"id": "5", "userId": 77, "archived": False})], "active"),
    ([("GET", "archived=false", {"id": "5", "userId": None,
                                 "userIdIncludingInactive": 77, "archived": False})], "inactive"),
    ([("GET", "archived=false", (404, {})),
      ("GET", "archived=true", {"id": "5", "userId": 77, "archived": True})], "inactive"),
    ([], "missing"),
])
def test_owner_status(routes, expected):
    # FakeSession matches on url, so put params in the url the way requests would
    class S(FakeSession):
        def request(self, method, url, **kw):
            if kw.get("params"):
                url += "?" + "&".join(f"{k}={v}" for k, v in kw["params"].items())
            return super().request(method, url, **kw)
    assert ll.HubSpot("t", S(routes)).owner_status("5") == expected


def test_owner_status_empty_id():
    assert ll.HubSpot("t", FakeSession([])).owner_status(None) == "missing"


# ---- tally

TALLY_PAGE = {
    "page": 1, "limit": 100, "hasMore": False,
    "questions": [{"id": "q1", "type": "INPUT_EMAIL", "title": "Email"},
                  {"id": "q2", "type": "INPUT_TEXT", "title": "First name"}],
    "submissions": [
        {"id": "s1", "isCompleted": True, "submittedAt": "2026-11-27T10:00:00.000Z",
         "responses": [{"questionId": "q1", "answer": "A@x.com"}, {"questionId": "q2", "answer": "a"}]},
        {"id": "s2", "isCompleted": True, "submittedAt": "2026-11-27T11:00:00.000Z",
         "responses": [{"questionId": "q2", "answer": "no email"}]},
        {"id": "s3", "isCompleted": True, "submittedAt": "2026-11-26T23:59:59.000Z",
         "responses": [{"questionId": "q1", "answer": "old@x.com"}]},
        {"id": "s4", "isCompleted": False, "submittedAt": "2026-11-27T12:00:00.000Z",
         "responses": []},
    ],
}


def test_tally_submissions_filters_window_and_finds_email():
    s = FakeSession([("GET", "/submissions", TALLY_PAGE)])
    subs = ll.Tally("k", s).submissions("f", utc(2026, 11, 27), utc(2026, 11, 28))
    assert [(x["id"], x["email"]) for x in subs] == [("s1", "a@x.com"), ("s2", None)]


def test_tally_pages_until_has_more_false():
    p1 = dict(TALLY_PAGE, hasMore=True)
    pages = iter([p1, TALLY_PAGE])
    s = FakeSession([("GET", "/submissions", lambda kw: next(pages))])
    subs = ll.Tally("k", s).submissions("f", utc(2026, 11, 27), utc(2026, 11, 28))
    assert len(subs) == 4 and len(s.calls) == 2


def test_record_url():
    assert ll.record_url("42", "7") == "https://app.hubspot.com/contacts/42/record/0-1/7"


def test_log_masks_lead_emails_but_not_canary(capsys):
    ll.log("missing: ana@acme.com and leadleak+canary-20261129t040500@example.com")
    out = capsys.readouterr().out
    assert "ana@acme.com" not in out and "[email]" in out
    assert "leadleak+canary-20261129t040500@example.com" in out


def test_sent_alert_text_not_logged(capsys):
    from fakes import FakeSession
    s = FakeSession([("POST", "sendMessage", {"ok": True})])
    ll.send_alert("lost lead ana@acme.com https://app.hubspot.com/x", token=FAKE_TG, chat_id="1", session=s)
    out = capsys.readouterr().out
    assert "ana@acme.com" not in out and "hubspot.com/x" not in out
