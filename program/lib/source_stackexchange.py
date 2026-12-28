"""Stack Exchange: answered questions of the sites whose subject the query names, at most two of them, else of Stack
Overflow. The search asks for every word, in the question or its answers, so a question stays only when its own title
and tags hold two words of the query, or three when no site was named. A question and its answers are posts of users."""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone

import apis
import connect

_WRONG = re.compile(rb'"error_name"\s*:\s*"bad_parameter"')
MAX_SITES = 2
WORD_COUNTS = (3, 2)
DEFAULT_SITE = "stackoverflow"
# The words of a query that lead to a site, in the singular. The first site wins a tie.
SITES = {name: frozenset(text.split()) for name, text in {
    "stackoverflow": "api code compiler css function html java javascript library node npm php programming python "
                     "react regex runtime rust sdk sql typescript",
    "law": "attorney clause contract copyright court defamation deposit gdpr jurisdiction landlord law lawsuit lease legal "
           "liability licence license statute tenant trademark",
    "money": "bank broker credit dividend etf fund insurance invest investment investor loan mortgage pension portfolio "
             "retirement stock tax",
    "economics": "econometric economic economy gdp inflation macroeconomic monetary tariff unemployment",
    "security": "attack authentication breach encryption exploit malware passkey password phishing ransomware security "
                "vulnerability",
    "serverfault": "apache dns kubernetes load-balancer nginx proxy server smtp",
    "unix": "bash debian kernel linux shell systemd",
    "dba": "database index mysql postgres postgresql replication sqlite transaction",
    "networkengineering": "bgp ethernet router routing switch vlan",
    "stats": "bayesian comparison confidence correlation hypothesis p-value regression sampling significance statistical statistics variance",
    "datascience": "classification dataset embedding feature model neural training",
    "ai": "agent ai chatbot gpt llm prompt reinforcement",
    "opendata": "census dataset open-data",
    "gis": "cartography geospatial gis map raster satellite shapefile",
    "ux": "accessibility button form interface navigation onboarding ui usability ux wcag",
    "graphicdesign": "font illustrator logo palette print typography",
    "webmasters": "canonical crawler indexing robots.txt seo sitemap",
    "pm": "agile gantt kanban milestone project scrum stakeholder",
    "workplace": "coworker employee employer hr interview manager resignation salary",
    "academia": "journal peer-review phd professor publication thesis university",
    "biology": "animal bacteria cell coral ecology evolution gene plant protein species",
    "medicalsciences": "clinical disease drug medical medicine patient symptom therapy vaccine",
    "chemistry": "acid catalyst chemical chemistry compound molecule polymer reaction",
    "physics": "gravity optics particle physics quantum relativity thermodynamics",
    "astronomy": "asteroid astronomy galaxy planet star telescope",
    "space": "launch orbit rocket satellite spacecraft",
    "earthscience": "climate earthquake geology ocean sea seismic tide volcano weather",
    "engineering": "beam bridge concrete mechanical steel structural",
    "electronics": "amplifier battery capacitor circuit microcontroller pcb transistor voltage",
    "diy": "breaker drywall floor insulation plumbing renovation roof wall wiring",
    "sustainability": "carbon emission energy recycling renewable solar waste",
    "aviation": "aircraft airline airport aviation flight pilot",
    "travel": "airline hotel passport tourist travel visa",
    "history": "ancient century empire history medieval revolution war",
    "politics": "congress election government parliament party policy president referendum senate vote",
    "philosophy": "epistemology ethic metaphysics moral philosophy",
    "linguistics": "grammar language linguistic phonology syntax",
    "patents": "invention patent prior-art",
    "photo": "camera exposure lens photo photography",
    "cooking": "baking cooking food ingredient recipe",
    "skeptics": "claim debunk hoax myth",
}.items()}


def search(ask, query: str, n: int):
    asked = [word.casefold() for word in connect.words(query)]
    sites = _sites(asked)
    need = min(2 if sites else 3, len(asked))
    sites = sites or [DEFAULT_SITE]
    for site in sites:
        left = max(1, n // len(sites))
        for text in connect.shorter(query, WORD_COUNTS):
            answer, stop = paced(ask, "search", {"q": text, "site": site, "order": "desc", "sort": "relevance", "answers": 1,
                                                 "pagesize": 30})
            for row in connect.rows(answer, "items"):
                title = html.unescape(row["title"]) if isinstance(row.get("title"), str) else ""
                tags = row.get("tags") if isinstance(row.get("tags"), list) else []
                about = " ".join([title] + [tag for tag in tags if isinstance(tag, str)])
                if left > 0 and connect.shared(asked, about) >= need:
                    left -= 1
                    yield connect.item(url=row.get("link"), title=title, day=_day(row.get("creation_date")),
                                       description="posts of users, answers: %s, score: %s, %s" % (
                                           row.get("answer_count"), row.get("score"), row.get("content_license")))
            if stop is not None:
                raise stop
            if left <= 0:
                break


def _sites(asked: list) -> list:
    """The sites with most words of the query, best first."""
    single = set(asked) | {word[:-1] for word in asked if word.endswith("s")}
    scores = {name: len(single & subject) for name, subject in SITES.items()}
    best = sorted((name for name in SITES if scores[name]), key=lambda name: -scores[name])
    return best[:MAX_SITES]


def paced(ask, endpoint: str, params: dict, tail: str = "") -> tuple:
    """The answer, and what ends the search after it, or None. The limits it names (a pause before the next call, in
    seconds, and the calls left today) are set at once: whoever reads the results may stop at any of them."""
    try:
        answer = ask(endpoint, params, tail=tail)
    except connect.Stop as stop:
        # Status 400 is how the service tells a caller that asks too much, and also that it has no site of that name.
        if stop.result.outcome == "refused" and not _WRONG.search(ask.answered.body or b""):
            ask.calls.close()
        raise
    pause = answer.get("backoff")
    wait = pause if type(pause) is int and pause > 0 else 0
    ended = 86400 if answer.get("quota_remaining") == 0 else wait if wait > 60 else None
    if ended is not None:
        ask.calls.close()
        return answer, connect.Stop(apis._result("rate-limited", retry_after_s=ended))
    ask.calls.min_interval_s = max(ask.calls.min_interval_s, float(wait))
    return answer, None


def _day(seconds: object) -> str | None:
    if type(seconds) is not int or not 0 < seconds < 10 ** 10:
        return None
    return datetime.fromtimestamp(seconds, timezone.utc).date().isoformat()
