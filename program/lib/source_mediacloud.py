"""Media Cloud, an archive of the news of the world for research, asked with the key of an account; without the key nothing is sent. It gives the
title, the day and the address of a story, never its text, the last ones first. Long articles hold any two words, so one of the two that name the
subject has to be in the title. A search wants dates and collections: the last two years, or those that the query names; the national press of the
country that it names, when it is written in a language of that country, and then that of some countries of the language. An account has two searches
a minute, and one takes up to half a minute, so a query is two requests at most. Many newspapers print the same text: one story stays of each site
and of each title."""

from __future__ import annotations

import re
import unicodedata
from datetime import date

import apis
import connect

KEY = ("header", "Authorization", "Token ")
KEY_ENV = "MEDIACLOUD_API_KEY"
WORDS = 3                                  # the service asks for every word
REQUESTS = 2
YEARS = 2
ENOUGH = 3                                 # stories that make a second request needless
MOST_COLLECTIONS = 4                       # with fifteen the service does not answer in half a minute
# The national collection of a country, from sources/data/country-collections.json of the service; the languages of its press; its names.
COUNTRIES = (
    (34412234, "en", "united states|usa|estados unidos|eeuu"), (34412476, "en", "united kingdom|uk|britain|reino unido"),
    (34412118, "en hi", "india"), (34412282, "en", "australia"), (34411583, "en fr", "canada"), (34412271, "en", "ireland|irlanda"),
    (34412098, "en", "new zealand|nueva zelanda"), (34412238, "en", "south africa|sudafrica"), (38376341, "en", "nigeria"),
    (34412126, "en", "kenya|kenia"),
    (34412272, "en ur", "pakistan"), (34412313, "en", "philippines|filipinas"), (34412474, "en", "singapore|singapur"),
    (34412356, "es", "spain|espana"), (34412427, "es", "mexico"), (34412043, "es", "argentina"), (34412358, "es", "colombia"),
    (34412295, "es", "chile"), (34412158, "es", "peru"), (34412117, "es", "uruguay"), (34412480, "es", "paraguay"), (34412045, "es", "bolivia"),
    (34412279, "es", "ecuador"), (34412387, "es", "venezuela"), (34412184, "es", "cuba"), (34412257, "pt", "brazil|brasil"),
    (34412337, "pt", "portugal"), (34412146, "fr", "france|francia"), (34412298, "fr nl", "belgium|belgique|belgica"),
    (34411591, "de fr it", "switzerland|schweiz|suisse|suiza"), (34412409, "de", "germany|deutschland|alemania"),
    (34412245, "de", "austria|osterreich"), (34412372, "it", "italy|italia"), (34412382, "nl", "netherlands|nederland|paises bajos"),
    (34412223, "sv", "sweden|sverige|suecia"), (34412171, "no", "norway|norge|noruega"), (34412412, "da", "denmark|danmark|dinamarca"),
    (34412208, "fi", "finland|suomi|finlandia"), (34412416, "pl", "poland|polska|polonia"), (34412292, "cs", "czech republic|czechia|cesko"),
    (34412252, "hu", "hungary|magyarorszag|hungria"), (34412235, "ro", "romania|rumania"), (34412477, "el", "greece|grecia"),
    (34412131, "tr", "turkey|turkiye|turquia"), (34412232, "ru", "russia|rusia"), (38381103, "uk ru", "ukraine|ucrania"),
    (34412391, "he en", "israel"), (34412471, "ar", "egypt|egipto"), (34412050, "ar", "saudi arabia|arabia saudita"), (34412343, "ar", "lebanon|libano"),
    (34412284, "fa", "iran"), (34412392, "id", "indonesia"), (34412246, "vi", "vietnam"), (34412328, "th", "thailand|tailandia"),
    (34412056, "ja", "japan|japon|日本"), (34412127, "ko", "south korea|corea del sur|한국"), (34412193, "zh", "china|中国"), (34412361, "zh", "taiwan|台灣|台湾"),
    (34412306, "zh en", "hong kong|香港"))
# When the language is not said: the United States, the United Kingdom, Spain and Mexico.
ANY = (34412234, 34412476, 34412356, 34412427)
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")


def wants(query: str) -> bool:
    return bool(connect.subject(query))


def search(ask, query: str, n: int):
    if not ask.client.env.has_env(KEY_ENV):
        raise connect.Stop(apis._result("refused"))
    asked = [word.casefold() for word in connect.subject(query)]
    sites: set = set()
    titles: set = set()
    dates = _dates(query, ask.client.env.now().date())
    for collections, words in _searches(query, (ask.language or "").split("-")[0].lower())[:REQUESTS]:
        answer = ask("stories", {"q": words, **dates, "cs": ",".join(map(str, collections)), "page_size": connect.MAX_ROWS})
        # First the titles with more of the words; the order of the service, the last first, decides among equals.
        for row in sorted(connect.rows(answer, "stories"), key=lambda row: -connect.shared(asked, row.get("title"))):
            site, title = row.get("media_name"), row.get("title")
            if connect.shared(asked, title) and isinstance(site, str) and site not in sites and _bare(title) not in titles:
                sites.add(site)
                titles.add(_bare(title))
                yield connect.item(url=row.get("url"), title=title, day=row.get("publish_date"),
                                   description="news story of %s, language: %s. Its text is not given here" % (site, row.get("language")))
        if len(sites) >= min(n, ENOUGH):
            break


def _searches(query: str, language: str) -> list:
    """The collections and the words of each request. The press of a country seldom says its name in a title, so there it is not asked."""
    found = []
    bare = connect.plain(query)                   # as long as the query, whose accents the service does need
    for collection, languages, names in COUNTRIES:
        ours = not language or language in languages.split()
        named = re.search(r"(?<![^\W_])(?:%s)(?![^\W_])" % names, bare, re.IGNORECASE) if ours else None
        rest = connect.subject(query[:named.start()] + " " + query[named.end():]) if named else []
        if rest:
            found.append(([collection], _asked(rest[:WORDS])))
    press = [collection for collection, languages, _names in COUNTRIES if language in languages.split()][:MOST_COLLECTIONS]
    for text in connect.shorter(" ".join(connect.subject(query)), (WORDS, WORDS - 1)):
        found.append((press or list(ANY), _asked(text.split()) + (" AND language:" + language if press else "")))
    return found


def _asked(words: list) -> str:
    """One of the first two words, which name the subject, in the title, and all of them in the story."""
    said = ['"%s"' % word for word in words]
    return " AND ".join(["article_title:(%s)" % " OR ".join(said[:2]), *said])


def _dates(query: str, today: date) -> dict:
    years = [year for year in map(int, _YEAR.findall(query)) if year <= today.year]
    if not years:
        return {"start": "%d-%02d-01" % (today.year - YEARS, today.month), "end": today.isoformat()}
    return {"start": "%d-01-01" % min(years), "end": min(date(max(years), 12, 31), today).isoformat()}


def _bare(title: str) -> str:
    """The first letters of a title, by which it is known in the newspapers that print the same text and add their name. Chinese and Japanese say
    in fourteen what others say in forty."""
    letters = "".join(sign for sign in unicodedata.normalize("NFKC", title).casefold() if sign.isalnum())
    return letters[:14 if any("\u3040" <= sign <= "\u9fff" for sign in letters[:14]) else 40]
