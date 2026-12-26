"""SearXNG on this computer: a program that asks other search engines and returns their results in one form.

It is off unless you set TRIANGULATE_SEARXNG_URL to http://127.0.0.1:<port> in the environment (net.local_port
accepts nothing else). It is then asked like the connected sources (connect), whose results are leads. It has no entry in
reach-registry.json, whose hosts are public names over https. Each engine is one source here, so the records name the engine.

- mwmbl: a small general index. Terms https://developer.mwmbl.org/terms: 1,000 requests a month without an account,
  results under CC BY-NC-SA 4.0, attribution: Mwmbl.
- openaire: publications, theses and datasets of repositories. Terms https://graph.openaire.eu/docs/apis/terms/: 60
  requests an hour without an account, CC BY, attribution: OpenAIRE.

When the port is silent, the first search starts the program with the command in TRIANGULATE_SEARXNG_START, once, and waits a
few seconds; without that setting, or without an answer, the run goes on without it. Nothing here stops it: that
command must turn it off by itself when nobody asks it, since another run may be using it.
"""

from __future__ import annotations

import os
import shlex

import apis
import connect
import net

# id -> (engine as SearXNG names it, layers, calls in one run, seconds between two calls)
ENGINES = {
    "searxng-mwmbl": ("mwmbl", ("open-web",), 40, 5.0),
    "searxng-openaire": ("openaire", ("scholarly", "preprints"), 30, 5.0),
}
START_ENV = "TRIANGULATE_SEARXNG_START"
# How long a search waits for the program to answer after starting it.
WAIT_S = 15.0
MAX_COMMAND_CHARS = 4000
# The engines look for every word, or nearly: a query goes cut to its first words.
WORDS = 4
# What SearXNG says of an engine that refused, or that it does not ask for a time because of that.
REFUSED = ("captcha", "denied", "too many", "suspended")


def sources(env) -> list[connect.Source]:
    """One source for each engine; none when the address is not set. A wrong address gives sources that end
    at the first request, so that the records show it."""
    if not env.has_env(net.LOCAL_ENV):
        return []
    service = _Service()
    return [connect.Source(name, {"id": name, "budget": {"max_calls": calls, "min_interval_s": interval}},
                           _Engine(engine, service), layers)
            for name, (engine, layers, calls, interval) in ENGINES.items()]


def _command(env) -> list[str] | None:
    """The start command as a list of words, for a start without a shell; None unless it names a program by its
    whole path."""
    text = env.setting(START_ENV) or ""
    if len(text) > MAX_COMMAND_CHARS or not text.isprintable():
        return None
    try:
        argv = shlex.split(text)
    except ValueError:
        return None
    return argv if argv and os.path.isabs(argv[0]) else None


class _Service:
    """The program behind every engine: started at most once by one command."""

    def __init__(self) -> None:
        self.tried = False

    def start(self, ask) -> bool:
        """Start it and wait until it answers; False when it does not, or when it was tried before."""
        env = ask.client.env
        argv = None if self.tried else _command(env)
        if argv is None:
            return False
        if ask.gate is not None:
            ask.gate(WAIT_S)
        self.tried = True
        if not env.start_service(argv):
            return False
        end = env.monotonic() + WAIT_S
        while env.monotonic() < end:
            env.sleep(1.0)
            if ask.client.local_alive():
                return True
        return False


class _Engine:
    """What connect.search asks of a source module: search(ask, query, n)."""

    def __init__(self, name: str, service: _Service) -> None:
        self.name = name
        self.service = service

    def search(self, ask, query: str, n: int):
        for text in connect.shorter(query, (WORDS,)):
            answer = self._answer(ask, text)
            for row in connect.rows(answer, "results"):
                if self.name in row["engines"]:
                    yield connect.item(url=row.get("url"), title=row.get("title"), day=row.get("publishedDate"),
                                       description=row.get("content"))

    def _answer(self, ask, text: str) -> dict:
        """The answer to one search, or connect.Stop. "over-budget" is the outcome that ends a source for the run
        without another try: SearXNG is not running, or the engine refused."""
        if ask.gate is not None:
            ask.gate(ask.calls.min_interval_s)
        if not ask.calls.take(ask.client.env):
            raise connect.Stop(apis._result("over-budget"))
        params = {"q": text, "format": "json", "engines": self.name}
        result = ask.client.local_search(params, api=ask.source.id, max_bytes=connect.MAX_BYTES)
        if result.outcome == "connect" and self.service.start(ask):
            result = ask.client.local_search(params, api=ask.source.id, max_bytes=connect.MAX_BYTES)
        if result.outcome in ("connect", "private-address"):
            raise connect.Stop(apis._result("over-budget"))
        failure = apis._failure(result)
        if failure is not None:
            raise connect.Stop(failure)
        answer = connect._parse(result.body, "json")
        for name, reason in answer.get("unresponsive_engines") or []:
            if name == self.name:
                refused = any(sign in str(reason).lower() for sign in REFUSED)
                raise connect.Stop(apis._result("over-budget" if refused else "down"))
        return answer
