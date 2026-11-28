"""lead-leak: checks from outside your lead workflow that leads actually landed in hubspot.

one file on purpose. clients first, then the 3 checks, then the runner.
"""
import datetime as dt
import os
import re

import requests

HUBSPOT_API = "https://api.hubapi.com"
TALLY_API = "https://api.tally.so"
TELEGRAM_API = "https://api.telegram.org"
TIMEOUT = 30

# ---------------------------------------------------------------- secrets

SECRET_ENV_VARS = ("HUBSPOT_TOKEN", "TALLY_API_KEY", "TELEGRAM_BOT_TOKEN")
SECRET_PATTERNS = [
    re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}"),        # telegram bot token
    re.compile(r"pat-[a-z0-9]{2,4}-[0-9a-f-]{20,}"),  # hubspot private app token
    re.compile(r"(?i)bearer\s+[^\s\"']+"),           # any auth header that ends up in text
]


def redact(text):
    """strip anything that looks like a key. used on every log line and error."""
    text = str(text)
    for name in SECRET_ENV_VARS:
        value = os.environ.get(name, "")
        if len(value) >= 6:
            text = text.replace(value, "[redacted]")
    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[redacted]", text)
    return text


def log(msg):
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(redact(f"{stamp} {msg}"), flush=True)


class ApiError(Exception):
    def __init__(self, message, status=None):
        super().__init__(redact(message))
        self.status = status


def call(session, method, url, **kwargs):
    """one http call. errors come back redacted and without the raw url chain."""
    try:
        resp = session.request(method, url, timeout=TIMEOUT, **kwargs)
    except requests.RequestException as e:
        # `from None` so the traceback doesn't print the original exception with the url in it
        raise ApiError(f"{method} {url} failed: {e.__class__.__name__}") from None
    if resp.status_code >= 400:
        raise ApiError(f"{method} {url} -> {resp.status_code} {resp.text[:200]}", resp.status_code)
    return resp.json() if resp.content else {}


def to_ms(when):
    return int(when.timestamp() * 1000)


def parse_time(value):
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


# ---------------------------------------------------------------- hubspot

class HubSpot:
    def __init__(self, token, session=None):
        self.s = session or requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}"})
        self._owners = {}

    def search(self, filters, properties):
        """contacts search, all pages. filters = list of hubspot filter dicts (AND)."""
        body = {"filterGroups": [{"filters": filters}], "properties": properties, "limit": 100}
        out = []
        while True:
            data = call(self.s, "POST", f"{HUBSPOT_API}/crm/v3/objects/contacts/search", json=body)
            out.extend(data.get("results", []))
            after = data.get("paging", {}).get("next", {}).get("after")
            if not after:
                return out
            body["after"] = after

    def by_emails(self, emails, properties):
        """{email: contact} for the emails that exist. lowercase keys."""
        found = {}
        emails = sorted({e.lower() for e in emails if e})
        for i in range(0, len(emails), 100):
            chunk = emails[i:i + 100]
            rows = self.search([{"propertyName": "email", "operator": "IN", "values": chunk}],
                               ["email"] + properties)
            for row in rows:
                email = (row.get("properties", {}).get("email") or "").lower()
                if email:
                    found[email] = row
        return found

    def created_between(self, start, end, properties):
        filters = [
            {"propertyName": "createdate", "operator": "GTE", "value": str(to_ms(start))},
            {"propertyName": "createdate", "operator": "LT", "value": str(to_ms(end))},
        ]
        return self.search(filters, ["email"] + properties)

    def owner_status(self, owner_id):
        """'active', 'inactive' or 'missing'.

        an owner is inactive when it's archived, or when its user is deactivated
        (hubspot then nulls userId but keeps userIdIncludingInactive).
        """
        if not owner_id:
            return "missing"
        if owner_id in self._owners:
            return self._owners[owner_id]
        status = "missing"
        for archived in ("false", "true"):
            try:
                o = call(self.s, "GET", f"{HUBSPOT_API}/crm/v3/owners/{owner_id}",
                         params={"idProperty": "id", "archived": archived})
            except ApiError as e:
                if e.status == 404:
                    continue
                raise
            status = "active" if not o.get("archived") and o.get("userId") else "inactive"
            break
        self._owners[owner_id] = status
        return status

    def archive(self, contact_id):
        call(self.s, "DELETE", f"{HUBSPOT_API}/crm/v3/objects/contacts/{contact_id}")


def record_url(portal_id, contact_id):
    return f"https://app.hubspot.com/contacts/{portal_id}/record/0-1/{contact_id}"


# ---------------------------------------------------------------- tally

class Tally:
    def __init__(self, api_key, session=None):
        self.s = session or requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {api_key}"})

    def submissions(self, form_id, since, until, email_label="email", max_pages=50):
        """completed submissions with since <= submittedAt < until.

        returns [{"id", "submitted_at", "email"}]. email is None if the answer is blank.
        no date filter on the api side (couldn't confirm one exists), so we page and filter here.
        """
        out = []
        for page in range(1, max_pages + 1):
            data = call(self.s, "GET", f"{TALLY_API}/forms/{form_id}/submissions",
                        params={"page": page, "limit": 100, "filter": "completed"})
            email_qids = {
                q["id"] for q in data.get("questions", [])
                if (q.get("title") or "").strip().lower() == email_label.strip().lower()
                or "EMAIL" in (q.get("type") or "")
            }
            for sub in data.get("submissions", []):
                if sub.get("isCompleted") is False:
                    continue
                at = parse_time(sub["submittedAt"])
                if not since <= at < until:
                    continue
                email = None
                for r in sub.get("responses", []):
                    if r.get("questionId") in email_qids:
                        answer = r.get("answer")
                        if isinstance(answer, list):
                            answer = answer[0] if answer else None
                        email = (answer or "").strip().lower() or None
                out.append({"id": sub["id"], "submitted_at": at, "email": email})
            if not data.get("hasMore"):
                break
        return out

    def delete(self, form_id, submission_id):
        call(self.s, "DELETE", f"{TALLY_API}/forms/{form_id}/submissions/{submission_id}")


# ---------------------------------------------------------------- telegram

def send_alert(text, token=None, chat_id=None, session=None, dry_run=False):
    """one plain line to telegram. dry_run just prints it."""
    if dry_run:
        log(f"[dry-run alert] {text}")
        return
    token = token or os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = chat_id or os.environ["TELEGRAM_CHAT_ID"]
    s = session or requests.Session()
    call(s, "POST", f"{TELEGRAM_API}/bot{token}/sendMessage",
         json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True})
    log(f"alert sent: {text}")
