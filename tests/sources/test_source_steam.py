"""Tests of program/lib/source_steam.py. Every game and review here is invented."""

from __future__ import annotations

import json

import connect
from support.source_case import SourceCase


def games(*named: tuple) -> dict:
    """The answer of the search of games: (number, name) or (number, name, kind)."""
    return {"response": {"metadata": {"total_matching_records": len(named)},
                         "store_items": [{"appid": one[0], "name": one[1], "type": one[2] if len(one) > 2 else 0} for one in named]}}


def review(number: int, words: str, *, author: dict | None = None, **changes) -> dict:
    return dict({"review": words, "timestamp_created": 1772610569, "voted_up": True, "votes_up": 12,
                 "author": dict({"steamid": "%017d" % number, "playtime_at_review": 605}, **(author or {}))}, **changes)


def reviews(*rows: dict) -> dict:
    return {"response": {"query_summary": {"num_reviews": len(rows)}, "reviews": list(rows)}}


NONE = games()


class TestSteam(SourceCase):
    ID = "steam"
    TEXT = "The fishing is slow and the lines break too often for my taste."

    def found(self, *rows: dict, query: str = "Reef Keeper fishing") -> list[str]:
        self.use(self.source)
        self.answer("games", games((70, "Reef Keeper")))
        self.answer("reviews", reviews(*rows), reviews())
        return [row["url"] for row in self.ask(query).items]

    def asked(self, endpoint: str) -> list[dict]:
        return [json.loads(row["input_json"][0]) for row in self.sent(endpoint)]

    def page(self, number: int) -> str:
        return "https://steamcommunity.com/profiles/%017d/recommended/70/" % number

    def test_a_review_is_told_with_its_hours_and_its_votes(self):
        self.answer("games", games((70, "Reef Keeper")))
        self.answer("reviews", reviews(review(1, self.TEXT, voted_up=False)))
        row = self.ask("Reef Keeper fishing").items[0]
        self.assertEqual((row["url"].rstrip("/"), row["title"], row["date"], row["description"]), (
            self.page(1).rstrip("/"), "Reef Keeper: review of a player", "2026-03-04",
            "review, does not recommend it, hours played: 10, helpful votes: 12. " + self.TEXT))

    def test_the_name_is_looked_for_with_fewer_words_each_time(self):
        self.answer("games", NONE, NONE, games((71, "Reef Keeper Soundtrack", 11), (72, "Reef Keeper Deluxe"), (70, "Reef Keeper")))
        self.answer("reviews", reviews())
        self.ask("Reef Keeper fishing lines break")
        self.assertEqual([row["search_term"] for row in self.asked("games")], ["Reef Keeper fishing lines", "Reef Keeper fishing", "Reef Keeper"])
        self.assertEqual([(row["appid"], row["filter"], row["languages"]) for row in self.asked("reviews")], [
            (70, 0, ["english"]), (70, 1, ["english"])])

    def test_the_longest_name_that_the_query_says_is_the_game(self):
        listed = games((70, "Reef Keeper"), (72, "Reef Keeper 3"), (71, "Reef Keeper\u2019s 2"), (73, "The Reef Keepers: Deep"))
        for query, number in (("Reef Keeper", 70), ("Reef Keepers 2", 71), ("Reef Keeper 3", 72), ("The Reef", 73)):
            with self.subTest(query=query):
                self.use(self.source)
                self.answer("games", listed)
                self.answer("reviews", reviews())
                self.ask(query)
                self.assertEqual({row["appid"] for row in self.asked("reviews")}, {number})

    def test_one_word_has_to_be_the_whole_name(self):
        for name, asked in (("Reef Island", 0), ("Reef", 2)):
            self.use(self.source)
            self.answer("games", NONE, games((70, name)))
            self.answer("reviews", reviews())
            self.assertEqual(self.ask("reef diving").items, [])
            self.assertEqual(len(self.sent("reviews")), asked)

    def test_the_reviews_come_in_the_language_of_the_query(self):
        self.answer("games", games((70, "Reef Keeper")))
        self.answer("reviews", reviews())
        self.ask(connect.Query("Reef Keeper pesca", "es-AR"))
        self.assertEqual(self.asked("reviews")[0]["languages"], ["spanish", "latam"])

    def test_what_is_dropped(self):
        rows = (review(1, "The music is lovely and the reef looks better than ever."), review(2, "fishing good"),
                review(3, "\u2611 Fishing \u2610 Mining \u2610 Farming, and many other boxes to tick"), review(4, self.TEXT))
        self.assertEqual(self.found(*rows), [self.page(4)])

    def test_the_name_alone_gives_the_reviews_in_their_order(self):
        self.assertEqual(self.found(review(1, "The music is lovely and the reef looks better than ever."), review(2, self.TEXT),
                                    query="Reef Keeper game reviews"), [self.page(1), self.page(2)])

    def test_a_row_of_another_form_costs_only_itself(self):
        odd = [review(2, self.TEXT, **{name: value}) for name, value in (
            ("review", None), ("timestamp_created", "x"), ("timestamp_created", 10 ** 30), ("votes_up", None))]
        odd += [review(2, self.TEXT, author={"steamid": "../7"}), review(2, self.TEXT, author={"playtime_at_review": None}),
                dict(review(2, self.TEXT), author=None)]
        self.assertEqual(self.found(*odd, {}, review(1, self.TEXT)), [self.page(1)])

    def test_an_answer_of_another_form_is_not_no_results(self):
        self.answer("games", {"response": {}})
        self.assertEqual(self.ask("Reef Keeper").outcome, "invalid-body")
        self.use(self.source)
        self.answer("games", games((70, "Reef Keeper")))
        self.answer("reviews", {"response": {}})
        self.assertEqual(self.ask("Reef Keeper").outcome, "invalid-body")
