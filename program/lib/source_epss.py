"""EPSS, by FIRST: the estimated probability that a vulnerability is exploited in the next 30 days, for the CVE identifiers
of a query. The score changes every day, so its date goes in the address, which gives the same score later, and in the
title and the description."""

from __future__ import annotations

import re

import connect
import source_nvd

LAYERS = source_nvd.LAYERS
PAGE = "https://api.first.org/data/v1/epss?cve=%s&date=%s"

_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_SCORE = re.compile(r"[01](?:\.[0-9]{1,12})?")


def wants(query: str) -> bool:
    return bool(source_nvd.cves(query))


def search(ask, query: str, n: int):
    found = source_nvd.cves(query)[:n]
    if not found:
        return
    for row in connect.rows(ask("epss", {"cve": ",".join(found)}), "data"):
        cve, day, score, rank = row.get("cve"), row.get("date"), row.get("epss"), row.get("percentile")
        if (source_nvd.is_cve(cve) and isinstance(day, str) and _DATE.fullmatch(day)
                and all(isinstance(value, str) and _SCORE.fullmatch(value) for value in (score, rank))):
            yield connect.item(url=PAGE % (cve, day), title="EPSS score of %s on %s" % (cve, day), day=day,
                               description="EPSS %s, percentile %s, on %s; the score changes daily" % (score, rank, day))
