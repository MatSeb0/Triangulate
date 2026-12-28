"""FakeTransport: the network double that tests install with net.install_transport.

How a test uses it: build t = FakeTransport(self.env), script it, then net.install_transport(t);
OfflineCase removes it at tear-down.

- Names: every host resolves to FAKE_V4 unless scripted. t.answer(host, *answers) scripts the answers
  given in turn (the last one repeats); an answer is a list of addresses or a failure kind such as "dns".
  FAKE_V4 and FAKE_V6 are addresses that urls.is_global_ip accepts and that nothing ever contacts; the
  PRIVATE addresses (loopback, private, link-local, mapped, compatible, NAT64, 6to4, Teredo, shared,
  multicast, reserved, broadcast, unspecified, documentation and benchmark ranges, in both IP versions
  where they exist) serve the refusal tests.
- Routes: t.add(url, status=, headers=, body=, delay=, error=) answers a URL as the transport sees it
  (scheme://host[:port]target); several calls for one URL are served in turn, the last one repeating.
  t.redirect(url, location, status=302) adds a redirect. An unrouted URL answers 404 with an empty body.
- t.refuse(ip, kind) makes every request to one address fail with that kind.
- Delays move the FakeEnv clock; a delay at or past the request's timeout raises TransportError("timeout").
  error="connect" (or another kind) raises that failure after the delay.
- A body longer than max_bytes comes back cut, with truncated True.
- Records: t.lookups (host per resolve call) and t.requests (one dict per send: scheme, host, ip, port,
  target, headers, timeout, max_bytes, url, and body, None for a GET).
"""

from __future__ import annotations

import net

FAKE_V4 = "11.11.11.11"
FAKE_V6 = "2a0b:1000::1"

# Addresses that net must refuse, by class.
PRIVATE = {
    "loopback": "127.0.0.1",
    "private": "10.1.2.3",
    "link-local": "169.254.169.254",
    "mapped-loopback": "::ffff:127.0.0.1",
    "loopback-v6": "::1",
    "link-local-v6": "fe80::1",
    "unique-local-v6": "fd00::5",
    "shared": "100.64.0.1",
    "documentation": "192.0.2.10",
    "documentation-v6": "2001:db8::7",
    "unspecified": "0.0.0.0",
    "unspecified-v6": "::",
    "multicast": "224.0.0.1",
    "multicast-v6": "ff02::1",
    "reserved": "240.0.0.1",
    "broadcast": "255.255.255.255",
    "benchmark": "198.18.0.1",
    "site-local-v6": "fec0::1",
    "mapped-private": "::ffff:10.1.2.3",
    "compatible-private": "::a01:203",
    "nat64-private": "64:ff9b::a01:203",
    "6to4": "2002:b0b:b0b::1",
    "teredo": "2001:0:4136:e378:8000:63bf:3fff:fdd2",
    "link-local-zone": "fe80::1%eth0",
}

DEFAULT_PORTS = {"http": 80, "https": 443}


class FakeTransport:
    """Scripted names and routes; records every lookup and every request. Never touches a socket."""

    def __init__(self, env=None, *, addresses: tuple = (FAKE_V4,)) -> None:
        self.env = env
        self.addresses = list(addresses)
        self.names: dict[str, list] = {}
        self.routes: dict[str, list[dict]] = {}
        self.refused: dict[str, str] = {}
        self.lookups: list[str] = []
        self.requests: list[dict] = []

    # scripting
    def answer(self, host: str, *answers) -> None:
        """Answers for a host, given in turn; the last repeats. Each is a list of addresses or a kind."""
        self.names[host] = list(answers)

    def add(self, url: str, *, status: int = 200, headers=(), body: bytes = b"", delay: float = 0.0,
            error: str | None = None) -> None:
        self.routes.setdefault(url, []).append({"status": status, "headers": list(headers), "body": body,
                                                "delay": delay, "error": error})

    def redirect(self, url: str, location: str, status: int = 302) -> None:
        self.add(url, status=status, headers=[("Location", location)])

    def refuse(self, ip: str, kind: str = "connect") -> None:
        """Every request sent to this address fails with the kind (after it is recorded)."""
        self.refused[ip] = kind

    # the Transport protocol
    def resolve(self, host: str) -> list[str]:
        self.lookups.append(host)
        answers = self.names.get(host)
        if answers is None:
            return list(self.addresses)
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, str):
            raise net.TransportError(answer)
        return list(answer)

    def send(self, *, scheme: str, host: str, ip: str, port: int, target: str, headers, timeout: float,
             max_bytes: int, body: bytes | None = None) -> net.RawResponse:
        shown = "[" + host + "]" if ":" in host else host
        url = scheme + "://" + shown + ("" if port == DEFAULT_PORTS[scheme] else ":" + str(port)) + target
        self.requests.append({"scheme": scheme, "host": host, "ip": ip, "port": port, "target": target,
                              "headers": list(headers), "timeout": timeout, "max_bytes": max_bytes, "url": url, "body": body})
        if ip in self.refused:
            raise net.TransportError(self.refused[ip])
        queue = self.routes.get(url)
        if not queue:
            return net.RawResponse(404, [], b"", False)
        route = queue.pop(0) if len(queue) > 1 else queue[0]
        delay = route["delay"]
        if delay:
            if delay >= timeout:
                self._advance(timeout)
                raise net.TransportError("timeout")
            self._advance(delay)
        if route["error"] is not None:
            raise net.TransportError(route["error"])
        body = route["body"]
        truncated = len(body) > max_bytes
        return net.RawResponse(route["status"], list(route["headers"]), body[:max_bytes], truncated)

    # queries
    def sent(self, path: str | None = None) -> list[dict]:
        """Requests whose target starts with path (all requests when None)."""
        return [r for r in self.requests if path is None or r["target"].startswith(path)]

    def pages(self) -> list[dict]:
        """Requests other than robots files."""
        return [r for r in self.requests if r["target"] != "/robots.txt"]

    @staticmethod
    def header(request: dict, name: str) -> str | None:
        for key, value in request["headers"]:
            if key.lower() == name.lower():
                return value
        return None

    def _advance(self, seconds: float) -> None:
        if self.env is not None:
            self.env.advance(seconds)
