"""The GitHub Advisory Database: for the CVE and GHSA identifiers of a query, the advisory with the packages, the versions
affected and the one that corrects them. An advisory that GitHub did not review is a copy of the NVD record: left out."""

from __future__ import annotations

import re

import connect
import source_nvd

LAYERS = source_nvd.LAYERS
MAX_PACKAGES = 3

_GHSA = re.compile(r"(?<![A-Za-z0-9-])GHSA((?:-[0-9a-z]{4}){3})(?![A-Za-z0-9])", re.IGNORECASE)


def _asked(query: str) -> list[tuple[str, str]]:
    ghsas = dict.fromkeys("GHSA" + found.lower() for found in _GHSA.findall(query))
    return [("cve_id", cve) for cve in source_nvd.cves(query)] + [("ghsa_id", ghsa) for ghsa in ghsas]


def wants(query: str) -> bool:
    return bool(_asked(query))


def search(ask, query: str, n: int):
    for name, value in _asked(query)[:n]:
        answer = ask("advisories", {name: value})
        for row in connect.rows(answer):
            if row.get("type") == "reviewed":
                title = (row.get("cve_id") or row.get("ghsa_id"), row.get("summary"))
                yield connect.item(url=row.get("html_url"), day=row.get("published_at"), description=_facts(row),
                                   title=": ".join(text for text in title if isinstance(text, str)))


def _facts(row: dict) -> str:
    facts = ["advisory reviewed by GitHub", "withdrawn" if row.get("withdrawn_at") else None, row.get("severity")]
    packages = row.get("vulnerabilities")
    for one in packages[:MAX_PACKAGES] if isinstance(packages, list) else ():
        package = one.get("package") if isinstance(one, dict) else None
        if isinstance(package, dict):
            facts.append("%s %s %s" % (package.get("ecosystem"), package.get("name"), one.get("vulnerable_version_range")))
            if isinstance(one.get("first_patched_version"), str):
                facts.append("corrected in " + one["first_patched_version"])
    return ", ".join(text for text in facts if isinstance(text, str))
