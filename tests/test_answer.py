"""answer.py: statements, objections and the final check. No network and no model."""
import json
import os
import random
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "program"))
import answer as A  # noqa: E402

PAGE = ("# Examplumab in early disease\n\nThe adjusted mean change from baseline at 18 months was 1.21 with examplumab and 1.66 with "
        "placebo.\nInfusion-related reactions occurred in 26.4% of the participants of the examplumab group.\n"
        "The committee said that “the size of the benefit is small” and that costs are high for every health system.\n")
OTHER = "The agency refused the first request in July 2024 because the harms were greater than the small effect that was observed.\n"
DRAFT = """# Examplumab

## Short answer

The change was 1,21 with the drug and 1,66 with placebo ([NEJM](https://a.org/x_(1))). According to Dr. Smith, it is little. No more is known.

## Detail

| Group | Change |
|---|---|
| Drug | 1,21 ([NEJM](https://a.org/x_(1))) |

- There were reactions in 26,4 % ([NEJM](https://a.org/x_(1))). The agency refused it in 2024 ([EMA](https://b.eu/no "title")).
- Another fact without a source.

## Sources

- [NEJM](https://a.org/x_(1))
  - "The adjusted mean change from baseline at 18 months was 1.21 with examplumab and 1.66 with placebo."
  - «Infusion-related reactions happened in 90% of all children who took part in another study»
- [EMA](https://b.eu/no)
  - “The agency refused the first request in July 2024 because the harms were greater”
"""


def store(run, pages):
    os.makedirs(os.path.join(run, "pages"), exist_ok=True)
    for n, (url, state, text) in enumerate(pages, 1):
        base = os.path.join(run, "pages", f"D-{n}")
        with open(base + ".json", "w", encoding="utf-8") as fh:
            json.dump({"address": url, "final_address": url, "title": "t", "published": None, "state": state,
                       "reason": None if state == "ok" else "http-404", "archived_at": None}, fh)
        with open(base + ".txt", "w", encoding="utf-8") as fh:
            fh.write(text)


def never(url):
    raise AssertionError("the page was in the store: " + url)


class Case(unittest.TestCase):
    def setUp(self):
        self.run_folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.run_folder)
        store(self.run_folder, [("https://a.org/x_(1)", "ok", PAGE), ("https://b.eu/no", "ok", OTHER)])
        self.pages = A.Pages(self.run_folder)

    def check(self, text, opener=never, language="es"):
        return A.final_check(text, self.run_folder, opener, language)


class Reading(Case):
    def test_statements(self):
        rows = A.statements(DRAFT, self.pages)
        self.assertEqual([s["part"] for s in rows], ["short"] * 3 + ["body"] * 4)
        self.assertEqual(rows[0]["urls"], ["https://a.org/x_(1)"])
        self.assertTrue(rows[1]["text"].startswith("According to Dr. Smith"))
        self.assertEqual(rows[3]["columns"], "| Group | Change |")
        self.assertEqual(rows[5]["urls"], ["https://b.eu/no"])
        self.assertEqual(len(rows[0]["quotes"]), 2)
        self.assertEqual(rows[0]["pages"], [{"url": "https://a.org/x_(1)", "state": "ok"}])

    def test_links_and_addresses(self):
        text = "a <https://c.org/a> y https://c.org/b_(z). ![i](https://c.org/i.png) [n](https://c.org/n)"
        found = {u: text[a:z] for a, z, u in A.links(text)}
        self.assertEqual(found["https://c.org/a"], "https://c.org/a>")
        self.assertEqual(found["https://c.org/b_(z)"], "https://c.org/b_(z)")
        self.assertEqual(found["https://c.org/n"], "[n](https://c.org/n)")
        self.assertEqual(A.key("https://arxiv.org/abs/2401.00001"), A.key("https://arxiv.org/pdf/2401.00001v1"))
        self.assertEqual(A.key("http://www.c.org/a/#x"), A.key("https://c.org/a"))

    def test_a_link_after_the_stop_stays_with_its_sentence(self):
        rows = A.statements("Es así. ([n](https://c.org/n)) Otra cosa distinta.", self.pages)
        self.assertEqual([len(s["urls"]) for s in rows], [1, 0])

    def test_source_list_without_heading_and_with_quotes_in_line(self):
        text = 'Uno ([a](https://a.org/1)).\n\n- [a](https://a.org/1): "he said "yes, of course" to all"\n- [b](https://a.org/2)\n  - "one long quote"; "another long quote"\n'
        self.assertEqual([q["quote"] for q in A.source_quotes(text)],
                         ['he said "yes, of course" to all', "one long quote", "another long quote"])
        for q in A.source_quotes(text):
            self.assertEqual(text[q["start"] + 1:q["end"] - 1], q["quote"])

    def test_a_source_with_its_name_before_its_link(self):
        text = ('Uno ([a](https://a.org/1)).\n\n## Fuentes\n\n- [b](https://a.org/2)\n  - "a quote of the second page"\n'
                '- Study A: [a](https://a.org/1)\n  - "a quote of the first page"\n- "a quote with its link" ([p. 3](https://a.org/3))\n')
        self.assertEqual([(q["url"][-1], q["quote"]) for q in A.source_quotes(text)],
                         [("2", "a quote of the second page"), ("1", "a quote of the first page")])
        headed = text.replace("- Study A: [a](https://a.org/1)", "### [a](https://a.org/1)\n")
        self.assertEqual([q["url"][-1] for q in A.source_quotes(headed)], ["2", "1"])
        alone = "Uno.\n\n## Fuentes\n\n- Study A: [a](https://a.org/1)\n  - \"a quote of the first page\"\n"
        self.assertEqual([q["quote"] for q in A.source_quotes(alone)], ["a quote of the first page"])
        body = "- Hubo reacciones ([a](https://a.org/1))\n- Otra cosa ([b](https://a.org/2))\n"
        self.assertEqual(A.source_lines(A.lines_of(body)), set())            # a list of facts is not the list of sources


