"""EUR-Lex: the acts, cases and preparatory documents of the European Union, from Cellar, the open repository behind
it. The words are asked of the titles, all of them, first in English and then in any language. An act named by its
number (Regulation (EU) 2016/679, Directive 95/46/EC, a CELEX number) is asked by that number, and comes first;
the words of the title search are then those beside its name. Legislation comes first; a corrected or summarised version of a document is left out. The address is the document's
text in Cellar: the pages of EUR-Lex itself show programs a check."""

from __future__ import annotations

import re

import connect

ACTS = "[0134]"
OTHERS = "[5-8]"
ENGLISH = "FILTER(?lang = <http://publications.europa.eu/resource/authority/language/ENG>) "
# Best form of the text first.
FORMS = ("xhtml", "html", "pdfa2a", "pdfa1a", "pdf")
MAX_WORDS = 6
SHORTER = (4, 3)

QUERY = (
    "PREFIX cdm: <http://publications.europa.eu/ontology/cdm#> "
    "SELECT DISTINCT ?celex ?type ?item ?title ?date WHERE { %s"
    "?x cdm:expression_title ?title . ?x cdm:expression_uses_language ?lang . %s"
    "?x cdm:expression_belongs_to_work ?w . ?w cdm:resource_legal_id_celex ?celex . "
    'FILTER(REGEX(STR(?celex), "^%s")) '
    "?m cdm:manifestation_manifests_expression ?x . ?m cdm:manifestation_type ?type . "
    "FILTER(STR(?type) IN (" + ", ".join('"%s"' % form for form in FORMS) + ")) "
    '?item cdm:item_belongs_to_manifestation ?m . FILTER(STRENDS(STR(?item), "/DOC_1")) '
    "OPTIONAL { ?w cdm:work_date_document ?date } } LIMIT 200")

TITLE = '?x cdm:expression_title ?title . ?title bif:contains "%s" . '
NUMBER = "VALUES ?celex { %s } "
TEXT = '"%s"^^<http://www.w3.org/2001/XMLSchema#string>'

_LETTERS = re.compile(r"[^\W_]+")
_UNION = re.compile(r"\b(?:EU|UE|EUR-Lex|European Union|Uni[oó]n Europea|European|europe[ao]s?)\b", re.IGNORECASE)
_VAGUE = frozenset("law laws rule rules legislation text ley leyes norma normas legislación texto".split())
# The number of a document: sector, year, kind, number; and the day of a consolidated text.
_CELEX = re.compile(r"^([0-9])[0-9]{4}([A-Z]{1,2})[0-9]{4,5}(?:\([0-9]{2}\))?(-[0-9]{8})?\Z")
_SIGNS = frozenset("eu ue ec eec ce cee euratom".split())
_ACT = re.compile(
    r"\b(?:(regulation|reglamento)|(directive|directiva)|(decision|decisi[oó]n))?\s*"
    r"(\(?\b(?:EU|EC|EEC|UE|CE|CEE|Euratom)\b\)?)?"
    r"\s*(No\.?|n\.?\s?[oº°])?\s*\b([0-9]{1,4})/([0-9]{1,4})\b(/(?:EU|EC|EEC|UE|CE|CEE|JHA|JAI|Euratom)\b)?",
    re.IGNORECASE)
# What stands before the number of an act that is called by its initials: GDPR 2016/679, AI Act 2024/1689.
_INITIALS = re.compile(r"\b(?:[A-Z]+[a-z]*[A-Z][A-Za-z]*|Act)\s+\Z")
_NAMED = re.compile(r"\b[0-9]{5}[A-Z]{1,2}[0-9]{4}(?:\([0-9]{2}\))?(?:-[0-9]{8})?(?![0-9A-Z])")
_ITEM = re.compile(r"^https?://(publications\.europa\.eu/resource/cellar/[0-9a-f.-]+/DOC_1)\Z")


