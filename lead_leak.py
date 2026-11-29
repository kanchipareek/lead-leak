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


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def mask_emails(text):
    """lead emails never go in logs (github action logs are public on public repos).
    canary emails stay readable, they're ours."""
    return EMAIL_RE.sub(lambda m: m.group(0) if m.group(0).lower().startswith("leadleak+canary-")
                        else "[email]", text)


def log(msg):
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(mask_emails(redact(f"{stamp} {msg}")), flush=True)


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
    log("alert sent")  # the text can hold lead emails and record links, so it only goes to telegram


# ---------------------------------------------------------------- shared bits

CANARY_PREFIX = "leadleak+canary-"


def is_canary(email):
    return bool(email) and email.lower().startswith(CANARY_PREFIX)


def day_window(now, tz_name="UTC", days_back=1):
    """[start, end) of the calendar day `days_back` days before `now`, in tz, returned in utc."""
    from zoneinfo import ZoneInfo
    local = now.astimezone(ZoneInfo(tz_name))
    end = local.replace(hour=0, minute=0, second=0, microsecond=0) - dt.timedelta(days=days_back - 1)
    start = end - dt.timedelta(days=1)
    return start.astimezone(dt.timezone.utc), end.astimezone(dt.timezone.utc)


def client_tz(cfg):
    """top-level `timezone` (per client). falls back to the old checks.timezone, then utc."""
    return cfg.get("timezone") or cfg.get("checks", {}).get("timezone") or "UTC"


def local_day(when, cfg):
    from zoneinfo import ZoneInfo
    return when.astimezone(ZoneInfo(client_tz(cfg))).strftime("%Y-%m-%d")


def window_label(start, end, cfg):
    """'2026-11-27' for a whole local day, '2026-11-28 22:10 onwards' for a drill window."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(client_tz(cfg))
    s = start.astimezone(tz)
    if end - start == dt.timedelta(days=1) and (s.hour, s.minute) == (0, 0):
        return s.strftime("%Y-%m-%d")
    return s.strftime("%Y-%m-%d %H:%M") + " onwards"


def parse_since(text, cfg):
    """'2026-11-28 22:10' in the client's timezone -> utc datetime."""
    from zoneinfo import ZoneInfo
    local = dt.datetime.strptime(text.strip(), "%Y-%m-%d %H:%M")
    return local.replace(tzinfo=ZoneInfo(client_tz(cfg))).astimezone(dt.timezone.utc)


def sample(items, n=3):
    items = list(items)
    more = f" (+{len(items) - n} more)" if len(items) > n else ""
    return ", ".join(items[:n]) + more


# ---------------------------------------------------------------- check 2: leads in vs out

def check_leads_in_vs_out(hs, tally, cfg, since, until):
    """yesterday's form submissions vs what actually landed in hubspot.

    a submission counts as landed when a contact with that email exists, was modified
    at or after the submission (so an old contact doesn't hide a dead flow), and has
    an active owner. matched by email, so a duplicate submission is not a gap.
    returns (alerts, summary).
    """
    owner_prop = cfg["hubspot"].get("owner_property", "hubspot_owner_id")
    portal = cfg["hubspot"]["portal_id"]
    form_id = cfg["tally"]["form_id"]
    label = cfg["tally"].get("email_field_label", "Email")
    day = window_label(since, until, cfg)
    tally_link = f"https://tally.so/forms/{form_id}/submissions"

    subs = [s for s in tally.submissions(form_id, since, until, label) if not is_canary(s["email"])]
    no_email = [s for s in subs if not s["email"]]

    first_seen = {}
    for s in subs:
        if s["email"]:
            first_seen[s["email"]] = min(s["submitted_at"], first_seen.get(s["email"], s["submitted_at"]))

    found = hs.by_emails(first_seen, [owner_prop, "lastmodifieddate"])
    missing, no_owner, bad_owner, landed = [], [], [], []
    for email, submitted_at in sorted(first_seen.items()):
        contact = found.get(email)
        modified = (contact or {}).get("properties", {}).get("lastmodifieddate")
        if not contact or not modified or parse_time(modified) < submitted_at:
            missing.append(email)
            continue
        url = record_url(portal, contact["id"])
        owner_id = contact["properties"].get(owner_prop)
        if not owner_id:
            no_owner.append(url)
        elif hs.owner_status(owner_id) != "active":
            bad_owner.append(url)
        else:
            landed.append(email)

    alerts = []
    max_missing = cfg.get("checks", {}).get("max_missing", 0)
    if len(missing) > max_missing:
        alerts.append(f"lead-leak: {len(missing)} of {len(first_seen)} leads from {day} never reached "
                      f"hubspot: {sample(missing)} {tally_link}")
    if no_owner:
        alerts.append(f"lead-leak: {len(no_owner)} leads from {day} have no owner: {sample(no_owner)}")
    if bad_owner:
        alerts.append(f"lead-leak: {len(bad_owner)} leads from {day} are owned by an inactive "
                      f"or deleted user: {sample(bad_owner)}")
    if no_email:
        alerts.append(f"lead-leak: {len(no_email)} form submissions from {day} had no email, "
                      f"so they can't be matched or routed {tally_link}")

    summary = {"in": len(first_seen) + len(no_email), "landed": len(landed)}
    return alerts, summary