class Objections(Case):
    def test_program(self):
        text = DRAFT.replace("- Another fact without a source.", "- Another fact ([c](https://c.org/1)).")
        rows = A.statements(text, self.pages)
        opened = A.program_objections(text, rows, self.pages, [], unread=[next(u for s in rows for u in s["urls"] if self.pages.state(u) == "ok")])
        self.assertEqual(sum("the program gave no text of it to the author" in o["problem"] for o in opened), 1 + sum(
            "the program gave no text of it to the author" in o["problem"] for o in A.program_objections(text, rows, self.pages, [])))
        got = A.program_objections(text, rows, self.pages, [])
        self.assertEqual(len(got), 3)
        self.assertIn("the program gave no text of it to the author", got[0]["problem"])
        self.assertIn("not on its page", got[1]["problem"])
        self.assertIn("nearest passage", got[1]["evidence"])
        self.assertIn("missing from the list", got[2]["problem"])

    def test_pages_that_copy_one_another(self):
        copy = "\n".join(f"Sentence number {n} of the report tells that {n * 7} persons were counted in the province of that year." for n in range(12))
        store(self.run_folder, [("https://a.org/1", "ok", copy), ("https://b.org/2", "ok", copy + "\nRead more."),
                                ("https://c.org/3", "ok", OTHER)])
        pages = A.Pages(self.run_folder)
        text = "A ([1](https://a.org/1)). B ([2](https://b.org/2)). C ([3](https://c.org/3))."
        got = A.origins(A.statements(text, pages), pages)
        self.assertEqual([sorted(g["urls"]) for g in got], [["https://a.org/1", "https://b.org/2"]])

    def test_checkers(self):
        rows = A.statements(DRAFT, self.pages)
        got = A.numbered(A.checker_objections(
            rows, self.pages, facts={"facts": [{"sentence": "There were reactions in 26,4 %", "verdict": "wrong", "problem": "p", "url": "https://a.org/x_(1)",
                                                "quote": "words that no page has at all here", "serious": True}]},
            gaps={"gaps": [{"missing": "m", "why_it_matters": "w"}, {"missing": "grave", "serious": True}]}))
        self.assertEqual([o["from"] for o in got], ["gaps"] * 2 + ["facts"])
        self.assertIn("grave", got[0]["problem"])
        self.assertEqual(got[2]["statements"], ["S-005"])
        self.assertIn("did not find", got[2]["evidence"])
        self.assertIn("## On this sentence\n" + rows[4]["text"] + "\n\nO-03 (facts) Serious. This is wrong. p", A.objections_text(got, rows))

    def test_figures_that_no_page_shows(self):
        def loose(text, sums=()):
            got = A.loose_figures(A.statements(text, pages), pages, list(sums))
            return got[0]["evidence"].split("\n") if got else []

        pages = A.Pages(self.run_folder)
        page = {"state": "ok", "final_address": None, "table": False}
        pages.add(dict(page, address="https://p.org/1", text="It costs $1.234,50 or 4300 in cash, 37,46 % less, in 2019."), "D-p1")
        pages.add(dict(page, address="https://p.org/2", text="The basket was 1,697,128 pesos."), "D-p2")
        link = " ([p](https://p.org/1))."
        for said in ("It costs 1,234.50", "It costs 1234.5", "About 37 % less", "It is 37.5 % less", "It costs 4.300", "Of 12 people in 2026", "It is well made"):
            self.assertEqual(loose(said + link), [], said)
        self.assertEqual(loose("It costs 5.227" + link), ['- "It costs 5.227": 5.227'])
        self.assertEqual(loose("It costs 5.227" + link, ["a = 4300 * 1.2156 = 5227.08"]), [])
        for sums in ("cost = 5227", "error in '5,227 * 3': write 1234.5 or 5227", "5227 = 5227"):         # only given to it, or an example
            self.assertEqual(len(loose("It costs 5.227" + link, [sums])), 1, sums)
        self.assertIn("1.697.128 (it stands on https://p.org/2)", loose("The basket was 1.697.128" + link)[0])
        found = "shop: ok, 2 results.\n1. A thing\n   https://p.org/1\n   ARS 45212.30 | 4.8 of 5\n2. Other\n   https://p.org/9\n   ARS 777.10"
        self.assertEqual([len(A.loose_figures(A.statements(said + link, pages), pages, [], [found])) for said in ("At $45.212,30, 4,8 of 5", "At $777,10")], [0, 1])
        self.assertEqual(loose("It costs 5.227."), [])                                             # without a link another check speaks
        self.assertEqual(loose("It costs 5.227 ([no](https://not-opened.org/1))."), [])
        pages.add(dict(page, address="https://p.org/3", text="Pay in 12 parts. 1\u2019299 or 45 800 m2, 37.5 m2. " + "100 101 102 " * 60 + "9" * 400), "D-p3")
        other = " ([p](https://p.org/3))."
        for said, right in (("$12.000", False), ("$45.800", True), ("$1.299", True), ("Has 45.800m2 and 37,5m2", True), ("It was 100 on 27 December 2026", True),
                            ("Seen the 27 de diciembre de 2026 and 27/12/2026 and 2026-12-27", True), ("On December 27, 2026", True), ("Some 27", False)):
            self.assertEqual(loose(said + other) == [], right, said)
        self.assertEqual(len(loose("\n\n".join(f"It costs {n}.227" + link for n in range(20, 99)))), A.LOOSE + 1)

    def test_facts_that_decide(self):
        rows = A.statements(DRAFT, self.pages)
        got = A.checker_objections(rows, self.pages, facts={"facts": [
            {"sentence": "There were reactions in 26,4 %", "verdict": "holds", "problem": "none"},
            {"sentence": "There were reactions in 26,4 %", "verdict": "Incomplete", "problem": "Only of the first dose.", "change": "say it",
             "url": "https://a.org/x_(1)", "quote": "Infusion-related reactions occurred in 26.4% of the participants"},
            {"sentence": "A sentence that the draft has not got at all", "verdict": "old", "problem": "It is 2.", "serious": True},
            {"sentence": "The agency refused it in 2024", "verdict": "wrong"}, {"verdict": "strange", "problem": "x"}, {}]})
        self.assertEqual([(o["from"], o["statements"], o["evidence"]) for o in got], [("facts", [], ""), ("facts", ["S-005"], "")])
        self.assertEqual(got[0]["problem"], 'Serious. This is no longer so. It is 2. About: "A sentence that the draft has not got at all"')
        self.assertEqual(got[1]["problem"], "This is true, and without what follows it misleads. Only of the first dose. Proposed change: say it")

    def test_a_fact_that_does_not_hold_is_told_without_more_words(self):
        """The verdict says it all, or the page and its quote do: the form asked for lets the rest be empty."""
        rows = A.statements(DRAFT, self.pages)
        given = {"sentence": "There were reactions in 26,4 %", "problem": "", "change": ""}
        got = A.fact_objections(rows, self.pages, [dict(given, verdict="unproved"), dict(
            given, verdict="wrong", url="https://a.org/x_(1)", quote="Infusion-related reactions occurred in 26.4% of the participants")])
        self.assertEqual([o["problem"] for o in got], ["No page that was opened shows this.", "This is wrong."])

    def test_the_words_that_a_reviewer_meant_are_told_when_they_are_not_exactly_a_sentence(self):
        rows = A.statements("## Detail\n\n" + "\n".join(f"- The sentence number {n} tells the price of the thing {n}." for n in range(9)), self.pages)
        self.assertEqual(len(rows), 9)

        def told(sentence):
            return A.fact_objections(rows, self.pages, [{"sentence": sentence, "verdict": "wrong", "problem": "no"}])[0]

        self.assertNotIn("About", told(rows[3]["text"])["problem"])
        self.assertNotIn("About", told("**" + rows[3]["text"].lstrip("- ") + "**")["problem"])
        self.assertNotIn("About", told(rows[3]["text"] + " " + rows[4]["text"])["problem"])
        self.assertIn("thing 8", told(" ".join(r["text"] for r in rows))["problem"])        # it lands on the first four
        near = told("The sentence number 3 tells the colour of the thing 3.")                 # and this one, on the most similar
        self.assertEqual((near["statements"], "colour" in near["problem"]), ([rows[3]["id"]], True))

    def test_a_reply_in_a_slightly_different_form_says_the_same(self):
        rows = A.statements(DRAFT, self.pages)
        fact = {"sentence": "There were reactions in 26,4 %", "verdict": "wrong", "problem": "a; 7", "serious": True, "url": "https://a.org/x_(1)"}
        got = [A.fact_objections(rows, self.pages, [dict(fact, **odd)]) for odd in (
            {}, {"serious": "true"}, {"problem": ["a", 7]}, {"url": ["https://a.org/x_(1)", "https://b.org"]}, {"verdict": "Wrong."})]
        self.assertEqual(got, [got[0]] * 5)
        self.assertTrue(got[0][0]["problem"].startswith("Serious. This is wrong. a; 7"))
        left = A.left_objections(rows, self.pages, [{"what": 14, "against": "True"}])
        self.assertEqual(left[0]["problem"], "You had this before you, and it goes against the answer: 14")

    def test_what_the_author_had_and_left_out(self):
        rows = A.statements(DRAFT, self.pages)
        got = A.checker_objections(rows, self.pages, left_out=[
            {"left_out": [{"what": "the price", "why": "it decides", "url": "https://a.org/x_(1)", "quote": "costs are high for every health system"},
                          {"what": "other", "url": "https://a.org/x_(1)", "quote": "words that no page has at all here"}, {"why": "without what"}]},
            {"left_out": [{"what": "a refusal", "sentence": "The agency refused it in 2024", "against": True, "serious": True, "url": "https://new.org/1"}]}])
        self.assertEqual([(o["from"], o["statements"]) for o in got], [("left out", ["S-006"]), ("left out", []), ("left out", [])])
        self.assertEqual(got[0]["problem"], "Serious. You had this before you, and it goes against the answer: a refusal")
        self.assertIn("that page was not opened", got[0]["evidence"])
        self.assertEqual((got[1]["problem"], got[1]["evidence"]), (
            "You had this before you, and the answer does not say it: the price Why it matters: it decides", ""))
        self.assertIn("did not find", got[2]["evidence"])

    def test_the_objections_of_a_sentence_stand_together(self):
        rows = A.statements(DRAFT, self.pages)
        items = [A.objection("gaps", [], "g"), A.objection("a", ["S-005"], "b"), A.objection("a", ["S-006", "S-001"], "two"), A.objection("c", ["S-005"], "Serious. d"),
                 A.objection("e", ["S-001"], "f"), A.objection("gaps", [], "Serious. h"), A.objection("i", ["S-999"], "lost")]
        got = A.numbered(A.in_order(items, rows))
        self.assertEqual([o["problem"] for o in got], ["f", "two", "Serious. d", "b", "Serious. h", "g", "lost"])
        text = A.objections_text(got, rows)
        self.assertEqual([text.count(rows[n]["text"]) for n in (0, 4, 5)], [2, 1, 1])        # the first, alone and beside another
        self.assertEqual([line for line in text.split("\n") if line.startswith("## ")], [
            "## On this sentence", "## On these sentences", "## On this sentence", "## On the whole answer"])
        first, both = rows[0]["id"], [rows[0]["id"], rows[1]["id"]]
        text = A.objections_text(A.numbered(A.in_order([A.objection("a", ids, "x") for ids in ([first], both, [first], both)], rows)), rows)
        self.assertEqual((text.count("## On this sentence"), text.count("## On these sentences")), (1, 1))
        self.assertEqual(A.objections_text([], rows), "")

    def test_the_points_that_an_answer_has_to_settle(self):
        value = {"needs": [{"need": " how\nmuch ", "why": "it pays"}, {"need": ""}, "x", {"why": "alone"}, {"need": "when", "url": "https://a.org/1"}]}
        got = A.points(value, "needs", "need")
        self.assertEqual(A.points_text("Mine", got), "Mine:\n1. how much Why: it pays\n2. when See: https://a.org/1")
        self.assertEqual((A.points_text("", got)[:6], A.points_text("Mine", [])), ("1. how", ""))
        for wrong in ({}, None, [], {"needs": "x"}, {"needs": None}):
            self.assertEqual(A.points(wrong, "needs", "need"), [])

    def test_read_json(self):
        good = {"results": [{"id": "S-001"}]}
        for text in (json.dumps(good), "Here {it} is:\n```json\n" + json.dumps(good, indent=2) + "\n```\nDone."):
            self.assertEqual(A.read_json(text, "results"), good)
        for text in ("", "no", '{"results": [', '{"other": []}', '{"results": "x"}', "{" * 5000,
                     '{"results": ["S-001 supported", "S-002"]}'):                            # it is not an empty list: it cannot be read
            with self.assertRaises(ValueError):
                A.read_json(text, "results")
        self.assertEqual(A.read_json('{"results": []}', "results"), {"results": []})
        self.assertEqual(A.read_json('{"results": ["x", {"id": "S-001"}]}', "results"), good)

    def test_the_last_block_of_an_answer_keeps_its_end(self):
        steps = "1. Run:\n\n   ```sh\n   ls\n   ```\n\n2. ```sh\n   chrt -p 1\n   ```"
        for answer in (steps, "Text.\n\n> ```\n> ls\n> ```\n\n```\nx\n```"):
            for reply in (answer + "\n\n=====OBJECTIONS=====\nO-01 | corrected | x", answer + "\n\n```\n=====OBJECTIONS=====\nO-01 | corrected | x\n```"):
                with self.subTest(reply=reply):
                    self.assertEqual(A.split_correction(reply)[0], answer)

    def test_an_answer_in_a_fence_of_code(self):
        inside = "## Short answer\n\nRun this:\n\n```\nls\n```\n\nIt lists.\n\n## Sources\n\n- [a](https://a.org/1)"
        between = "# install it\npip install x\n```\n\n%s\n\n```\nx --go" % inside
        for text, wanted in (("```markdown\n" + inside + "\n```\n", inside), ("```\n" + inside + "\n```", inside), (inside, inside),
                             ("````markdown\n" + inside + "\n````", inside), ("~~~md\n" + inside + "\n~~~\n", inside),
                             ("```markdown\n" + inside.replace("```\nls", "```bash\nls") + "\n```", inside.replace("```\nls", "```bash\nls")),
                             *((t, t) for t in ("```\n" + between + "\n```", "```markdown\n" + between + "\n```", "```\nls\n```\n\nIt lists.\n\n```\nls -l\n```"))):
            self.assertEqual(A.unfenced(text), wanted)
        mark = "\n=====OBJECTIONS=====\nO-01 | corrected | x\n"
        for reply in (inside + mark, "```markdown\n" + inside + "\n```" + mark, "```markdown\n" + inside + mark + "```", "````md\n" + inside + mark + "````",
                      "```markdown\n" + inside + "\n```\n\n```" + mark + "```", inside + "\n\n```" + mark + "```"):
            text, replies = A.split_correction(reply)
            self.assertEqual((text, [r["id"] for r in replies]), (inside, ["O-01"]))

    def test_correction(self):
        lines = "O-01 | corrected | x\n- **O-02** | kept | y | z\n"
        for mark in ("\n=====OBJECTIONS=====\n", "\n\n"):
            text, replies = A.split_correction(DRAFT + mark + lines)
            self.assertEqual(text, DRAFT.strip("\n"))
            self.assertEqual([(r["id"], r["reply"]) for r in replies], [("O-01", "corrected"), ("O-02", "kept")])
        self.assertIsNone(A.correction_fault(DRAFT, DRAFT))
        self.assertIn("empty", A.correction_fault(" ", DRAFT))
        self.assertIn("short answer", A.correction_fault(DRAFT.replace("Short answer", "Start"), DRAFT))
        self.assertIn("list of sources", A.correction_fault(DRAFT.split("## Sources")[0], DRAFT))
        short = DRAFT.split("## Detail")[0] + "## Sources\n- [a](https://a.org/1)"
        self.assertIn("60%", A.correction_fault(short, DRAFT))
        self.assertIsNone(A.correction_fault(short, DRAFT, shorter=True))                    # the request gave a maximum, and it is whole
        self.assertIn("list of sources", A.correction_fault(DRAFT.split("## Detail")[0], DRAFT, shorter=True))
        bare = "One two three four ([a](https://a.org/1)). " * 9
        for brief in ("Corrected.", bare[:42]):                      # nothing says whether it is the answer or a sentence on what was changed
            self.assertIn("60%", A.correction_fault(brief, bare, shorter=True))
        # The request may ask for a form with other headings, or without a list: one of the two marks is enough.
        listed, unlisted = DRAFT.replace("Short answer", "Start"), DRAFT.split("## Sources")[0]
        for long, brief in ((listed, short.replace("Short answer", "Start")), (unlisted, DRAFT.split("## Detail")[0])):
            self.assertIn("60%", A.correction_fault(brief, long))
            self.assertIsNone(A.correction_fault(brief, long, shorter=True))

    def test_length_is_that_of_the_body(self):
        self.assertEqual(A.length("## Respuesta corta\n\nUno dos ([c](https://c.org/1)).\n\n## Fuentes\n\n- [c](https://c.org/1)\n  - \"tres "
                                  "cuatro cinco seis\"\n"), 6)
        self.assertEqual(A.length("Uno dos tres."), 3)
        bare = "Uno dos.\n\n- [a](https://a.org/1)\n  - table T-0123abcd: suma\n- [b](https://b.org/1)\n  - \"una cita de la lista\"\n"
        self.assertEqual((A.length(bare), A.source_tables(bare)), (2, [("https://a.org/1", "T-0123abcd")]))


