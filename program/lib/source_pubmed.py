"""PubMed: biomedical works, best match first. The search gives numbers; a second request gives their titles and DOIs."""

from __future__ import annotations

import re

import apis
import connect
import connect_titles

_NUMBER = re.compile(r"[0-9]{1,12}\Z")
_CENTRAL = re.compile(r"PMC([0-9]{1,9})(?:\.[0-9]+)?\Z")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# "2025 Jun 18", "2020 Oct", "2020 Oct-Dec", "2020 Winter": only what is stated of one day or month.
_DATE = re.compile(r"([0-9]{4})(?: (%s)(?: ([0-9]{1,2}))?)?(?![\w-])" % "|".join(_MONTHS))


def search(ask, query: str, n: int):
    def page(words: list):
        found = ask("search", {"db": "pubmed", "term": " ".join(words), "retmax": connect_titles.ROWS,
                               "sort": "relevance", "retmode": "json"})["esearchresult"]["idlist"]
        numbers = [number for number in found if isinstance(number, str) and _NUMBER.match(number)]
        if not numbers:
            return ()
        answer = ask("summary", {"db": "pubmed", "id": ",".join(numbers), "retmode": "json"})["result"]
        return connect_titles.each(numbers, lambda number: _read(number, answer[number]))

    return connect_titles.search(page, query)


def _read(number: str, row: dict) -> dict:
    ids = [one for one in row.get("articleids") or [] if isinstance(one, dict)]
    kinds = row.get("pubtype") if isinstance(row.get("pubtype"), list) else []
    facts = [fact for fact in kinds + [row.get("source")] if isinstance(fact, str) and fact]
    free = next((found.group(1) for one in ids if one.get("idtype") == "pmc" and (found := _CENTRAL.match(str(one.get("value"))))), None)
    if free is not None:
        facts.insert(0, "the whole study is free: " + apis.CENTRAL % free)
    return connect.item(url="https://pubmed.ncbi.nlm.nih.gov/%s/" % number,
                        doi=next((one.get("value") for one in ids if one.get("idtype") == "doi"), None),
                        title=row["title"], day=_day(row.get("pubdate")), description=", ".join(facts))


def _day(text: object) -> str | None:
    """The date as the journal states it: sortpubdate adds a day, and sometimes a month, that nobody stated."""
    match = _DATE.match(text) if isinstance(text, str) else None
    if match is None:
        return None
    year, month, day = match.groups()
    parts = [year] + (["%02d" % (_MONTHS.index(month) + 1)] if month else []) + (["%02d" % int(day)] if day else [])
    return "-".join(parts)