# ---------------------------------------------------------------- check 3: field fill rate

def is_filled(contact, field):
    value = contact.get("properties", {}).get(field)
    return value is not None and str(value).strip() != ""


def fill_rate(contacts, fields):
    """% of contacts where every field is filled. None if no contacts."""
    if not contacts:
        return None
    full = sum(1 for c in contacts if all(is_filled(c, f) for f in fields))
    return 100.0 * full / len(contacts)


def check_fill_rate(hs, cfg, now, window=None, tally=None):
    """% of yesterday's new contacts with all enriched fields filled, vs the 7 days before.

    with tally given, only contacts whose email came in through the form count, so sample
    contacts and ones reps add by hand don't skew it (checks.fill_scope: all turns that off).
    one hubspot query covers both windows. returns (alerts, summary).
    """
    fields = cfg["hubspot"]["enriched_fields"]
    checks = cfg.get("checks", {})
    min_sample = checks.get("min_sample", 3)
    max_drop = checks.get("max_drop_pts", 30)
    portal = cfg["hubspot"]["portal_id"]

    y_start, y_end = window or day_window(now, client_tz(cfg))
    b_start = y_start - dt.timedelta(days=7)
    rows = [r for r in hs.created_between(b_start, y_end, fields + ["createdate"])
            if not is_canary(r.get("properties", {}).get("email"))]
    if tally is not None and checks.get("fill_scope", "form") == "form":
        tcfg = cfg["tally"]
        form_emails = {x["email"] for x in tally.submissions(
            tcfg["form_id"], b_start, y_end + dt.timedelta(hours=1), tcfg.get("email_field_label", "Email"))
            if x["email"]}
        rows = [r for r in rows if (r.get("properties", {}).get("email") or "").lower() in form_emails]
    yday = [r for r in rows if parse_time(r["properties"]["createdate"]) >= y_start]
    base = [r for r in rows if parse_time(r["properties"]["createdate"]) < y_start]

    y_rate, b_rate = fill_rate(yday, fields), fill_rate(base, fields)
    summary = {"fill": y_rate, "baseline": b_rate, "n": len(yday)}
    if len(yday) < min_sample:
        return [], summary

    blanks = {f: [r for r in yday if not is_filled(r, f)] for f in fields}
    worst = max(fields, key=lambda f: len(blanks[f]))
    example = record_url(portal, blanks[worst][0]["id"]) if blanks[worst] else ""
    day = window_label(y_start, y_end, cfg)

    alerts = []
    if len(base) >= min_sample and b_rate - y_rate >= max_drop:
        alerts.append(f"lead-leak: enriched fields filled on {y_rate:.0f}% of {len(yday)} new contacts "
                      f"from {day}, vs {b_rate:.0f}% the 7 days before. emptiest: {worst} "
                      f"({len(blanks[worst])}/{len(yday)} blank) {example}".rstrip())
    else:
        # no baseline drop, but a field blank on every single contact usually means the
        # property was deleted/renamed or enrichment never worked. baseline can't catch that.
        dead = [f for f in fields if len(blanks[f]) == len(yday)
                and all(not is_filled(r, f) for r in base)]
        if dead:
            alerts.append(f"lead-leak: {', '.join(dead)} blank on all {len(yday)} new contacts from {day} "
                          f"and the 7 days before. enrichment never filled it, or the property was removed/renamed {example}".rstrip())
    return alerts, summary


# ---------------------------------------------------------------- check 1: canary

def canary_email(now, domain):
    return f"{CANARY_PREFIX}{now:%Y%m%dt%H%M%S}@{domain}"