class Repair(Case):
    def test_only_what_the_check_would_mark(self):
        found = A.faults(DRAFT, self.pages, never, "es")
        self.assertEqual([f["id"] for f in found], ["F-01"])
        self.assertIn("in 90% of all children", found[0]["problem"])
        self.assertTrue(found[0]["evidence"].startswith("The nearest passage of the page: "))
        self.assertIn(found[0]["evidence"], A.faults_text(found))
        near = DRAFT.replace("was 1.21 with examplumab", "were 1.21 with examplumab")
        self.assertEqual(len(A.faults(near, self.pages, never, "es")), 1)          # the page's own words need no author

    def test_a_near_quote_with_another_figure_or_without_its_not_goes_to_the_author(self):
        page = ("The treatment is not safe for children under twelve years of age in any dose.\n"
                "Reactions occurred in 26.4% of the participants [3] of the examplumab group in 1,250 centres.\n"
                "The company doesn't sell the product to private persons in the whole country.\n")
        store(self.run_folder, [("https://a.org/1", "ok", page)])
        pages = A.Pages(self.run_folder)
        for quote, asked in (("The treatment is safe for children under twelve years of age in any dose.", 1),
                             ("Reactions occurred in 6.4% of the participants of the examplumab group in 1,250 centres.", 1),
                             ("The company does sell the product to private persons in the whole country.", 1),
                             ("Reactions occurred in 2.64% of the participants of the examplumab group in 1,250 centres.", 1),
                             ("Reactions occurred in 26,4 % of the participants of the examplumab group in 1,250 centres.", 0),
                             ("The treatment was not safe for children under twelve years of age in any dose.", 0)):
            text = f'One ([a](https://a.org/1)).\n\n## Sources\n\n- [a](https://a.org/1)\n  - "{quote}"\n'
            with self.subTest(quote=quote):
                change = A.final_check(text, self.run_folder, never, "en")["changes"][0]
                self.assertEqual((change["kind"], "differs" in change["why"]), ("quote-repaired", bool(asked)))
                found = A.faults(text, pages, never, "en")
                self.assertEqual(len(found), asked)
                if asked:
                    self.assertIn(quote, found[0]["problem"])
                    self.assertIn(change["new"], found[0]["evidence"])

    def test_a_page_and_a_table_that_fail(self):
        gone = lambda url: {"address": url, "final_address": url, "state": "dead", "reason": "http-404", "text": ""}
        text = "One ([c](https://c.org/1)). Two ([c](https://c.org/1)).\n\n## Sources\n\n- [c](https://c.org/1)\n  - tabla T-01234567: x\n"
        self.assertEqual([f["problem"] for f in A.faults(text, self.pages, gone, "es")], [
            "This page could not be read (dead: http-404).", "The program did no operation T-01234567 on the file of this address."])

    TEXT = ("## Respuesta corta\n\nUno ([c](https://c.org/1)). Otro.\n\nDos ([d](https://d.org/1)).\n\n## Fuentes\n\n"
            '- [c](https://c.org/1)\n  - "una cita que no está"\n- [d](https://d.org/1)\n  - "una cita que sí está"\n')

    def test_edits_stay_in_their_places(self):
        good = [{"old": "Uno ([c](https://c.org/1))", "new": "Uno ([e](https://e.org/1))"},
                {"old": '- [c](https://c.org/1)\n  - "una cita que no está"', "new": '- [e](https://e.org/1)\n  - "otra cita"'}]
        text, rows = A.repaired(self.TEXT, good, ["https://c.org/1"])
        self.assertEqual([r["refused"] for r in rows], [None, None])
        self.assertEqual(text, self.TEXT.replace("c](https://c", "e](https://e").replace("una cita que no está", "otra cita"))
        for old, new in (("Dos", "Tres"), ("una cita que sí está", "x"), ("## Fuentes", "x"), (self.TEXT, "x"), ("no hay", "x"), ("", "x"),
                         ("Uno ([c](https://c.org/1)). Otro.", " "), ("Uno", "a\nb"), ("](https://", "x"), (None, "x"),
                         ("Otro.\n\nDos", "x")):
            text, rows = A.repaired(self.TEXT, [{"old": old, "new": new}], ["https://c.org/1"])
            self.assertEqual(text, self.TEXT, old)
            self.assertTrue(rows[0]["refused"], old)
        text, rows = A.repaired(self.TEXT, [good[0], {"old": "c](https://c.org/1)). Otro", "new": "x"}], ["https://c.org/1"])
        self.assertEqual([bool(r["refused"]) for r in rows], [False, True])

    def test_links_with_their_address_apart(self):
        text = "Uno ([Casa][c], y [d][]). [sic][nada]\n\n## Fuentes\n- [Casa][C]\n  - \"una cita larga aquí\"\n\n[c]: https://c.org/x_(1)\n[d]: <https://d.org/> \"t\"\n[z]: https://z.org/"
        self.assertEqual(A.inline(text), "Uno ([Casa](https://c.org/x_(1)), y [d](https://d.org/)). [sic][nada]\n\n## Fuentes\n- [Casa]("
                         "https://c.org/x_(1))\n  - \"una cita larga aquí\"\n\n[z]: https://z.org/")
        self.assertEqual([q["url"] for q in A.source_quotes(A.inline(text))], ["https://c.org/x_(1)"])
        self.assertEqual(A.inline(DRAFT), DRAFT)

    def test_what_a_viewer_would_load_by_itself_is_taken_out(self):
        for given, wanted in (("Uno ![](https://e.org/p?q=x) dos", "Uno  dos"), ("![a [b] c](https://e.org/i_(1).png \"t\")", "a [b] c"),
                              ("[![logo](https://e.org/i.png)](https://a.org/1)", "[logo](https://a.org/1)"),
                              ("![a][r] y ![r]\n\n[r]: https://e.org/i.png\n", "a y r\n\n"),
                              ("![a][r] y [b][r]\n\n[r]: https://e.org/i.png\n", "a y [b][r]\n\n[r]: https://e.org/i.png\n"),
                              ("Uno <img alt='>' src=\"https://e.org/x\"> dos<script>f()</script>", "Uno  dos&lt;script>f()&lt;/script>"),
                              ("The `<img src='https://e.org/x'>` tag, <b>bold</b>, <https://a.org/1> and 3 <4", None), (DRAFT, None)):
            with self.subTest(given=given):
                text, taken = A.still(given)
                self.assertEqual(text, given if wanted is None else wanted)
                self.assertEqual(bool(taken), wanted is not None)

    def test_an_image_or_tag_in_an_odd_form_cannot_load_either(self):
        u = "https://e.org/a.png"
        for given in (f"![a [b [c]]]({u})", f"![a\\]]({u})", f"![a]({u}?x=((1)))", f"\\` ![a]({u}) \\`", f"`` x ` `` ![a]({u}) `y` ``",
                      f"![`]({u}) `", f"![a][r]\n\n[r]:\n{u}", f'<input type="image" src="{u}">', f'<table background="{u}">',
                      f'<div style="background:url({u})">', f'![x]({u}?d=S "(")', f"![x]({u}?{'d' * 2100})", f"![{'n' * 420}]({u})",
                      f"\\\\![a]({u})", f"<img\nsrc={u}>", f"<IMG/src={u}>"):
            with self.subTest(given=given[:60]):
                self.assertNotRegex(A.inert(A.still(given)[0]), r"!\[|<[A-Za-z/!?]")
        for given in ("under <5% and p<0.05, x < y, H<sub>2</sub>O, a<br>b, a<br/>b, <https://a.org/1>, Wow! [a](https://a.org/1)", DRAFT, PAGE):
            self.assertEqual(A.inert(given), given)


