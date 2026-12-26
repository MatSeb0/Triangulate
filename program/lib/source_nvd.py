"""NVD, the public record of software vulnerabilities, asked only for the CVE identifiers of a query: they are written the
same in every language and name nothing else. A search by words is left out: it finds every record that mentions a
product, not those about it.

An answer also says since when CISA lists the vulnerability as exploited; that line gives the page of the catalog. The
record's own page is empty without JavaScript, so its address here is the one of the interface.
"""

from __future__ import annotations

import re

import connect

# A question about a vulnerability may have any of these; wants chooses among their queries.
LAYERS = ("code", "open-web", "news", "government-data", "legal-and-public-records", "datasets", "forums")

PAGE = "https://services.nvd.nist.gov/rest/json/cves/2.0?cveId="
CATALOG = "https://www.cisa.gov/known-exploited-vulnerabilities-catalog?field_cve="
METRICS = ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30", "cvssMetricV2")

_HYPHENS = re.compile("[\u2010-\u2013]")
_CVE = re.compile(r"(?<![A-Za-z0-9-])CVE-[0-9]{4}-[0-9]{4,19}(?![A-Za-z0-9])", re.IGNORECASE)


def cves(query: str) -> list[str]:
    """The CVE identifiers of a query, once each."""
    return list(dict.fromkeys(found.upper() for found in _CVE.findall(_HYPHENS.sub("-", query))))


def is_cve(value: object) -> bool:
    return isinstance(value, str) and _CVE.fullmatch(value) is not None


def wants(query: str) -> bool:
    return bool(cves(query))


def search(ask, query: str, n: int):
    for cve in cves(query)[:n]:
        for row in _records(ask("cves", {"cveId": cve})):
            yield from _items(row)


def _records(answer: dict) -> list[dict]:
    found = [row.get("cve") for row in connect.rows(answer, "vulnerabilities")]
    return [cve for cve in found if isinstance(cve, dict) and is_cve(cve.get("id"))]


def _items(row: dict):
    cve, added = row["id"], row.get("cisaExploitAdd")
    listed = isinstance(added, str)
    facts = ["NVD record", row.get("vulnStatus"), _score(row.get("metrics")),
             "in the CISA catalog of exploited vulnerabilities since " + added if listed else None]
    yield connect.item(url=PAGE + cve, title=": ".join(filter(None, (cve, _english(row.get("descriptions"))))),
                       day=row.get("published"), description=", ".join(text for text in facts if isinstance(text, str)))
    if listed:
        name = row.get("cisaVulnerabilityName")
        yield connect.item(url=CATALOG + cve, day=added, description="listed as exploited",
                           title="CISA catalog of known exploited vulnerabilities: " + cve
                                 + (", " + name if isinstance(name, str) else ""))


def _english(texts: object) -> str | None:
    for row in texts if isinstance(texts, list) else ():
        if isinstance(row, dict) and row.get("lang") == "en" and isinstance(row.get("value"), str):
            return row["value"]
    return None


def _score(metrics: object) -> str | None:
    """The score of the newest CVSS version, the primary one first, with who gave it: two bodies may differ."""
    for name in METRICS if isinstance(metrics, dict) else ():
        rows = metrics.get(name)
        rows = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
        for row in sorted(rows, key=lambda one: one.get("type") != "Primary"):
            data = row.get("cvssData")
            if isinstance(data, dict) and isinstance(data.get("baseScore"), (int, float)):
                return "CVSS %s: %s (%s)" % (data.get("version"), data["baseScore"], row.get("source"))
    return None
