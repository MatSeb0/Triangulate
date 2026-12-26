"""data.europa.eu: the datasets of the public bodies of Europe, gathered from the national portals. Every word is
asked; a country that the query names becomes a filter. A shorter query is tried only when Europe or one of its
countries is named: else a question on another place would get European data. The address is the record of the
dataset, with its description and the links to its files: the portal's page is empty without a browser."""

from __future__ import annotations

import json
import re
import unicodedata
from urllib.parse import quote

import connect

RECORD = "https://data.europa.eu/api/hub/search/datasets/"
MAX_WORDS = 6
SHORTER = (3,)

# The names of a country and of its people, whole, in English and Spanish, without accents; not the names of other things
# and places that hold them.
COUNTRIES = {
    "at": r"austrian?s?|austriac[oa]s?", "be": r"belgium|belgians?|belgica|belgas?", "bg": r"bulgarian?s?|bulgar[oa]s?",
    "hr": r"croatian?s?|croacia|croatas?", "cy": r"cyprus|cypriots?|chipre|chipriotas?",
    "cz": r"czechs?|czechia|chequia|chec[oa]s?", "dk": r"denmark|danish|dinamarca|(?<!great )danes(?:as?|es)?",
    "ee": r"estonian?s?|estoni[oa]s?", "fi": r"finland|finnish|finlandia|finlandes(?:as?|es)?",
    "fr": r"france|french(?! guiana| polynesia)|francia|(?<!guayana )frances(?:as?|es)?",
    "de": r"germany|germans?|alemania|aleman(?:as?|es)?", "gr": r"greece|greeks?|grecia|grieg[oa]s?",
    "hu": r"hungary|hungarians?|hungria|hungar[oa]s?",
    "ie": r"(?<!northern )ireland|irish|(?<!del norte )irlanda(?! del norte)|"
    r"irlandes(?:as?|es)?", "it": r"italy|italians?|italia|italian[oa]s?", "lv": r"latvian?s?|letonia|leton(?:as?|es)?",
    "lt": r"lithuanian?s?|lituan(?:ia|[oa]s?)", "lu": r"luxembourg|luxemburgo", "mt": r"malta|maltes(?:e|as?|es)?",
    "nl": r"netherlands|dutch|holland|paises bajos|holanda|holandes(?:as?|es)?|neerlandes(?:as?|es)?",
    "pl": r"poland|polonia|polac[oa]s?", "pt": r"portugal|portuguese|portugues(?:as?|es)?",
    "ro": r"romanian?s?|rumania|ruman[oa]s?", "sk": r"slovakian?s?|slovaks?|eslovaquia|eslovac[oa]s?",
    "si": r"slovenian?s?|slovenes?|eslovenia|esloven[oa]s?",
    "es": r"spain|spanish(?! flu| language)|(?<!gripe )espan(?:a|ol|olas?|oles)",
    "se": r"sweden|swedish|suecia|suec[oa]s?",
    "no": r"norway|norwegians?|noruega|norueg[oa]s?", "ch": r"switzerland|swiss|suiza|suiz[oa]s?",
    "is": r"iceland|icelandic|islandia|islandes(?:as?|es)?",
    "gb": r"united kingdom|great britain|britain|british(?! columbia)|(?<!new )england|(?<!nova )scotland|scottish|"
    r"(?<!south )wales|northern ireland|irlanda del norte|reino unido|britanic[oa]s?",
    "ua": r"ukraine|ukrainians?|ucrania|ucranian[oa]s?"}
_EUROPE = r"european union|union europea|europ\w*|eu|ue"
# The map services of a dataset are listed as datasets of their own, with nothing to read.
_SERVICE = re.compile(r"\b(?:WMS|WFS|WMTS|Atom)\b")
_LETTERS = re.compile(r"[^\W_]+")


def search(ask, query: str, n: int):
    text = _fold(query)
    named = [code for code, names in COUNTRIES.items() if re.search(r"\b(?:%s)\b" % names, text)]
    places = r"\b(?:%s)\b" % "|".join([*COUNTRIES.values(), _EUROPE])
    europe = bool(named) or re.search(places, text) is not None
    asked = connect.words(" ".join(_LETTERS.findall(re.sub(places, " ", text))))
    titles: set = set()
    for size in dict.fromkeys(min(size, len(asked)) for size in (MAX_WORDS,) + (SHORTER if europe else ())):
        if size < (1 if named else 2):
            return
        params = {"q": " AND ".join(asked[:size]), "filter": "dataset", "limit": n * 2,
                  "includes": "id,title,issued,modified,country,publisher"}
        if named:
            params["facets"] = json.dumps({"country": named})
        for row in connect.rows(ask("search", params), "result", "results"):
            title = _title(row.get("title"))
            # One dataset is often listed once per year or per format, with one title.
            if isinstance(row.get("id"), str) and title and title not in titles and not _SERVICE.search(title):
                titles.add(title)
                yield connect.item(url=RECORD + quote(row["id"], safe=""), title=title,
                                   day=row.get("modified") or row.get("issued"), description=_facts(row))
        if len(titles) >= n // 2:
            return


def _fold(text: str) -> str:
    """Small letters without accents."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


def _title(titles: object) -> str | None:
    if not isinstance(titles, dict):
        return None
    if isinstance(titles.get("en"), str) and titles["en"]:
        return titles["en"]
    return next((text for text in titles.values() if isinstance(text, str) and text), None)


def _facts(row: dict) -> str:
    names = [value.get(name) for value, name in ((row.get("country"), "label"), (row.get("publisher"), "name"))
             if isinstance(value, dict)]
    return ", ".join(["dataset"] + [name for name in names if isinstance(name, str)])