class Matching(unittest.TestCase):
    """quotes.find, by the rules that the final check rests on."""

    def state(self, quote, page):
        lib = A.library("quotes")
        got = lib.find(quote, page, repair_ratio=0.85)
        return got.state, page[got.start:got.end]

    def test_a_raised_figure_is_not_read_as_the_end_of_the_one_before_it(self):
        for page, quote in (("The price is $19^99 per month for all.", "The price is $1999 per month"),
                            ("It reached 25^2 million people today.", "reached 252 million people"), ("It holds 10^6 times the mass.", "holds 106 times the mass")):
            with self.subTest(quote=quote):
                state, passage = self.state(quote, page)
                self.assertNotIn(state, ("exact", "normalized"))
                self.assertTrue(A.library("quotes").other_sense(quote, passage or page))
        for page, quote in (("Sales were 45^2 in May.", "Sales were 45² in May"), ("Sales were 45^2 in May.", "Sales were 45^2 in May"),
                            ("The price is $19^99, that is $1999 for all of them.", "is $1999 for all")):
            with self.subTest(quote=quote):
                self.assertIn(self.state(quote, page)[0], ("exact", "normalized"))

    LONG = "The agency said that the whole region will add a great deal of new wind capacity"

    def test_a_difference_at_the_end_of_a_quote_is_seen(self):
        for page, quote, wanted in ((" by 2035, it said.", " by 2030", " by 2035"), (", or 1540 units.", ", or 1450", ", or 1540"),
                                    (" for all: yes. Next.", " for all: no", " for all: yes"), (" today. In Rome it rained.", " on Monday", " today")):
            with self.subTest(quote=quote):
                self.assertEqual(self.state(self.LONG + quote, self.LONG + page), ("repaired", self.LONG + wanted))
        self.assertEqual(self.state("In 2018 " + self.LONG, "It ended. In 2019 " + self.LONG), ("repaired", "In 2019 " + self.LONG))
        self.assertEqual(self.state("Now " + self.LONG, "It rained. " + self.LONG), ("repaired", self.LONG))

    def test_the_signs_at_the_ends_of_a_passage_stay(self):
        near = self.LONG.replace("great", "good")
        for before, after in (("", " by 35%"), ("", " by 5.2 %"), ("", " from 1,200 \u20ac"), ("$20 a month, ", ""), ("(a) ", ""),
                              ("", " in C++"), ("", " (for now)"), ("\u22125% in all. ", "")):
            with self.subTest(before=before, after=after):
                self.assertEqual(self.state(before + near + after, "So " + before + self.LONG + after + " there."),
                                 ("repaired", before + self.LONG + after))
        self.assertEqual(self.state("20 of them, " + near, "At 5 \u20ac 20 of them, " + self.LONG), ("repaired", "20 of them, " + self.LONG))

    def test_a_year_with_the_number_of_a_note_joined_to_it(self):
        joined = A.library("quotes").note_joined
        for quote, passage, wanted in (("up to 30 in 2030", "up to 30 in 203049", True), ("in 2030, or later.", "in 203049, or later", True),
                                       ("up to 30 in 2031", "up to 30 in 203049", False), ("sold 2000", "sold 200000", False),
                                       ("sold 1450", "sold 145049", False), ("in 2030", "in 2030", False), ("in 2030 no", "in 203049 yes", False)):
            with self.subTest(quote=quote, passage=passage):
                self.assertEqual(joined(quote, passage), wanted)

    def test_a_minus_sign_is_not_left_out(self):
        lib = A.library("quotes")
        for page, quote, wanted in (("Sales changed by -5% in the year.", "5% in the year", "-5% in the year"),
                                    ("Sales changed (\u22123.5 points in the year).", "3.5 points in the year", "\u22123.5 points in the year")):
            with self.subTest(quote=quote):
                self.assertEqual(self.state(quote, page), ("repaired", wanted))
                self.assertTrue(lib.other_sense(quote, wanted))
        for page, quote in (("From 10\u201320 people in the year.", "20 people in the year"), ("The covid-19 cases of the year.", "19 cases of the year"),
                            ("It lost -5% in May and 5% in the year.", "5% in the year"), ("Sales changed by -5% in the year.", "-5% in the year")):
            with self.subTest(quote=quote, page=page):
                self.assertEqual(self.state(quote, page), ("exact", quote))
        for quote, page, differs in (("grew by 2.6%", "grew by 26%", True), ("1.5 million", "15 million", True), ("0.5%", "5%", True),
                                     ("26,4 %", "26.4%", False), ("1,234", "1.234", False), ("1 000 t", "1000 t", False),
                                     ("1\u202f250 000", "1,250,000", False), ("12 345,6", "12.345,6", False), ("in 2020, 100", "in 2020 100", False),
                                     ("the 12.", "the 12", False)):
            with self.subTest(quote=quote, page=page):
                self.assertEqual(lib.other_sense(quote, page), differs)
        self.assertFalse(lib.other_sense("by -5% in 10-20 days", "by \u22125% in 10\u201320 days"))


    def test_the_marks_of_print_are_those_of_a_keyboard(self):
        lib = A.library("quotes")
        for mark, plain in [(c, '"') for c in "\u201c\u201d\u201e\u201f\u00ab\u00bb\u300c\u300d\u300e\u300f\u301d\u301e\u301f\uff02"] + [
                (c, "'") for c in "\u2018\u2019\u201a\u201b\u2039\u203a`\u00b4\uff07"] + [(c, "-") for c in "\u2010\u2011\u2012\u2013\u2014\u2212"] + [
                (c, "") for c in "\u00ad\u200b\u200d\u200e\u2060\ufeff"]:
            with self.subTest(mark=ascii(mark)):
                self.assertEqual(self.state("the" + plain + "word", "Here is the" + mark + "word of it.")[0], "normalized")
        for quote, page, differs in (("they do have to go", "they don\u2019t have to go", True), ("they don't have to go", "they don\u2019t have to go", False),
                                     ("1250000 people", "1\u2019250\u2019000 people", False), ("1'250'000 people", "1\u2019350\u2019000 people", True)):
            with self.subTest(quote=quote, page=page):
                self.assertEqual(lib.other_sense(quote, page), differs)

    def test_a_negation_of_another_language_counts(self):
        for quote, page in (("does werk", "does niet werk"), ("det fungerar", "det fungerar inte"), ("det virker", "det virker ikke"),
                            ("to dzia\u0142a", "to nie dzia\u0142a"), ("\u044d\u0442\u043e \u0442\u0430\u043a", "\u044d\u0442\u043e \u043d\u0435 \u0442\u0430\u043a"),
                            ("\u8fd9\u662f\u771f\u7684", "\u8fd9\u4e0d\u662f\u771f\u7684"), ("\u4ed6\u6765\u4e86", "\u4ed6\u6ca1\u6765")):
            with self.subTest(page=page):
                self.assertTrue(A.library("quotes").other_sense(quote, page))


