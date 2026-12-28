"""SourceCase: the base class of the tests of one connected source, tests/sources/test_source_<name>.py.

A subclass sets ID, the registry ID of the source. self.answer(endpoint, value, ...) scripts the answers of an endpoint
in turn (the last repeats): a value for a JSON body, or bytes; status= and headers= for a refusal. self.ask(query, n=8)
sends one search and returns its ApiResult; self.sent(endpoint) gives the query parameters of the requests, in order.
Every host, name and text in an answer is invented; nothing is ever sent.
"""

from __future__ import annotations

import copy
import json
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import apis
import connect
import datafiles
import net
from support.case import PROGRAM, OfflineCase
from support.fake_transport import FakeTransport


def policy(**changes) -> net.Policy:
    values = dict(user_agent="Research-Tool/2.0.0 (automated reader)", timeout_s=30.0, max_bytes=5_000_000,
                  max_redirects=5, throttle_s=0.0, excluded=frozenset(("archive.today",)),
                  blocklisted=frozenset(("blocked.example.org",)), screen=None)
    return net.Policy(**dict(values, **changes))


def all_on() -> dict:
    """The registry with every source on that has a module, those switched off too."""
    registry = copy.deepcopy(datafiles.load("reach-registry", home=PROGRAM))
    for entry in registry["entries"]:
        if entry["adapter"].startswith(connect.PREFIX):
            entry.update(status="active")
    return registry


class Service(FakeTransport):
    """Answers by path; a path that nobody scripted answers 404."""

    def __init__(self, env) -> None:
        super().__init__(env)
        self.paths: dict = {}

    def send(self, *, scheme, host, ip, port, target, headers, timeout, max_bytes, body=None):
        self.requests.append({"host": host, "target": target, "headers": list(headers), "max_bytes": max_bytes, "body": body})
        path = target.split("?", 1)[0]
        queue = self.paths.get(path) or next((q for p, q in self.paths.items() if p.endswith("/") and path.startswith(p)), None)
        if not queue:
            return net.RawResponse(404, [], b"", False)
        status, extra, body = queue.pop(0) if len(queue) > 1 else queue[0]
        return net.RawResponse(status, list(extra), body[:max_bytes], len(body) > max_bytes)


class SourceCase(OfflineCase):
    CONNECTED = True
    ID = ""

    def setUp(self) -> None:
        super().setUp()
        registry, load = all_on(), datafiles.load
        self.enterContext(mock.patch.object(
            datafiles, "load", lambda name, **where: registry if name == "reach-registry" else load(name, **where)))
        self.source = next(s for s in connect.sources(registry) if s.id == self.ID)
        self.use(self.source)

    def use(self, source: connect.Source, **changes) -> None:
        self.source = source
        self.t = Service(self.env)
        net.install_transport(self.t)
        self.log: list = []
        self.client = net.Client(self.env, policy(**changes), log=self.log.append)
        self.calls = connect.budget(self.env, source, 0)

    def answer(self, endpoint: str, *values, status: int = 200, headers=()) -> None:
        bodies = [value if isinstance(value, bytes) else json.dumps(value).encode("utf-8") for value in values or (b"",)]
        self.t.paths.setdefault(self.source.entry["endpoints"][endpoint], []).extend(
            (status, headers, body) for body in bodies)

    def ask(self, query: str, *, n: int = 8, gate=None) -> apis.ApiResult:
        return connect.search(self.client, self.calls, self.source, query, n=n, gate=gate)

    def sent(self, endpoint: str) -> list[dict]:
        path = self.source.entry["endpoints"][endpoint]
        return [parse_qs(urlsplit(r["target"]).query) for r in self.t.requests if r["target"].startswith(path)]
