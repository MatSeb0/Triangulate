"""Federal Register: rules, proposed rules, notices and presidential documents of the United States, by the words of
their whole text. It is asked only when the query names that country or one of its federal bodies. The address is the
same document at GovInfo, the official publisher: the site of the Federal Register shows programs a request for
access."""

from __future__ import annotations

import re

import connect

WORDS = (6, 4, 3)
FIELDS = ("title", "type", "publication_date", "pdf_url", "agency_names")

_COUNTRY = re.compile(r"\bU\.S\.(?:A\.)?|\bUSA?\b|\b(?i:United States(?: of America)?|Estados Unidos|EE\.? ?UU\.?)")
_BODIES = re.compile(
    r"\b(?:FDA|FCC|FTC|FAA|OSHA|USDA|HHS|DOJ|DHS|CDC|NIH|NIST|NOAA|FERC|NRC|CFPB|CFTC|FDIC|IRS|USPTO|NHTSA|BOEM|FEMA|USCIS|"
    r"CFR|(?i:Federal Register|executive order))\b")
# Initials that are also something else: they count beside a word of the law.
_UNSURE = re.compile(r"\b(?:EPA|SEC|CMS|DOE|DOT|BLM)\b")
_LAW = re.compile(r"\b(?:rules?|rulemaking|regulat\w+|notices?|guidance|compliance|enforcement|agency|federal|docket)\b",
                  re.IGNORECASE)
_PDF = re.compile(r"^https://www\.govinfo\.gov/content/pkg/(FR-[0-9]{4}-[0-9]{2}-[0-9]{2})/pdf/([A-Z0-9-]{4,20})\.pdf\Z")


def wants(query: str) -> bool:
    if _COUNTRY.search(query) or _BODIES.search(query):
        return True
    return _UNSURE.search(query) is not None and _LAW.search(query) is not None


def search(ask, query: str, n: int):
    if not wants(query):
        return
    seen: set = set()
    for text in connect.shorter(_COUNTRY.sub(" ", query), WORDS):
        if len(text.split()) < 2:
            return
        answer = ask("documents", {"conditions[term]": text, "order": "relevance", "per_page": n, "fields[]": FIELDS})
        # An answer that counts no document has no list.
        for row in connect.rows(answer, "results") if answer.get("count") != 0 else ():
            place = _PDF.match(row["pdf_url"]) if isinstance(row.get("pdf_url"), str) else None
            if place is not None and place.group(2) not in seen:
                seen.add(place.group(2))
                yield connect.item(url="https://www.govinfo.gov/content/pkg/%s/html/%s.htm" % place.groups(),
                                   title=row.get("title"), day=row.get("publication_date"), description=_facts(row))
        if len(seen) >= n // 2:
            return


def _facts(row: dict) -> str:
    names = row.get("agency_names")
    names = [name for name in names if isinstance(name, str)] if isinstance(names, list) else []
    return ", ".join([str(row.get("type"))] + names)
