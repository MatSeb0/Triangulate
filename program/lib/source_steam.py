"""Steam, reviews of a game by those who played it, each with the hours they had played. Two questions: which game the first words of the
query name, asked with fewer words until one answers, since the service wants every word in the name; and its reviews, first those that
others found helpful in the last year and then the latest. The service does not search inside the reviews: of the hundred that it gives,
those stay that hold the words of the query that are not in the name. Forms of little boxes to tick are left out: they tell nothing."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import connect

NAME_WORDS = (4, 3, 2, 1)
HELPFUL, RECENT = 0, 1
MIN_CHARS = 40
BOX = "\u2610"
PAGE = "https://steamcommunity.com/profiles/%s/recommended/%d/"
# What the service calls each language; without one, the reviews in English.
LANGUAGES = {"es": ["spanish", "latam"], "pt": ["portuguese", "brazilian"], "zh": ["schinese", "tchinese"], "fr": ["french"], "de": ["german"],
             "it": ["italian"], "ja": ["japanese"], "ko": ["koreana"], "ru": ["russian"], "pl": ["polish"], "tr": ["turkish"]}
# Words that say what is asked for and that a review does not hold.
_ASKED_FOR = frozenset("game games gameplay juego juegos player players steam".split())


def search(ask, query: str, n: int):
    game = _game(ask, query)
    if game is None:
        return
    number, name = game
    wanted = [word.casefold() for word in connect.subject(query)]
    asked = [word for word in wanted if word not in _ASKED_FOR and not set(_parts(word)) <= set(_parts(name))]
    languages = LANGUAGES.get((ask.language or "").split("-")[0], ["english"])
    seen: set = set()
    for order in (HELPFUL, RECENT):
        answer = ask("reviews", _input(appid=number, filter=order, day_range=365, num_per_page=100, purchase_type=1, languages=languages))
        found = filter(None, (_review(row, number, name, asked) for row in connect.rows(answer, "response", "reviews")))
        for _shared, item in sorted(found, key=lambda pair: -pair[0]):
            if item["url"] not in seen:
                seen.add(item["url"])
                yield item
        if len(seen) >= n:
            break


def _input(**values) -> dict:
    return {"input_json": json.dumps(values)}


def _parts(text: str) -> list:
    return re.findall(r"\w+", re.sub("['\u2019]", "", text.casefold()))


def _game(ask, query: str) -> tuple | None:
    """The number and the name of the game that the query starts with."""
    said = query.split()
    for count in dict.fromkeys(min(count, len(said)) for count in NAME_WORDS):
        typed = " ".join(said[:count])
        answer = ask("games", _input(search_term=typed, max_results=20, context={"language": "english", "country_code": "US"},
                                     data_request={"include_basic_info": True}))["response"]
        if not answer["metadata"]["total_matching_records"]:
            continue
        # The other kinds are soundtracks, demos and additions.
        games = [(row["appid"], row["name"]) for row in connect.rows(answer, "store_items")
                 if row.get("type") == 0 and type(row.get("appid")) is int and isinstance(row.get("name"), str)]
        whole = [game for game in games if set(_parts(typed)) <= set(_parts(game[1])) <= set(_parts(query))]
        if whole:
            return max(whole, key=lambda game: len(_parts(game[1])))
        # One word is in too many names to say which one is meant.
        near = [game for game in games if count > 1 and set(_parts(typed)) <= set(_parts(game[1]))]
        if near:
            return near[0]
    return None


def _review(row: dict, number: int, name: str, asked: list) -> tuple | None:
    """How many of the words asked a review holds, and the item; None for one that is not on them, tells nothing or has another form."""
    try:
        text, author = row["review"], row["author"]
        shared = connect.shared(asked, text)
        if len(text) < MIN_CHARS or BOX in text or shared < (len(asked) + 1) // 2 or re.match(r"[0-9]{17}\Z", author["steamid"]) is None:
            return None
        return shared, connect.item(
            url=PAGE % (author["steamid"], number), title="%s: review of a player" % name,
            day=datetime.fromtimestamp(row["timestamp_created"], timezone.utc).date().isoformat(),
            description="review, %s, hours played: %d, helpful votes: %d. %s" % (
                "recommends it" if row["voted_up"] else "does not recommend it", author["playtime_at_review"] // 60, row["votes_up"],
                connect.passage(text, asked)))
    except (KeyError, OverflowError, OSError, TypeError, ValueError):
        return None
