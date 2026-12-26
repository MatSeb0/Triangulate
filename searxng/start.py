"""Start the local SearXNG in the foreground, without its browser disguise.

SearXNG makes every request look like Chrome (TLS fingerprint and headers) and
no setting turns that off for all engines. This starter does, inside its own
process: the source files stay untouched. Every request leaves as plain libcurl
with the user agent "SearXNG/<version>". If an engine asks for a disguise, its
request fails instead of being sent.

    start.py              stays on until stop.py or Ctrl+C
    start.py --idle 900   also turns itself off after 900 seconds without a request

Only one can run at a time: a second one ends at once and changes nothing.
"""
import argparse
import fcntl
import json
import os
import secrets
import signal
import sys
import threading
import time
from urllib.parse import unquote_plus

HERE = os.path.dirname(os.path.realpath(__file__))
RUN = os.path.join(HERE, "run")
REFUSED = os.path.join(RUN, "refused.json")
ALLOWED = {"mwmbl", "openaire"}
# signs of a bot check, looked for only when an engine gave no results
CHECKS = ("captcha", "cf-turnstile", "challenges.cloudflare.com", "challenge-form",
          "challenge-platform", "anubis", "datadome", "proof of work", "unusual traffic",
          "not a robot", "are you human")


def read_refused():
    """Engines that refused, and until when (seconds since 1970)."""
    try:
        with open(REFUSED, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return {}


def bot_check(text, query):
    """The first sign of a bot check in an answer, or None.

    Services repeat the query in their answers, so a sign that the query itself
    contains says nothing and is not looked for.
    """
    text, query = text.lower(), query.lower()
    return next((mark for mark in CHECKS if mark in text and mark not in query), None)


def watch(engine):
    """Treat an empty answer that carries a bot check as a CAPTCHA."""
    from searx.exceptions import SearxEngineAccessDeniedException, SearxEngineCaptchaException

    original = engine.response

    def response(resp):
        failure, results = None, None
        try:
            results = original(resp)
        except SearxEngineAccessDeniedException:
            raise
        except Exception as error:  # pylint: disable=broad-except
            failure = error
        if not results:
            where = resp.headers.get("Location", "")
            asked = getattr(resp, "search_params", {}).get("query") or ""
            sign = bot_check(where + " " + resp.text, unquote_plus(asked))
            print(f"no results: {engine.name} status={resp.status_code} "
                  f"bytes={len(resp.content)} location={where[:80]!r} sign={sign}", flush=True)
            if sign:
                raise SearxEngineCaptchaException(message=f"bot check ({sign})")
        if failure:
            raise failure
        return results

    engine.response = response


def remember_refusals():
    """Keep refusals in run/refused.json, so that a restart respects them."""
    from searx.exceptions import SearxEngineAccessDeniedException
    from searx.search.processors import PROCESSORS
    from searx.search.processors.abstract import EngineProcessor

    original = EngineProcessor.handle_exception

    def handle_exception(self, container, error, suspend=False):
        original(self, container, error, suspend)
        if isinstance(error, SearxEngineAccessDeniedException):
            known = read_refused()
            known[self.engine.name] = {"until": int(time.time() + error.suspended_time),
                                       "reason": error.message}
            with open(REFUSED + ".new", "w", encoding="utf-8") as handle:
                json.dump(known, handle, indent=1)
            os.replace(REFUSED + ".new", REFUSED)

    EngineProcessor.handle_exception = handle_exception
    for name, entry in read_refused().items():
        left = int(entry["until"] - time.time())
        if left > 0 and name in PROCESSORS:
            PROCESSORS[name].suspended_status.suspend(left, "refused before: " + entry["reason"])
            print(f"suspended since an earlier run: {name}", flush=True)


def secret():
    """The key of this installation, made at the first start; only the owner can read it."""
    path = os.path.join(RUN, "secret")
    if not os.path.exists(path):
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as handle:
            handle.write(secrets.token_hex(32))
    with open(path, encoding="ascii") as handle:
        return handle.read().strip()


def only_one():
    """The lock of the one that runs, held until the process ends; None when another holds it."""
    os.makedirs(RUN, mode=0o700, exist_ok=True)
    handle = open(os.path.join(RUN, "lock"), "w", encoding="ascii")  # pylint: disable=consider-using-with
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def stop_when_idle(app, seconds):
    """End this process, as Ctrl+C does, after so many seconds without a request."""
    last = [time.monotonic()]

    def seen(*_args):
        last[0] = time.monotonic()

    app.before_request(seen)
    app.teardown_request(seen)

    def wait():
        while (left := last[0] + seconds - time.monotonic()) > 0:
            time.sleep(left)
        print(f"no request in {seconds} s: stopping", flush=True)
        os.kill(os.getpid(), signal.SIGINT)

    threading.Thread(target=wait, daemon=True).start()


def prepare():
    """Load SearXNG with the disguise off; return its web module."""
    for name in list(os.environ):
        if name.startswith("SEARXNG_"):
            del os.environ[name]
    os.environ["SEARXNG_SETTINGS_PATH"] = os.path.join(HERE, "settings.yml")
    os.environ["SEARXNG_DISABLE_ETC_SETTINGS"] = "1"
    os.environ["TMPDIR"] = RUN  # caches stay in this folder
    os.environ["SEARXNG_SECRET"] = secret()

    # SearXNG reads its version from git in the current folder: anywhere else in
    # this project it would send the project's own commit in the user agent
    os.chdir(os.path.join(HERE, "src"))

    from searx.network import client, network
    from searx.utils import searxng_useragent

    original = client.new_client

    def plain_client(*args, impersonate="none", **kwargs):
        if impersonate not in ("", "none"):
            raise RuntimeError("refused: an engine asked to imitate a browser")
        made = original(*args, impersonate="none", **kwargs)
        made.headers["User-Agent"] = searxng_useragent()
        return made

    client.DEFAULT_IMPERSONATE = network.DEFAULT_IMPERSONATE = "none"
    client.new_client = network.new_client = plain_client

    import searx
    from searx import webapp
    from searx.engines import engines

    if searx.get_setting("server.bind_address") != "127.0.0.1":
        sys.exit("refused: not bound to 127.0.0.1")
    extra = set(engines) - ALLOWED
    if extra:
        sys.exit(f"refused: engines outside the allowed list: {sorted(extra)}")
    for engine in engines.values():
        watch(engine)
    remember_refusals()
    print("engines loaded:", ", ".join(sorted(engines)), flush=True)
    return webapp


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Start the local SearXNG.")
    parser.add_argument("--idle", type=int, default=0, help="seconds without a request before it stops; 0 = never")
    idle = parser.parse_args().idle
    lock = only_one()
    if lock is None:
        sys.exit("already running")
    # started in the background of a shell, SIGINT comes ignored; stop.py and --idle need it
    signal.signal(signal.SIGINT, signal.default_int_handler)
    web = prepare()
    if idle > 0:
        stop_when_idle(web.app, idle)
    pid_file = os.path.join(RUN, "pid")
    with open(pid_file, "w", encoding="ascii") as handle:
        handle.write(str(os.getpid()))
    try:
        web.run()
    finally:
        os.remove(pid_file)