def submit_tally_form(cfg, email):
    """fill and submit the real tally form in headless chromium. raises on failure.

    single-page forms only. fields are found by their label (or placeholder) text.
    """
    from playwright.sync_api import sync_playwright

    tcfg = cfg["tally"]
    values = {tcfg.get("email_field_label", "Email"): email, **tcfg.get("fill", {})}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("LEAD_LEAK_CHROMIUM") or None)
        try:
            page = browser.new_page()
            page.goto(tcfg["form_url"], wait_until="networkidle", timeout=60_000)
            for label, value in values.items():
                field = page.get_by_label(label, exact=False)
                if field.count() == 0:
                    field = page.get_by_placeholder(label, exact=False)
                if field.count() == 0:
                    raise RuntimeError(f"field '{label}' not found on the form")
                field.first.fill(value)
            button = page.get_by_role("button", name=re.compile(tcfg.get("submit_text", "submit"), re.I))
            with page.expect_response(lambda r: r.request.method == "POST", timeout=30_000) as resp:
                button.first.click()
            if resp.value.status >= 400:
                raise RuntimeError(f"form post returned {resp.value.status}")
        finally:
            browser.close()


def check_canary(hs, tally, cfg, now, submit=submit_tally_form, sleep=None, clock=None):
    """submit a marked test lead, wait for it in hubspot, check its owner, clean up.

    returns (alerts, summary). summary["canary"] is OK, MISSING, NO_OWNER, OWNER_INACTIVE or SUBMIT_FAILED.
    """
    import time
    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    ccfg = cfg.get("canary", {})
    owner_prop = cfg["hubspot"].get("owner_property", "hubspot_owner_id")
    portal = cfg["hubspot"]["portal_id"]
    timeout = ccfg.get("timeout_min", 20) * 60
    poll = ccfg.get("poll_sec", 60)
    email = canary_email(now, ccfg["email_domain"])

    log(f"canary: submitting {email}")
    try:
        submit(cfg, email)
    except Exception as e:  # anything: playwright timeout, field missing, tally down
        msg = redact(str(e)).splitlines()[0][:150] if str(e) else e.__class__.__name__
        return ([f"lead-leak canary: couldn't submit the test lead to the form ({msg}) "
                 f"{cfg['tally']['form_url']}"], {"canary": "SUBMIT_FAILED"})

    started = clock()
    contact = None
    while True:
        rows = hs.search([{"propertyName": "email", "operator": "EQ", "value": email}], ["email", owner_prop])
        if rows:
            contact = rows[0]
            break
        if clock() - started >= timeout:
            break
        sleep(poll)
    minutes = round((clock() - started) / 60, 1)

    if contact is None:
        verdict = "MISSING"
        alerts = [f"lead-leak canary: test lead {email} didn't reach hubspot within "
                  f"{timeout // 60} min. form -> n8n -> hubspot is broken somewhere"]
    else:
        url = record_url(portal, contact["id"])
        owner_id = contact.get("properties", {}).get(owner_prop)
        if not owner_id:
            verdict, alerts = "NO_OWNER", [f"lead-leak canary: test lead landed in {minutes} min "
                                           f"but has no owner {url}"]
        elif hs.owner_status(owner_id) != "active":
            verdict, alerts = "OWNER_INACTIVE", [f"lead-leak canary: test lead landed in {minutes} min "
                                                 f"but its owner is inactive or deleted {url}"]
        else:
            verdict, alerts = "OK", []
    log(f"canary: {verdict} after {minutes} min")

    cleanup_canary(hs, tally, cfg, email, contact, now)
    return alerts, {"canary": verdict, "minutes": minutes}


def cleanup_canary(hs, tally, cfg, email, contact, now):
    """best effort. a failed cleanup is logged, never alerted: the canary is excluded from checks anyway."""
    try:
        if contact:
            hs.archive(contact["id"])
        form_id = cfg["tally"]["form_id"]
        label = cfg["tally"].get("email_field_label", "Email")
        until = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=1)
        for s in tally.submissions(form_id, now - dt.timedelta(minutes=5), until, label):
            if s["email"] == email.lower():
                tally.delete(form_id, s["id"])
    except Exception as e:
        log(f"canary cleanup failed (harmless, delete it by hand): {e}")


# ---------------------------------------------------------------- runner

REQUIRED_ENV = ("HUBSPOT_TOKEN", "TALLY_API_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")


def daily_due(now, cfg):
    """true for the one run (on a 2h cron) that lands in [daily_hour, +2h) in the client's timezone."""
    from zoneinfo import ZoneInfo
    if "daily_hour" in cfg:
        local = now.astimezone(ZoneInfo(client_tz(cfg)))
        return ((local.hour + local.minute / 60) - cfg["daily_hour"]) % 24 < 2
    hour = cfg.get("checks", {}).get("daily_hour_utc", 8)  # old config style
    return (now.hour - hour) % 24 < 2


