"""Tests of program/lib/source_eurlex.py. Every document here is invented."""

from __future__ import annotations

import re

from support.source_case import SourceCase


def row(celex: str, title: str, form: str = "xhtml", day: str = "2025-03-04", item: str | None = None) -> dict:
    item = item or "http://publications.europa.eu/resource/cellar/%s.0006.03/DOC_1" % celex.lower()[:5].replace("r",
        "a")
    values = {"celex": celex, "type": form, "item": item, "title": title, "date": day}
    return {name: {"type": "literal", "value": value} for name, value in values.items()}


def answer(*rows) -> dict:
    return {"head": {}, "results": {"bindings": list(rows)}}


class TestEurLex(SourceCase):
    ID = "eur-lex"

    def test_acts_then_cases_with_the_newest_consolidated_text(self):
        self.answer("sparql", answer(
            row("32025D0011", "Decision on reefs"), row("32025R0010", "Regulation on reefs", "pdf",
                                                        item="http://publications.europa.eu/resource/cellar/aa.01/DOC_1"),
            row("32025R0010", "Regulation on reefs", item="http://publications.europa.eu/resource/cellar/aa.03/DOC_1"),
            row("02025R0010-20260101", "Regulation on reefs",
                item="http://publications.europa.eu/resource/cellar/bb.03/DOC_1"),
            row("02025R0010-20260909", "Regulation on reefs",
                item="http://publications.europa.eu/resource/cellar/cc.03/DOC_1")),
            answer(row("62025CJ0001", "Judgment.#Reefs v Commission",
                       item="http://publications.europa.eu/resource/cellar/dd.03/DOC_1")))
        items = self.ask("reefs protection").items
        self.assertEqual([(found["url"].split("/")[-2], found["description"]) for found in items], [
            ("cc.03", "consolidated text, CELEX 02025R0010-20260909"), ("aa.03",
                "EU act as first published, without later amendments, CELEX 32025R0010"),
            (items[2]["url"].split("/")[-2], "EU act as first published, without later amendments, CELEX 32025D0011"), ("dd.03",
                "EU document, CELEX 62025CJ0001")])
        self.assertEqual((items[3]["title"], items[3]["date"]), ("Judgment. Reefs v Commission", "2025-03-04"))
        self.assertTrue(all(found["url"].startswith("https://publications.europa.eu/resource/cellar/") for found in items))

    def test_what_is_left_out(self):
        """A correction, a summary, another host and a form that cannot be read."""
        self.answer("sparql", answer(
            row("32025R0010R(01)", "a"), row("62025CJ0001_RES", "b"), row("32025R0012", "c",
                item="https://evil.example.org/DOC_1"),
            row("32025R0013", "d", "fmx4"), {"celex": "text"}, {}))
        self.assertEqual((self.ask("reefs protection").outcome, self.ask("reefs protection").items), ("ok", []))

    def test_no_word_breaks_the_query(self):
        """Only letters and digits, each word between quotes, reach the query."""
        self.answer("sparql", answer())
        self.ask('reefs\'" . } DELETE { ?s ?p ?o } AND NOT "x-ray" OR (coral\\')
        for sent in self.sent("sparql"):
            text = sent["query"][0]
            inside = text.split('bif:contains "')[1].split('"')[0]
            self.assertRegex(inside, r"^'\w+'(?: AND '\w+')+$")
            self.assertEqual((text.count("{"), text.count("}")), (2, 2))

    def test_english_first_then_any_language(self):
        self.answer("sparql", answer(), answer(), answer(row("32025R0010", "Reglamento de arrecifes")))
        self.assertEqual(len(self.ask("arrecifes coral").items), 1)
        self.assertEqual(["language/ENG" in sent["query"][0] for sent in self.sent("sparql")], [True, True, False])

    def test_fewer_words_only_for_a_query_on_the_union(self):
        for query, calls in (("coral reefs damage anchors bonds Texas", 3), ("EU coral reefs damage anchors bonds",
            9), ("EU law", 0),
                             ("reefs", 0)):
            with self.subTest(query=query):
                self.use(self.source)
                self.answer("sparql", answer())
                self.assertEqual(self.ask(query).items, [])
                self.assertEqual(len(self.t.requests), calls)
                self.assertFalse(any("'EU'" in sent["query"][0] for sent in self.sent("sparql")))

    def test_the_number_of_an_act_finds_the_act(self):
        for query, numbers in (
                ("Regulation (EU) 2016/679", ["32016R0679"]), ("Directive 2019/790 copyright", ["32019L0790"]),
                ("Directive 95/46/EC", ["31995L0046"]), ("Reglamento (UE) n.o 575/2013", ["32013R0575"]),
                ("Decisión 2010/48/CE", ["32010D0048"]), ("CELEX 32016R0679", ["32016R0679"]),
                ("62020CJ0319 consumers", ["62020CJ0319"])):
            with self.subTest(query=query):
                self.use(self.source)
                self.answer("sparql", answer(row(numbers[0], "The act itself")), answer())
                self.assertEqual(self.ask(query, n=3).items[0]["description"], (
                    "EU document, CELEX " if numbers[0][0] == "6" else "EU act as first published, without later amendments, CELEX ") + numbers[0])
                sent = self.sent("sparql")[0]["query"][0]
                self.assertIn("VALUES ?celex { %s }" % " ".join(
                    '"%s"^^<http://www.w3.org/2001/XMLSchema#string>' % number for number in numbers), sent)
                self.assertNotIn("bif:contains", sent)

    def test_the_words_beside_a_number_are_asked_too(self):
        self.answer("sparql", answer(row("32019L0790", "Directive on copyright")), answer())
        self.ask("Directive 2019/790 copyright market")
        self.assertIn("'copyright' AND 'market'", self.sent("sparql")[1]["query"][0])

    def test_a_fraction_is_no_act(self):
        for query in ("reefs open 24/7", "coral season 2019/2020"):
            with self.subTest(query=query):
                self.use(self.source)
                self.answer("sparql", answer())
                self.ask(query)
                self.assertFalse(any("VALUES" in sent["query"][0] for sent in self.sent("sparql")))

    def test_an_empty_place_goes_to_the_next_act(self):
        acts = [row("32025R001%d" % k, "Regulation on reefs %d" % k,
                    item="http://publications.europa.eu/resource/cellar/a%d.03/DOC_1" % k) for k in range(5)]
        case = row("62025CJ0001", "Judgment", item="http://publications.europa.eu/resource/cellar/dd.03/DOC_1")
        for others, last in ((answer(), "EU act as first published, without later amendments, CELEX 32025R0012"),
                             (answer(case), "EU document, CELEX 62025CJ0001")):
            self.use(self.source)
            self.answer("sparql", answer(*acts), others)
            items = self.ask("reefs protection", n=3).items
            self.assertEqual([len(items), items[-1]["description"]], [3, last])

    def test_a_matched_act_leaves_the_title_words(self):
        """Else any directive with EC in its title would fill the places beside Directive 95/46/EC."""
        for query, titles in (("Directive 95/46/EC", []), ("Reglamento UE 2016/679", []), ("GDPR 2016/679", []),
                              ("CELEX 32016R0679 EU", []), ("Directive 95/46/EC personal data", ["personal", "data"])):
            with self.subTest(query=query):
                self.use(self.source)
                self.answer("sparql", answer(row("31995L0046", "The act")), answer())
                self.assertEqual(len(self.ask(query, n=3).items), 1)
                words = [re.findall(r"'(\w+)'", sent["query"][0]) for sent in self.sent("sparql")[1:]]
                self.assertEqual(words[:1], [titles] if titles else [])

    def test_an_act_that_is_not_there_keeps_its_name_in_the_words(self):
        self.answer("sparql", answer())
        self.ask("Directive 2019/9999 copyright")
        self.assertIn("'Directive' AND 'copyright'", self.sent("sparql")[2]["query"][0])

    def test_which_part_of_the_number_is_the_year(self):
        for query, numbers in (
                ("Regulation (EC) 1987/2006", ["32006R1987"]), ("Regulation (EC) No 2006/2004", ["32004R2006"]),
                ("Regulation 1987/2006", ["32006R1987"]), ("Regulation (EEC) No 1408/71", ["31971R1408"]),
                ("Regulation (EU) 2015/2016", ["32015R2016"]), ("Regulation (EU) No 1999/2013", ["32013R1999"]),
                ("Regulation (EC) 2016/679", ["32016R0679"]), ("Directive 2000/1987/EC", ["32000L1987"]),
                ("Decision 1982/2006/EC", ["32006D1982", "31982D2006"]), ("Reglamento UE 2016/679", ["32016R0679"]),
                ("GDPR 2016/679", ["32016R0679", "32016L0679", "32016D0679"]),
                ("AI Act 2024/1689", ["32024R1689", "32024L1689", "32024D1689"]),
                ("FIFA 2019/2020", []), ("COVID 2020/21", []), ("EU 2019/2020 season", []), ("reefs 2016/679", [])):
            with self.subTest(query=query):
                self.assertEqual(self.source.module._numbers(query)[0], numbers)
