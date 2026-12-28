"""Eurostat, the statistics of the European Union, through the catalogue of data.europa.eu, which holds all its tables with their descriptions:
its own list of tables has no search and is over the limit of an answer. Every word is asked; the names of countries are left out, since
almost every table has them all and none names them, and become a filter of the table. The address is the table itself, for the command
"table": the pages for people are empty without a browser. Eurostat does not give a very large table whole, so the description says how to
ask for less of it. A table that was discontinued has no files, and is dropped."""

from __future__ import annotations

import json
import re

import connect
import source_data_europa as europe

WORD_COUNTS = (4, 2)
TABLE = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/3.0/data/dataflow/ESTAT/%s/1.0?format=csvdata&compress=false%s"
_CODE = re.compile(r"^https://ec\.europa\.eu/eurostat/api/dissemination/sdmx/2\.1/data/([A-Za-z0-9_$]{3,60})\?")
_PLACES = re.compile(r"\b(?:%s)\b" % "|".join([*europe.COUNTRIES.values(), europe._EUROPE, "eurostat"]))
# Words that every table could have, and that the descriptions do not say.
_VAGUE = frozenset("data statistic statistics figure figures table tables country countries latest annual yearly rate rates number trend trends".split())
# Countries that Eurostat calls by another code.
_CODES = {"gr": "EL", "gb": "UK"}


def search(ask, query: str, n: int):
    text = europe._fold(query)
    places = [_CODES.get(code, code.upper()) for code, names in europe.COUNTRIES.items() if re.search(r"\b(?:%s)\b" % names, text)]
    places = [code for code in places if code != "UK"] or places      # it left the Union, and the newer tables do not have it
    part = "&c[geo]=" + ",".join(places) if places else ""
    asked = [word for word in connect.words(" ".join(re.findall(r"[^\W_]+", _PLACES.sub(" ", text)))) if word not in _VAGUE]
    seen: set = set()
    for text in connect.shorter(" ".join(asked), WORD_COUNTS):
        words = text.split()
        answer = ask("search", {"q": " AND ".join(words), "filter": "dataset", "limit": 30, "facets": json.dumps({"catalog": ["estat"]}),
                                "includes": "id,title,modified,description,distributions.access_url"})
        found = [pair for pair in (_table(row, words, part) for row in connect.rows(answer, "result", "results")) if pair is not None]
        # First the tables whose title holds more of the words; the order of the service decides among equals.
        for _named, item in sorted(found, key=lambda pair: -pair[0]):
            if item["url"] not in seen:
                seen.add(item["url"])
                yield item
        if len(seen) >= n // 2:
            break


def _table(row: dict, words: list, part: str) -> tuple | None:
    """How many of the words the title holds, at least one, and the item; None for a row without a table."""
    try:
        title, about = row["title"]["en"], (row.get("description") or {}).get("en") or ""
        code = next(match.group(1) for file in row["distributions"] for url in file["access_url"] if (match := _CODE.match(url)))
        named = connect.shared(words, title)
        if not named:
            return None
        less = "&c[TIME_PERIOD]=ge:2020" if part else "&c[geo]=ES&c[TIME_PERIOD]=ge:2020"
        lacks = "if it answers http-400, it lacks one of the countries in c[geo]: take that one out; " if part else ""
        return named, connect.item(url=TABLE % (code, part), title=title, day=row.get("modified"), description=(
            "table %s of Eurostat (%sif it is refused as too large, add for example %s ). %s" % (code, lacks, less, about)))
    except (AttributeError, KeyError, StopIteration, TypeError):
        return None