def guarded(name, fn, alerts):
    """run one check. if lead-leak itself can't reach an api, that's an alert too, not silence."""
    try:
        new_alerts, summary = fn()
        alerts.extend(new_alerts)
        return summary
    except Exception as e:
        msg = redact(str(e)).splitlines()[0][:200] if str(e) else e.__class__.__name__
        alerts.append(f"lead-leak itself failed on {name}: {msg}")
        log(f"{name} crashed: {msg}")
        return None


def heartbeat(alerts, canary, leads, fill):
    """the daily line. if this stops arriving, lead-leak itself is dead."""
    parts = ["lead-leak ok" if not alerts else f"lead-leak daily: {len(alerts)} problem(s) above"]
    if canary:
        parts.append(f"canary {canary['canary'].lower()}"
                     + (f" in {canary['minutes']} min" if canary.get("minutes") is not None
                        and canary["canary"] == "OK" else ""))
    if leads:
        parts.append(f"{leads['in']} in / {leads['landed']} landed")
    if fill:
        if fill["fill"] is None:
            parts.append("fill n/a (no new contacts)")
        else:
            base = f"{fill['baseline']:.0f}%" if fill["baseline"] is not None else "n/a"
            parts.append(f"fill {fill['fill']:.0f}% of {fill['n']} (7d {base})")
    return " · ".join(parts)


def run(cfg, hs, tally, now, mode="auto", send=send_alert, submit=submit_tally_form, since=None):
    """mode: auto (canary always, daily checks once a day), canary, daily, all.
    returns the list of alerts that were sent (heartbeat not included)."""
    alerts = []
    canary = leads = fill = None
    if mode in ("auto", "canary", "all"):
        canary = guarded("canary", lambda: check_canary(hs, tally, cfg, now, submit=submit), alerts)
    daily = mode in ("daily", "all") or (mode == "auto" and daily_due(now, cfg))
    if daily:
        # normally "yesterday". with since (drills), "everything from since until now"
        start, end = (since, now) if since else day_window(now, client_tz(cfg))
        leads = guarded("leads in vs out", lambda: check_leads_in_vs_out(hs, tally, cfg, start, end), alerts)
        fill = guarded("fill rate", lambda: check_fill_rate(hs, cfg, now, (start, end), tally), alerts)
    tag = f"lead-leak [{cfg['client_name']}]" if cfg.get("client_name") else "lead-leak"
    for a in alerts:
        send(a.replace("lead-leak", tag, 1))
    if daily:
        send(heartbeat(alerts, canary, leads, fill).replace("lead-leak", tag, 1))
    if not alerts:
        log("all good")
    return alerts


def main(argv=None):
    import argparse
    import sys

    import yaml

    ap = argparse.ArgumentParser(description="checks that your leads actually landed in hubspot")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--mode", default="auto", choices=["auto", "canary", "daily", "all"])
    ap.add_argument("--dry-run", action="store_true", help="print alerts instead of sending them")
    ap.add_argument("--since", default="", help="drills: check from this local time, e.g. '2026-11-28 22:10'")
    args = ap.parse_args(argv)

    if os.path.exists(".env"):  # tiny .env loader, no extra dependency
        for line in open(".env"):
            line = line.split("#", 1)[0].strip()
            if "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

    needed = REQUIRED_ENV[:2] if args.dry_run else REQUIRED_ENV
    missing = [k for k in needed if not os.environ.get(k)]
    if missing:
        print(f"missing env vars: {', '.join(missing)} (see .env.example)", file=sys.stderr)
        return 2
    with open(args.config) as f:
        cfg = yaml.safe_load(f)

    hs = HubSpot(os.environ["HUBSPOT_TOKEN"])
    tally = Tally(os.environ["TALLY_API_KEY"])

    def send(text):
        send_alert(text, dry_run=args.dry_run)

    try:
        since = parse_since(args.since, cfg) if args.since else None
        if since:
            log(f"drill window: since {args.since} ({client_tz(cfg)})")
        alerts = run(cfg, hs, tally, dt.datetime.now(dt.timezone.utc), args.mode, send, since=since)
    except ApiError as e:  # telegram itself failed: fail the action so github emails you
        log(f"could not send alert: {e}")
        return 1
    # a red run on github is a second, free alert channel (github emails on failed scheduled runs)
    return 1 if alerts else 0


if __name__ == "__main__":
    raise SystemExit(main())
