"""a tiny fake http session so tests never touch the network or need keys."""
import json


class FakeResponse:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.content = self.text.encode()

    def json(self):
        return json.loads(self.text)


class FakeSession:
    """routes: list of (method, url_substring, handler). handler(kwargs) -> (status, body) or a body.

    first matching route wins. every call is recorded in .calls.
    """

    def __init__(self, routes):
        self.routes = routes
        self.calls = []
        self.headers = {}

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        for m, part, handler in self.routes:
            if m == method and part in url:
                result = handler(dict(kwargs, url=url)) if callable(handler) else handler
                if isinstance(result, tuple):
                    return FakeResponse(*result)
                return FakeResponse(200, result)
        return FakeResponse(404, {"message": f"no fake route for {method} {url}"})


def _ms(value):
    import datetime as dt
    return int(dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)


def fake_hubspot(contacts, owners=None):
    """a fake hubspot portal.

    contacts: [{"id", "email", "createdate", "lastmodifieddate", "hubspot_owner_id", ...}]
    owners: {owner_id: {"userId": .., "archived": ..}}. ids not listed -> 404.
    answers contact search (email IN, createdate range), owner lookups and archive.
    """
    owners = owners or {}

    def search(kw):
        filters = kw["json"]["filterGroups"][0]["filters"]
        rows = contacts
        for f in filters:
            prop, op = f["propertyName"], f["operator"]
            if op == "IN":
                rows = [c for c in rows if (c.get(prop) or "").lower() in f["values"]]
            elif op == "EQ":
                rows = [c for c in rows if (c.get(prop) or "").lower() == f["value"].lower()]
            elif op == "GTE":
                rows = [c for c in rows if _ms(c[prop]) >= int(f["value"])]
            elif op == "LT":
                rows = [c for c in rows if _ms(c[prop]) < int(f["value"])]
        props = kw["json"]["properties"]
        return {"results": [{"id": c["id"], "properties": {p: c.get(p) for p in props}} for c in rows]}

    def owner(kw):
        owner_id = kw["url"].rstrip("/").split("/")[-1]
        o = owners.get(owner_id)
        if o is None:
            return (404, {"message": "not found"})
        archived = kw.get("params", {}).get("archived") == "true"
        if bool(o.get("archived")) != archived:
            return (404, {"message": "not found"})
        return dict(o, id=owner_id)

    def archive(kw):
        contact_id = kw["url"].rstrip("/").split("/")[-1]
        contacts[:] = [c for c in contacts if c["id"] != contact_id]
        return (204, "")

    return FakeSession([
        ("POST", "/contacts/search", search),
        ("GET", "/crm/v3/owners/", owner),
        ("DELETE", "/crm/v3/objects/contacts/", archive),
    ])


def fake_tally(submissions):
    """submissions: [{"id", "submittedAt", "email" (or None)}] -> one tally api page."""
    page = {
        "page": 1, "limit": 100, "hasMore": False,
        "questions": [{"id": "q_email", "type": "INPUT_EMAIL", "title": "Email"}],
        "submissions": [
            {"id": s["id"], "isCompleted": True, "submittedAt": s["submittedAt"],
             "responses": ([{"questionId": "q_email", "answer": s["email"]}] if s.get("email") else [])}
            for s in submissions
        ],
    }
    return FakeSession([("GET", "/submissions", page), ("DELETE", "/submissions/", (204, ""))])