def search(ask, query: str, n: int):
    named = _UNION.search(query) is not None
    numbers, beside = _numbers(query)
    left_out = _VAGUE
    if numbers:
        text = NUMBER % " ".join(TEXT % number for number in numbers)
        acts = _documents(ask, text, ENGLISH, "[0-9]") or _documents(ask, text, "", "[0-9]")
        yield from acts
        # The act is found: its name would only bring others of its kind.
        query = beside if acts else query
        left_out = _VAGUE | _SIGNS | {"celex"}
    asked = [word for word in connect.words(" ".join(_LETTERS.findall(_UNION.sub(" ", _NAMED.sub(" ", query)))))
             if word.casefold() not in left_out]
    # Fewer words only when the query names the Union: else a question on another country would get its documents.
    sizes = dict.fromkeys(min(size, len(asked)) for size in (MAX_WORDS,) + (SHORTER if named else ()))
    for size in sizes:
        if size < 2:
            return
        text = TITLE % " AND ".join("'%s'" % word for word in asked[:size])
        found = _documents(ask, text, ENGLISH, ACTS)
        others = _documents(ask, text, ENGLISH, OTHERS)
        # A part of the places is for cases and preparatory documents; when there are none, the next acts take them.
        acts = max(1, n - n // 3)
        found = found[:acts] + others[:n - acts] + found[acts:] + others[n - acts:]
        found = found or _documents(ask, text, "", "[0-8]")
        yield from found
        if found:
            return


def _numbers(query: str) -> tuple[list[str], str]:
    """The CELEX numbers that a query writes or that its acts have, and the query without the names of those acts. A pair
    of numbers is an act beside the name of a kind of act or the sign of the Union in brackets; beside other initials, only
    when it is a year and a number that is no year: FIFA 2019/2020 is no act."""
    found = [match.group(0) for match in _NAMED.finditer(query)]
    beside = query
    for match in _ACT.finditer(query):
        regulation, directive, decision, sign, ordinal, left, right, end = match.groups()
        first, second = _year(left), _year(right)
        if not (regulation or directive or decision or end or (sign or "").startswith("(")):
            if not (_INITIALS.search(query[:match.start(6)]) and first and not second and len(right) > 2):
                continue
        kinds = "R" if regulation else "L" if directive else "D" if decision else "RLD"
        # The year stands first, but in the regulations up to 2014, (EC) No 1987/2006, and in what has a No. When both
        # parts could be the year, only the sign and the year tell; a decision is asked in both ways.
        old = first is not None and first < "2015" or (sign or "").strip("()").upper() in ("EC", "EEC", "CE", "CEE")
        last = second and (ordinal or not first or not directive and old)
        pairs = [(second, left) if last else (first, right)]
        if decision and first and second and not ordinal:
            pairs = [(second, left), (first, right)]
        numbers = ["3%s%s%04d" % (year, kind, int(number)) for year, number in pairs if year for kind in kinds]
        if numbers:
            found += numbers
            beside = beside.replace(match.group(0), " ")
    return list(dict.fromkeys(found))[:6], beside


def _year(text: str) -> str | None:
    """The year that a part of an act's number is, of four figures or, before 2000, of two."""
    if len(text) == 4 and "1952" <= text <= "2099":
        return text
    return "19" + text if len(text) == 2 and text >= "52" else None


def _documents(ask, text: str, language: str, sectors: str) -> list[dict]:
    answer = ask("sparql", {"query": QUERY % (text, language, sectors), "format": "application/json",
                            "timeout": 20000})
    best: dict = {}
    for row in connect.rows(answer, "results", "bindings"):
        celex, form, item, title, day = (_value(row, name) for name in ("celex", "type", "item", "title", "date"))
        number, place = _CELEX.match(celex), _ITEM.match(item)
        if number is None or place is None or form not in FORMS:
            continue
        sector, kind, version = number.groups()
        # Of the consolidated texts of one act, the newest.
        key = celex.split("-")[0]
        order = (version or "", -FORMS.index(form))
        if key in best and best[key][0] >= order:
            continue
        what = {"0": "consolidated text", "3": "EU act as first published, without later amendments"}.get(sector, "EU document")
        found = connect.item(url="https://" + place.group(1), title=title.replace("#", " "), day=day,
                             description="%s, CELEX %s" % (what, celex))
        rank = 0 if kind in ("R", "L") else 1 if kind in ("D", "CJ") else 2
        best[key] = (order, (rank, len(title), sector), found)
    return [found for _order, _rank, found in sorted(best.values(), key=lambda value: value[1])]


def _value(row: dict, name: str) -> str:
    cell = row.get(name)
    value = cell.get("value") if isinstance(cell, dict) else None
    return value if isinstance(value, str) else ""
