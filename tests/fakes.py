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
                result = handler(kwargs) if callable(handler) else handler
                if isinstance(result, tuple):
                    return FakeResponse(*result)
                return FakeResponse(200, result)
        return FakeResponse(404, {"message": f"no fake route for {method} {url}"})