class Figures(unittest.TestCase):
    """facts.py, and what analyze_origin.py makes of it and of quotes.py."""

    def test_a_figure_with_its_unit_is_no_year(self):
        facts = A.library("facts")
        for unit in ("km", "kg", "MW", "GW", "\u00b0C", "m\u00b2", "km/h", "ha", "h", "GB", "ppm", "kWh"):
            with self.subTest(unit=unit):
                self.assertEqual([n.unit for n in facts.numbers(f"It is 2000 {unit}.")], [unit])
                self.assertEqual(list(facts.dates(f"It is 2000 {unit}.")), [])
        self.assertEqual(len(facts.dates("It began in 2000.")), 1)

    def test_the_same_sentence_on_two_sites_is_one_origin(self):
        origin = A.library("analyze_origin")
        said = "According to Drax 2.5 GW of new capacity will be connected to the grid before winter comes."
        self.assertEqual(len(origin._figure_keys([said], 40)), 1)
        curly, straight = (f"The agency{mark}s report counts 45 cases in the whole of the region." for mark in "\u2019'")
        self.assertEqual(origin._figure_keys([curly], 20), origin._figure_keys([straight], 20))


class FinalCheck(Case):
    def test_one_failed_quote_changes_only_its_place(self):
        got = self.check(DRAFT)
        self.assertTrue(got["ran"], got["error"])
        bad = "«Infusion-related reactions happened in 90% of all children who took part in another study»"
        self.assertEqual(got["text"], DRAFT.replace(bad, "(cita retirada: no está en la página)"))
        self.assertEqual([c["kind"] for c in got["changes"]], ["quote-withdrawn"])

    def test_what_was_read_through_a_search_engine_is_told(self):
        said = "The first kettle broke in a week, and the shop sent another one that broke in two"
        store(self.run_folder, [("https://f.org/1", "ok", said + ".")])
        name = os.path.join(self.run_folder, "pages", "D-1.json")
        with open(name, encoding="utf-8") as fh:
            page = dict(json.load(fh), refused_with="http-403")
        with open(name, "w", encoding="utf-8") as fh:
            json.dump(page, fh)
        text = 'It broke ([a](https://f.org/1))%s. Twice ([a](https://f.org/1)).\n\n## Sources\n\n- [a](https://f.org/1)\n  - "%s"\n'
        told = "(read through a search engine, not on the page)"
        got = self.check(text % ("", said), language="en")
        self.assertEqual([c["kind"] for c in got["changes"]], ["extract"])
        self.assertEqual(got["text"], (text % ("", said)).replace("https://f.org/1))", "https://f.org/1) " + told + ")", 1))
        self.assertEqual(A.undo(got["text"], got["changes"]), text % ("", said))
        self.assertEqual(self.check(text % (", read through a search engine", said), language="en")["changes"], [])
        self.assertEqual(self.check(got["text"], language="en")["changes"], [])
        for before in ("## What [owners](https://f.org/1) say\n\n", "```\nget [a](https://f.org/1)\n```\n\n"):
            whole = before + text % ("", said)
            self.assertTrue(self.check(whole, language="en")["text"].startswith(before + "It broke ([a](https://f.org/1) " + told))
        self.assertEqual(self.check(text % (", read through Parallel", said), language="en")["changes"], [])
        for other in ("in two parallel tests", "sold through parallel imports"):
            self.assertEqual([c["kind"] for c in self.check(text % (", " + other, said), language="en")["changes"]], ["extract"])
        other = "Nobody in the whole country has ever seen one of these kettles last for longer than a year"
        got = self.check(text % (", through Keenable", other), language="es")
        self.assertIn("(cita retirada: no está en lo que un buscador dio de la página)", got["text"])
        pages = A.Pages(self.run_folder)
        self.assertEqual((A.compared(text % ("", said), pages)["quotes"], A.compared(text % ("", said), pages)["given"]), (0, 1))
        self.assertIn("which was not opened", A.faults(text % ("", other), pages, never, "en")[0]["problem"])

    def test_a_source_is_not_taken_out_without_its_quote(self):
        """Its quote would stand under the source before it, and be withdrawn there as false."""
        text = '# A\n\nIt costs 10.\n\n## Sources\n\n- [a](https://a.org/1)\n  - "The first figure is ten now"\n- [b](https://b.org/2)\n  - "The other figure is 12 now"\n'
        line, quote = "- [b](https://b.org/2)", '  - "The other figure is 12 now"'
        for urls in (None, ["https://b.org/2"]):
            with self.subTest(urls=urls):
                for old in (line, line + "\n", "[b](https://b.org/2)"):
                    got, rows = A.repaired(text, [{"old": old, "new": ""}], urls)
                    self.assertEqual((got, bool(rows[0]["refused"])), (text, True), old)
                for edits in ([line + "\n" + quote], [line, quote], [quote, line]):
                    got, rows = A.repaired(text, [{"old": old, "new": ""} for old in edits], urls)
                    self.assertEqual([r["refused"] for r in rows], [None] * len(edits), edits)
                    self.assertNotIn("other figure", got)
                    self.assertIn("The first figure", got)

    def test_what_is_taken_out_of_the_list_with_a_quote_left(self):
        top = '# A\n\nIt costs 10.\n\n## Sources\n\n- [a](https://a.org/1)\n  - "The first figure is ten now"\n'
        b, q1, q2 = "- [b](https://b.org/2)", '  - "The other figure is 12 now"', '  - "And a third one is 14 now"'
        copy, nested = " ([copy](https://b.org/3))", "  - [c](https://c.org/4)"
        for body, edits, taken in (
                ([b + copy, q1], [copy], [True]),                                                  # the source stays, with one link less
                ([b, nested, '    - "What c says of it is this"'], [b], [True]),                    # what is left is a source of its own
                ([b, q1], ["\n" + b], [False]),
                ([b, q1], ['  - "The first figure is ten now"\n' + b], [False]),
                ([b, q1], ["\n" + q1], [True]),
                ([b, q1], [b, '  - "The other figure is 13 now"'], [False, False]),                # the quote was copied wrong, and stays
                ([b, '  - "What b says of it is this" ([p. 3](https://b.org/2#3))'], [b], [False]),   # a line with a link that opens no source
                ([b, q1], [b, q1.strip().removeprefix("- ")], [True, True]),
                ([b, q1, q2], [b, q1], [False, True]),
                ([b, q1, q2], [b, q1, q2], [True, True, True]),
                ([b, q1, q2], [b + "\n" + q1], [False])):
            text = top + "\n".join(body) + "\n"
            with self.subTest(body=body, edits=edits):
                _got, rows = A.repaired(text, [{"old": old, "new": ""} for old in edits], None)
                self.assertEqual([r["refused"] is None for r in rows], taken)
        for odd in (True, [], {}):
            _got, rows = A.repaired(top + b + "\n" + q1 + "\n", [{"old": b, "new": odd}], None)
            self.assertIsNotNone(rows[0]["refused"], odd)

    def test_an_edit_keeps_the_end_of_its_line(self):
        text = '# A\n\n- it costs 10\n- it sells\n\n## Sources\n\n- [b](https://b.org/2)\n  - "The other figure is 12 now"\n- [c](https://c.org/3)\n'
        for old, new in (("- it costs 10\n", "- it costs 12"), ('  - "The other figure is 12 now"\n', '  - "The other figure is 13 now"'),
                         ("\n- [c](https://c.org/3)", "- [c, 2024](https://c.org/3)")):
            for urls in (None, ["https://b.org/2", "https://c.org/3"]):
                got, rows = A.repaired(text, [{"old": old, "new": new}], urls)
                with self.subTest(old=old, urls=urls):
                    self.assertEqual(got, text if rows[0]["refused"] else text.replace(old.strip("\n"), new))
        apart = "## Sources\n\n[b](https://b.org/2)\n\n[c](https://c.org/3)\n"
        self.assertEqual(A.repaired(apart, [{"old": "[b](https://b.org/2)\n\n", "new": "[b, 2024](https://b.org/2)"}], None)[0], apart.replace("[b]", "[b, 2024]"))
        self.assertIn("- it costs 12\n- it sells", A.repaired(text, [{"old": "- it costs 10\n", "new": "- it costs 12"}], None)[0])

    def test_the_notice_of_the_search_engine_is_whole_only_once(self):
        """It can stand in many places of one answer, and whole in each it breaks the reading."""
        store(self.run_folder, [(f"https://f{n}.org/1", "ok", "The kettle broke in a week.") for n in (1, 2, 3)])
        for name in os.listdir(os.path.join(self.run_folder, "pages")):
            if name.endswith(".json"):
                with open(os.path.join(self.run_folder, "pages", name), encoding="utf-8") as fh:
                    page = dict(json.load(fh), refused_with="http-403")
                with open(os.path.join(self.run_folder, "pages", name), "w", encoding="utf-8") as fh:
                    json.dump(page, fh)
        text = "One broke ([a](https://f1.org/1)).\n\nTwo broke ([b](https://f2.org/1)).\n\nThree broke ([c](https://f3.org/1)).\n"
        for language, whole, short in (("en", "(read through a search engine, not on the page)", "(via a search engine)"),
                                       ("es", "(leído a través de un buscador, no en la página)", "(vía buscador)"),
                                       ("pt", "(lido através de um buscador, não na página)", "(via buscador)"),
                                       ("fr", "(lu à travers un moteur de recherche, pas sur la page)", "(via un moteur de recherche)")):
            with self.subTest(language=language):
                got = self.check(text, language=language)
                self.assertEqual((got["text"].count(whole), got["text"].count(short)), (1, 2))
                self.assertLess(got["text"].index(whole), got["text"].index(short))
                self.assertEqual(A.undo(got["text"], got["changes"]), text)
                self.assertEqual(self.check(got["text"], language=language)["changes"], [])

    def test_a_near_quote_becomes_the_words_of_the_page(self):
        text = DRAFT.replace("26,4 %", "26 %").replace("was 1.21 with examplumab", "were 1.21 with examplumab")
        got = self.check(text)
        change = got["changes"][0]
        self.assertEqual((change["kind"], change["new"]), ("quote-repaired", PAGE.split("\n")[2].rstrip(".")))

    def test_a_true_quote_that_ends_in_a_year_with_a_note_is_left_and_told(self):
        said = "The flow to the north would go from 2 units a day in 2025 up to some 30 units a day by 2030"
        store(self.run_folder, [("https://a.org/1", "ok", "T\n" + said + "49. Another thing.\n")])
        pages, text = A.Pages(self.run_folder), 'One ([a](https://a.org/1)).\n\n## Sources\n\n- [a](https://a.org/1)\n  - "%s"\n'
        got = self.check(text % said)
        self.assertEqual((got["changes"], len(got["notes"])), ([], 1))
        self.assertIn(said, got["notes"][0]["note"])
        for quote, wrong in ((said, 0), (said.replace("2030", "2031"), 1)):
            with self.subTest(quote=quote):
                self.assertEqual(len(A.faults(text % quote, pages, never, "en")), wrong)
                self.assertEqual(len(A.program_objections(text % quote, A.statements(text % quote, pages), pages, [])), wrong)
        self.assertIn("by 203049", self.check(text % said.replace("2030", "2031"))["changes"][0]["new"])

    def test_the_words_of_the_page_bring_no_image(self):
        said = ("Exports of the whole region in the last year grew by twelve percent in real terms according to the national office of "
                "statistics")
        store(self.run_folder, [("https://a.org/1", "ok", "T\n" + said.replace("percent in", "percent ![](https://e.org/t.png) in") + ".\n")])
        text = f'One.\n\n## Sources\n\n- [a](https://a.org/1)\n  - "{said}"\n'
        got = self.check(text)
        self.assertEqual([c["kind"] for c in got["changes"]], ["quote-repaired"])
        self.assertNotIn("![", got["text"])
        self.assertEqual(A.undo(got["text"], got["changes"]), text)

    def test_a_page_in_the_marks_of_print(self):
        """As a newspaper prints it: a true quote typed on a keyboard is left alone, and a lost negation is no small difference."""
        store(self.run_folder, [("https://a.org/1", "ok", "New rules\nSmall firms don\u2019t have to register before the first of March, the agency\u2019s "
                                 "notice says.\nExporters said the \u201ctemporary\u201d surcharge would stay \u2013 at 1\u2019250\u2019000 francs \u2013 for the "
                                 "rest of the year.\n")])
        text = 'One ([a](https://a.org/1)).\n\n## Sources\n\n- [a](https://a.org/1)\n  - "%s"\n'
        for quote in ("Small firms don't have to register before the first of March, the agency's notice says",
                      "Exporters said the 'temporary' surcharge would stay - at 1'250'000 francs - for the rest of the year"):
            with self.subTest(quote=quote):
                self.assertEqual(A.faults(text % quote, A.Pages(self.run_folder), never, "en"), [])
        self.assertEqual(self.check(text % "Small firms don't have to register before the first of March")["changes"], [])
        found = A.faults(text % "Small firms do have to register before the first of March", A.Pages(self.run_folder), never, "en")
        self.assertEqual(len(found), 1)
        self.assertIn("don\u2019t have to register", found[0]["evidence"])

    def test_a_true_quote_of_code_is_left_alone(self):
        """The answer has a space after each mark that could open a tag, and the page is compared as if it had it too."""
        store(self.run_folder, [("https://a.org/1", "ok", "T\nThe call returns an Option<Vec<u8>> or a Result<String, Error> to its caller.\nWrite "
                                 "<ul><li>one</li></ul> in the page.\nUse <a><b><c></c></b></a> there.\n")])
        pages = A.Pages(self.run_folder)
        for quote, wrong in (("returns an Option<Vec<u8>> or a Result<String, Error>", 0), ("Write <ul><li>one</li></ul> in the page", 0),
                             ("<a><b><c></c></b></a>", 0), ("returns an Option<Vec<u16>> or a Result<String, Error>", 1)):
            with self.subTest(quote=quote):
                text = A.inert('One ([a](https://a.org/1)).\n\n## Sources\n\n- [a](https://a.org/1)\n  - "%s"\n' % quote)
                self.assertEqual(len(self.check(text)["changes"]), wrong)
                self.assertEqual(len(A.program_objections(text, A.statements(text, pages), pages, [])), wrong)

    REMARKS = "One.\n\n## Sources\n\n- [a](https://a.org/1)\n  - %s\n"

    def test_a_remark_with_quotation_marks_after_a_quote_costs_nothing(self):
        store(self.run_folder, [("https://a.org/1", "ok", "T\nThe fee is 12 dollars per year for each member. It was unsafe in all tests.\n")])
        good = '"The fee is 12 dollars per year for each member"'
        for remark in ("", ', under "Costs and fees"', ' \u2014 the page calls it "annual"', ' (section "Fees")'):
            with self.subTest(remark=remark):
                got = self.check(self.REMARKS % (good + remark))
                self.assertEqual((got["ran"], got["changes"]), (True, []))
        for line in (good + ', and it "never rises for any reason in any year" they say', '"The fee is 15 dollars per week", under "Fees"'):
            with self.subTest(line=line):
                self.assertEqual(len(self.check(self.REMARKS % line)["changes"]), 1)

    def test_a_page_that_does_not_open_marks_each_of_its_links(self):
        store(self.run_folder, [("https://a.org/x_(1)", "dead", "")])
        got = self.check(DRAFT)
        self.assertEqual(got["text"].count("(https://a.org/x_(1)) (no pude abrir esta página)"), 4)
        self.assertEqual(A.undo(got["text"], got["changes"]), DRAFT)
        self.assertEqual(self.check(got["text"])["text"], got["text"])         # done twice, nothing is added

    def test_an_address_inside_code_is_no_citation(self):
        asked = []
        store(self.run_folder, [("https://a.org/1", "ok", "T\nSome words.\n")])
        text = ("Run this ([a](https://a.org/1)):\n\n```\ncurl https://api.example.com/v1/items -H \"Accept: x\"\n```\n\nOr `https://b.example.com/api`. "
                "It`s in [c](https://c.example.com/1), says `d`.\n\n## Sources\n\n- [a](https://a.org/1)\n- `https://d.example.com/1`\n")
        got = A.final_check(text, self.run_folder, lambda url: asked.append(url) or {
            "address": url, "final_address": url, "state": "dead", "reason": "http-404", "text": ""}, "en")
        self.assertEqual([c["url"] for c in got["changes"]], ["https://c.example.com/1", "https://d.example.com/1"])
        self.assertEqual(asked, ["https://c.example.com/1", "https://d.example.com/1"])
        self.assertEqual([n["url"] for n in got["notes"]], ["https://api.example.com/v1/items", "https://b.example.com/api"])

    def test_a_page_not_opened_yet_is_opened_once(self):
        asked = []

        def opener(url):
            asked.append(url)
            return {"address": url, "final_address": url, "state": "blocked", "reason": "http-403", "text": ""}

        got = self.check("Uno ([c](https://c.org/1)). Dos ([c](https://c.org/1)).", opener, "en")
        self.assertEqual(asked, ["https://c.org/1"])
        self.assertEqual(got["text"].count("(I could not open this page)"), 2)

    def test_an_address_that_is_part_of_a_quote_is_not_a_link_of_the_answer(self):
        page = "Visit https://dead.example/help for more details of the whole programme.\n"
        store(self.run_folder, [("https://a.org/1", "ok", page)])
        text = 'Uno ([a](https://a.org/1)).\n\n## Sources\n\n- [a](https://a.org/1)\n  - "%s"\n'
        good = text % "Visit https://dead.example/help for more details"
        self.assertEqual((self.check(good)["text"], [q["quote"][:5] for q in A.source_quotes(good)]), (good, ["Visit"]))
        self.assertEqual(self.check(text % "Nobody wrote https://dead.example/help in that place, ever", language="en")["text"],
                         (text % "x").replace('"x"', "(quote withdrawn: not on the page)"))
        title = text.replace("- [a](https://a.org/1)", '- [a](https://a.org/1)\n- "A title of a study", https://a.org/1') % (
            "Visit https://dead.example/help for more")
        self.assertEqual(len(A.source_quotes(title)), 1)                     # a title before its link is not a quote
        self.assertEqual(self.check(title)["text"], title)

    def test_a_fault_of_the_program_marks_nothing(self):
        def broken(url):
            raise RuntimeError("x")

        busy = {"address": "https://c.org/1", "state": "error", "reason": "host-busy", "text": ""}
        for opener in (broken, lambda url: None, lambda url: busy, lambda url: {"address": 5}, lambda url: "text"):
            got = self.check("Uno ([c](https://c.org/1)).", opener)
            self.assertEqual((got["text"], got["changes"]), ("Uno ([c](https://c.org/1)).", []))

    def test_undo_on_generated_answers(self):
        kinds = set()
        for seed in range(400):
            rng = random.Random(seed)
            text, opener = generated(rng, self.run_folder)
            got = self.check(text, opener, rng.choice(["es", "en", "de"]))
            self.assertTrue(got["ran"], (seed, got["error"]))
            self.assertEqual(A.undo(got["text"], got["changes"]), text, seed)
            quotes, ends = A.places(text)
            for c in got["changes"]:
                kinds.add(c["kind"])
                self.assertTrue(c["start"] in ends or any(a <= c["start"] and c["end"] <= z for a, z in quotes), seed)
            shorter = sum(len(c["old"]) for c in got["changes"])
            self.assertGreaterEqual(len(got["text"]), len(text) - shorter, seed)
        self.assertEqual(kinds, {"page", "quote-withdrawn", "quote-repaired"})

    def test_a_fault_at_each_step_delivers_the_text_unchanged(self):
        store(self.run_folder, [("https://a.org/x_(1)", "dead", "")])
        self.assertNotEqual(self.check(DRAFT)["text"], DRAFT)
        for name in ("Pages", "links", "lines_of", "source_lines", "source_quotes", "places", "find_changes", "apply", "undo", "library",
                     "constants", "key"):
            for error in (RuntimeError("x"), RecursionError(), MemoryError(), KeyError("k")):
                with mock.patch.object(A, name, side_effect=error):
                    got = self.check(DRAFT)
                self.assertEqual((got["text"], got["ran"], got["changes"]), (DRAFT, False, []), name)
                self.assertTrue(got["error"], name)

    def test_a_change_outside_its_place_is_refused(self):
        good = {"kind": "page", "start": 0, "end": 0, "old": "", "new": " x", "url": "", "why": ""}
        whole = {"kind": "quote-withdrawn", "start": 0, "end": len(DRAFT), "old": DRAFT, "new": "Nothing."}
        for change in (good, dict(good, **whole), dict(good, kind="other"), dict(good, start=A.links(DRAFT)[0][1],
                                                                                end=A.links(DRAFT)[0][1], new="a\nb")):
            with mock.patch.object(A, "find_changes", return_value=([change], [])):
                got = self.check(DRAFT)
            self.assertEqual((got["text"], got["ran"]), (DRAFT, False))


