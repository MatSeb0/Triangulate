"""GLEIF, the register of the companies of the world that have an LEI, the code that whoever trades in a market must have: the legal name, the
country, the number in the national register, whether it is active and its parent. It is searched by the names of the company, every word of
them. Its register holds also trusts and estates that carry the name of a private person, and people who trade alone: those are dropped. The
address is the record of the interface: the page for people is empty without a browser."""

from __future__ import annotations

import re

import connect

WORD_COUNTS = (6, 3, 2)
RECORD = "https://api.gleif.org/api/v1/lei-records/"
_LEI = re.compile(r"^[0-9A-Z]{20}\Z")
_CATEGORIES = frozenset(("GENERAL", "FUND", "BRANCH", "RESIDENT_GOVERNMENT_ENTITY", "INTERNATIONAL_ORGANIZATION"))
# What the name, or the form, of what belongs to one person or family says.
_PRIVATE = re.compile(r"^(?:mr|mrs|miss|ms|dr|sir|lady)(?=[\s.])|\b(?:settlements?|estate of|deceased|sipp|ssas|trustees? of|"
                      r"(?:family|will|life|interest|discretionary|children\S*|grandchildren\S*|personal|revocable|living) trusts?)\b", re.IGNORECASE)
_PRIVATE_FORM = re.compile(r"\b(?<!investment )(?:trusts?|settlements?|sole|individual|natural person|(?<!real )estate|e\. ?k)\b", re.IGNORECASE)
# What the name of a company or an institution ends with or holds, though it begins as that of a person: Dr. Martens plc.
_NO_PERSON = re.compile(r"\b(?:gmbh|mbh|kg|kgaa|ag|se|ltd|limited|plc|llc|inc|incorporated|corp|corporation|co|company|s\.?a|s\.?p\.?a|s\.?r\.?l|b\.?v|n\.?v|as|asa|ab|"
                        r"oyj?|pty|pte|holdings?|group|bank|university|college|hospital|museum|foundation|laborator(?:y|ies))\b(?!.*\btrust\b)", re.IGNORECASE)
# What is asked about a company, and is not in its name.
_ASKED = frozenset((
    "company companies firm annual revenue revenues profit profits sales turnover owner owners owned ownership ceo headquarters headquartered "
    "subsidiary subsidiaries parent shareholders registration register registered lei address country founded "
    "empresa empresas ingresos ganancias ventas dueño dueños propietario sede filial filiales matriz accionistas registro").split())


def search(ask, query: str, n: int):
    seen: set = set()
    named = " ".join(word for word in connect.words(query) if word.casefold() not in _ASKED)
    whole = " ".join(query.split())
    # First the name as it was written: AT&T, 1&1 and Country Garden lose words that name them.
    for text in dict.fromkeys(([whole] if len(whole.split()) <= WORD_COUNTS[0] else []) + connect.shorter(named, WORD_COUNTS)):
        asked = _pieces(text)
        answer = ask("records", {"filter[entity.names]": text, "page[size]": 50})
        found = filter(None, (_company(row, asked) for row in connect.rows(answer, "data")))
        for _rank, item in sorted(found, key=lambda pair: pair[0]):
            if item["url"] not in seen:
                seen.add(item["url"])
                yield item
        if seen:
            break


def _pieces(name: str) -> list:
    return re.findall(r"[^\W_]+", connect.plain(name.casefold()))


def _company(row: dict, asked: list) -> tuple | None:
    """Its place in the list and its item; None for a person, for a name without every word and for a row of another form."""
    try:
        code, entity, entry = row["id"], row["attributes"]["entity"], row["attributes"]["registration"]
        name, form = entity["legalName"]["name"], entity["legalForm"].get("other") or ""
        others = [other["name"] for other in entity["otherNames"] + entity["transliteratedOtherNames"]]
        if (_LEI.match(code) is None or entity["category"] not in _CATEGORIES or any(_PRIVATE.search(one) and not _NO_PERSON.search(one) for one in [name, *others])
                or entity["category"] == "GENERAL" and _PRIVATE_FORM.search(form)
                or not set(asked) <= set(_pieces(" ".join([name, *others])))):
            return None
        parent = row["relationships"].get("direct-parent", {}).get("links", {}).get("lei-record")
        facts = ["company" if entity["category"] == "GENERAL" else entity["category"].lower().replace("_", " "), entity["legalAddress"]["country"],
                 entity["status"].lower(), "number %s in its national register" % entity["registeredAs"] if entity["registeredAs"] else "",
                 "its entry here is %s" % entry["status"].lower(), "parent: " + parent if parent else "",
                 "also called " + "; ".join(others) if others else ""]
        # First the active ones, and the name that adds least to the words.
        return (entity["status"] != "ACTIVE", len(name)), connect.item(
            url=RECORD + code, title=name, day=entry["lastUpdateDate"], description=", ".join(filter(None, facts)))
    except (AttributeError, KeyError, TypeError):
        return None