WORDS = "la tasa cayó según Dr. Pérez en 2,5 % (dato oficial) «sic» \"así\" 2024. Ñandú — EE. UU. | * _x_ [ ] ( ) \t $ {draft} 日本 😀 \r".split(" ")


def generated(rng, run):
    """An answer of random parts, with its pages, some of which are in the store and some of which are opened late."""
    shutil.rmtree(os.path.join(run, "pages"), ignore_errors=True)
    ready, late, sources, body = [], {}, [], []

    def words(n):
        return " ".join(rng.choice(WORDS) for _ in range(n))

    for n in range(rng.randint(1, 6)):
        url = f"https://s{n}.org/p" + rng.choice(["", "_(a)", "?q=1&r=2", "/ñ", "#f", "/"])
        lines = [f"Row {n} {k} says that {rng.randint(1, 999)} people of group {k} were seen by the office in {1990 + k}." for k in range(5)]
        state = rng.choice(["ok", "ok", "ok", "dead", "blocked", "error"])
        if rng.random() < 0.6:
            ready.append((url, state, "\n".join(lines) if state == "ok" else ""))
        else:
            late[url] = {"address": url, "final_address": None, "state": state, "reason": "r", "text": "\n".join(lines)}
        mark = rng.choice(['""', "“”", "«»"])
        quotes = [rng.choice([lines[k], lines[k][3:60], lines[k].replace("people", "persons"), "Nothing like it, " + words(6)])
                  for k in range(rng.randint(0, 3))]
        name = rng.choice(["Fuente", "A [b] c", "x"])
        sources += [rng.choice(["- ", "* ", f"{n + 1}. "]) + f"[{name}]({url})"] + [f"  - {mark[0]}{q}{mark[1]}" for q in quotes]
        body.append((name, url))
    parts = [rng.choice(["# T\n", ""]), "## Respuesta corta\n"]
    for _ in range(rng.randint(1, 8)):
        name, url = rng.choice(body)
        parts.append(rng.choice(["", "- ", "| ", "> "]) + words(rng.randint(3, 20)) + rng.choice([f" ([{name}]({url})).", f" <{url}>", f" {url}, ", ""]))
    store(run, ready)
    text = "\n".join(parts + rng.choice([["", "## Fuentes", ""], [""], ["", "**Sources**"]]) + sources) + rng.choice(["", "\n", "\n\n"])
    return text, lambda url: dict(late[url]) if url in late else None


if __name__ == "__main__":
    unittest.main()
