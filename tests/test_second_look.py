"""The look at the corrected answer: python3 -B tests/test_second_look.py

The correction is nearly a new text, and it can forget things that the person needs.
And who reads the whole answer sees what no other reviewer does: parts that contradict each other, and advice that cannot be carried out.
"""
import json
import os
import sys
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(os.path.dirname(HERE), "program"), HERE]
import answer as A  # noqa: E402
import research  # noqa: E402
from test_research import ALL, Case  # noqa: E402

# Another reply of one turn: change(text, the run) gives it.
REPLY = ("_ask = research.Run.ask\ndef ask(self, turn, *a, **k):\n    text = _ask(self, turn, *a, **k)\n    return change(text, self) if turn in {turn!r}.split() "
         "else text\nresearch.Run.ask = ask\n")


def rows_of(*texts):
    return [{"id": f"S-{n:03d}", "part": "body", "columns": "", "text": t, "urls": [], "quotes": [], "pages": []} for n, t in enumerate(texts, 1)]


class Pieces(Case):
    def test_the_same_words_with_another_source_or_other_columns_are_new(self):
        one = {"text": "The fee is 3% ([a](https://a.org/old)).", "urls": ["https://a.org/old"], "columns": ""}
        self.assertEqual(A.sense(one), A.sense(dict(one, text="**The fee** is 3% ([a](https://a.org/old)).")))
        self.assertNotEqual(A.sense(one), A.sense(dict(one, text=one["text"].replace("old", "new"), urls=["https://a.org/new"])))
        self.assertNotEqual(A.sense(one), A.sense(dict(one, columns="| Price, USD |")))

    def test_an_edit_that_does_not_say_what_takes_the_place(self):
        text = "It is 12 ([a](https://a.org)).\n\n## Sources\n\n- [a](https://a.org), 2023\n"
        for given, refused, left in (({"new": 2024}, False, "2024"), ({}, True, "2023"), ({"new": None}, True, "2023"), ({"new": ""}, False, ", \n"),
                                     ({"new": ["2024"]}, True, "2023"), ({"new": {"text": "2024"}}, True, "2023"), ({"new": False}, True, "2023")):
            new, rows = A.repaired(text, [{"old": "2023", **given}], None)
            self.assertEqual((bool(rows[0]["refused"]), left in new), (refused, True), given)

    def test_an_edit_anywhere_but_whole_lines_stay(self):
        text = "# One\n\nIt is 12 ([a](https://a.org)). It rains.\n\nSo it costs 24.\n\n## Sources\n\n- [a](https://a.org)\n  - \"It is 12\"\n"
        new, rows = A.repaired(text, [{"old": "costs 24", "new": "costs 26"}, {"old": "It rains.", "new": "It snows."},
                                      {"old": '  - "It is 12"', "new": '  - "It is 13"\n- [b](https://b.org)'}], None)
        self.assertEqual([r["refused"] for r in rows], [None] * 3)
        for said in ("costs 26", "It snows.", "- [b](https://b.org)"):
            self.assertIn(said, new)
        for old, put, why in (("# One", "", "takes out"), ("It rains.", "It\nsnows.", "takes out"), ("It", "They", "exactly once")):
            self.assertIn(why, A.repaired(text, [{"old": old, "new": put}], None)[1][0]["refused"])
        self.assertIn("outside", A.repaired(text, [{"old": "costs 24", "new": "costs 26"}], ["https://a.org"])[1][0]["refused"])      # the repair, as before

    def test_a_whole_paragraph_or_row_goes_out(self):
        text = "## Body\n\nFirst one. And more.\n\nSecond.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n\n## Sources\n\n- [a](https://a.org)\n"

        def cut(old, base=text):
            new, rows = A.repaired(base, [{"old": old, "new": ""}], None)
            return new if not rows[0]["refused"] else None

        self.assertEqual(cut("First one. And more."), text.replace("First one. And more.\n", ""))
        self.assertEqual(cut("| 1 | 2 |"), text.replace("| 1 | 2 |\n", ""))
        for old in ("First one.", "## Body", "| a | b |", "|---|---|", "| 1 | 2 |\n| 3 | 4 |"):
            self.assertIsNone(cut(old), old)
        self.assertIsNone(cut("| 3 | 4 |", text.replace("| 1 | 2 |\n", "")))                # a table is not left without rows
        rows = A.repaired(text, [{"old": old, "new": ""} for old in ("| 1 | 2 |", "| 3 | 4 |", "First one. And more.", "Second.")], None)[1]
        self.assertEqual([bool(r["refused"]) for r in rows], [False, True, False, False])
        for old, base in (("a | b", "Text.\n\na | b\n---|---\n1 | 2\n3 | 4\n"), ("Only.", "## Short\n\nOnly.\n\n## More\n\nx\n"),
                          ("one", "Do:\n\n```\n\none\n\ntwo\n```\n"), ("Ten and", "x\n\nTen and\nfar.\n")):
            self.assertIsNone(cut(old, base), old)

    def test_what_was_mended_only_in_part(self):
        """The reader copies there the words of the answer: told as lost, the author would put the old sentence back."""
        row = {"kind": "half mended", "what": "The service is left out.", "why": "It costs 120.", "sentence": "It pays in 5 years.", "serious": True}
        got = A.lost_objections([{"id": "S-1", "text": "It pays in 4 years."}], [row, dict(row, kind="lost")])
        self.assertEqual([g["from"] for g in got], ["half mended", "lost"])
        self.assertIn("The words of the answer: It pays in 5 years.", got[0]["evidence"])
        self.assertNotIn("4 years", got[0]["evidence"])
        items = [{"id": "O-01", "evidence": "x"}, {"id": "O-02", "evidence": ""}]
        self.assertEqual([o["evidence"] for o in A.with_replies(items, [{"id": "O-01", "reply": "kept", "reason": "it is false"}])],
                         ["x\nReply of the author: kept. it is false", "The author gave no reply."])

    def test_a_whole_item_of_a_list_goes_out_or_gets_a_neighbour(self):
        """Conditions told in two lists that do not agree cannot be made one if no item can be taken out or added."""
        text = "Go on if:\n\n- it costs 10\n- it sells\n  - in a month\n\n1. Pay.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n## Sources\n\n- [a](https://a.org)\n"
        for old, put, left in (("- it costs 10", "", "Go on if:\n\n- it sells\n"), ("- it costs 10", "- it costs 10\n- it is safe", "- it costs 10\n- it is safe\n- it sells\n"),
                               ("- it sells\n  - in a month", "- it sells soon", "- it costs 10\n- it sells soon\n\n1. Pay."), ("1. Pay.", "1. Ask.\n2. Pay.", "1. Ask.\n2. Pay.\n\n|")):
            new, rows = A.repaired(text, [{"old": old, "new": put}], None)
            self.assertIsNone(rows[0]["refused"], (old, put))
            self.assertIn(left, new)
        for old, put in (("- it sells", ""), ("it costs 10", ""), ("- it costs 10", "- it costs 10\n\nAnd more."), ("- it costs 10", "x\n- y"), ("| 1 | 2 |", ""), ("Go on if:", "")):
            self.assertIn("takes out", A.repaired(text, [{"old": old, "new": put}], None)[1][0]["refused"], (old, put))
        new, rows = A.repaired(text, [{"old": "- it costs 10", "new": ""}, {"old": "- it sells", "new": "- it sells well"}], None)
        self.assertEqual(([r["refused"] for r in rows], "Go on if:\n\n- it sells well\n  - in" in new), ([None, None], True))
        text = "One ([a](https://a.org/1)).\n\n- two ([a](https://a.org/1))\n"
        self.assertIn("takes out", A.repaired(text, [{"old": "- two ([a](https://a.org/1))", "new": ""}], ["https://a.org/1"])[1][0]["refused"])     # the repair, as before

    def test_what_was_lost_comes_with_the_words_and_the_link_of_the_draft(self):
        rows = rows_of("The free plan does not update prices ([a](https://a.org/1)).", "It rains.")
        got = A.lost_objections(rows, [{"what": "small", "why": "", "sentence": "", "serious": False}, {"why": "nothing said"},
                                       {"what": "the free plan", "why": "it sells at a loss", "sentence": "The free plan does not update prices", "serious": True}])
        self.assertEqual([(o["from"], o["statements"], o["problem"].startswith(A.SERIOUS)) for o in got], [("lost", [], True), ("lost", [], False)])
        self.assertIn("the free plan Why it matters: it sells at a loss", got[0]["problem"])
        self.assertIn("https://a.org/1", got[0]["evidence"])

    def test_what_a_reader_of_the_whole_says_comes_with_the_words_of_the_answer(self):
        got = A.reader_objections("parts compared", [{"problem": "small", "where": "", "better": "", "serious": False}, {"where": "no problem told"},
                                                     {"problem": "It is 10 here and 18 there.", "where": "at most 10", "other": "up to 18", "better": "10", "serious": True}])
        self.assertEqual([(o["from"], o["statements"], o["problem"].startswith(A.SERIOUS)) for o in got], [("parts compared", [], True), ("parts compared", [], False)])
        self.assertIn("It is 10 here and 18 there.", got[0]["problem"])
        self.assertEqual([x in got[0]["evidence"] for x in ('"at most 10"', '"up to 18"')], [True, True])
        self.assertEqual(got[1]["evidence"], "")

    def test_the_numbers_of_the_second_look_are_others(self):
        self.assertEqual([o["id"] for o in A.numbered([{"a": 1}, {"a": 2}], "R")], ["R-01", "R-02"])
        self.assertEqual(A.numbered([{"a": 1}])[0]["id"], "O-01")


class Runs(Case):
    def test_the_correction_is_looked_at(self):
        self.finished(*self.go())
        self.whole()
        self.assertIn("Another figure, corrected, is 14", self.prompt("lost"))
        self.assertEqual([(o["id"], o["from"]) for o in self.json("objections-2.json")], [("R-01", "lost"), ("R-02", "parts compared"), ("R-03", "as the person")])
        for said in ("LOST-NOTE", "CLASH-NOTE", "WISH-NOTE", "WHERE-CLASH", "OTHER-CLASH", "BETTER-WISH"):        # the notes reach the author too
            self.assertIn(said, self.prompt("amend"))
        for name in ("agrees", "person"):
            self.assertIn("Another figure, corrected, is 14", self.prompt(name))
        self.assertIn("SECRET-AMENDED", self.file("report.md"))
        self.assertNotIn("SECRET-AMENDED", self.file("corrected.md"))
        checks = self.file("checks.md")
        for said in ("- Sentences new or changed after the draft, seen only by the program: 2.", "Serious. Your draft told this", "-> corrected", "- R-01 (lost) ", "- R-02 (parts compared) ", "- R-03 (as the person) ", '"WHERE-CLASH" And: "OTHER-CLASH"', "-> kept: both hold", "-> kept: it is said",
                     "  - Changed. It said: SECRET-DRAFT. Now: SECRET-DRAFT. SECRET-AMENDED."):
            self.assertIn(said, checks)

    def test_an_edit_that_found_no_place_is_asked_for_once_more(self):
        self.finished(*self.go([{"at": "amend", "do": "misplaced"}]))
        self.assertIn("SECRET-AMENDED", self.file("report.md"))
        asked = [c["prompt"] for c in self.calls() if "Words that nobody wrote" in c["prompt"]]
        self.assertEqual(len(asked), 1)
        self.assertIn("its words are not in the answer exactly once", asked[0])
        checks = self.file("checks.md")
        for said in ("-> corrected\n", "  - Not taken, its words are not in the answer exactly once. It said: Words that nobody wrote Proposed: x", "  - Changed. It said: "):
            self.assertIn(said, checks)
        self.setUp()
        self.finished(*self.go([{"at": "amend", "do": "misplaced", "times": 9}]))              # once more, and not for ever
        self.assertEqual(sum(c["part"] == "amend" for c in self.calls()), 2)
        self.assertIn("-> NOT CORRECTED", self.file("checks.md"))

    def amended(self, first, rest=None, plan=()):
        """The run in which the author gives this second correction, and this one when it is asked for the rest; also when each is asked again."""
        self.setUp()
        both = "GIVEN = {'amend': %r, 'amend-rest': %r}\n_ask = research.Run.ask\ndef ask(self, turn, *a, **k):\n    text = _ask(self, turn, *a, **k)\n" % (
            json.dumps(first), json.dumps(rest or {"edits": []}))
        self.finished(*self.go(plan, extra=both + "    return GIVEN.get(turn.removesuffix('-again'), text)\nresearch.Run.ask = ask\n"))
        return self.file("amended.md"), self.file("checks.md")

    ADDS = {"id": "R-01", "old": "SECRET-DRAFT.", "new": "SECRET-DRAFT. ONE MORE."}
    LOST_PLACE = {"id": "R-01", "old": "Words that nobody wrote", "new": "x"}

    def test_what_was_done_is_not_done_twice(self):
        """Asked for the rest, the author may give it all again, and an addition still finds its place."""
        text, _checks = self.amended({"edits": [self.ADDS, self.LOST_PLACE]}, {"edits": [self.ADDS, {"id": "R-01", "old": "## Detail", "new": "## Details"}]})
        self.assertEqual((text.count("ONE MORE."), text.count("## Details")), (1, 1))

    def test_one_place_that_was_not_changed_is_not_a_correction_made(self):
        _text, checks = self.amended({"edits": [self.ADDS, self.LOST_PLACE]}, {"edits": [self.LOST_PLACE]})
        self.assertIn("-> CORRECTED IN PART", checks)
        _text, checks = self.amended({"edits": [self.ADDS, self.LOST_PLACE]}, {"edits": [{"id": "R-01", "old": "## Detail", "new": "## Details"}]})
        self.assertIn("-> corrected\n", checks)

    def test_a_failure_of_the_rest_is_not_told_of_the_whole(self):
        _text, checks = self.amended({"edits": [self.ADDS, self.LOST_PLACE]}, {"nothing": 1})
        self.assertIn("- NOT DONE, amend-rest: ", checks)
        self.assertNotIn("- NOT DONE, amend: ", checks)

    def test_odd_forms_lose_nothing(self):
        for kept in (True, 1, "none", {"id": "R-01", "reason": "r"}, ["x"]):
            text, _checks = self.amended({"edits": [self.ADDS], "kept": kept})
            self.assertIn("ONE MORE.", text)
        for odd in ({"old": ["## Detail"], "new": "x"}, {"old": "## Detail", "new": {"a": 1}}):
            text, checks = self.amended({"edits": [self.ADDS, dict(odd, id="R-02")], "kept": []})
            self.assertIn("ONE MORE.", text)
            self.assertNotIn("- NOT DONE, amend: ", checks)
        _text, checks = self.amended({"edits": [dict(self.ADDS, id="R-07, R-01")], "kept": []})        # one edit for two objections
        self.assertIn("-> corrected\n", checks)

    def test_a_note_alone_reaches_the_author(self):
        self.finished(*self.go(extra="def change(text, run):\n    return json.dumps({'lost': [], 'found': [], 'notes': 'ONLY-A-NOTE'})\n" + REPLY.format(turn="lost agrees person")))
        self.assertIn("ONLY-A-NOTE", self.prompt("amend"))

    def test_without_a_correction_the_draft_is_read_all_the_same(self):
        """Nothing can have been lost, but its parts may contradict each other, and nobody else will say it."""
        self.finished(*self.go([{"at": "correction", "do": "short", "times": 2}]))
        self.assertEqual({"lost", "agrees", "person", "amend"} & {c["part"] for c in self.calls()}, {"agrees", "person", "amend"})
        self.assertIn("SECRET-AMENDED", self.file("report.md"))

    def test_one_reader_that_fails_does_not_silence_the_others(self):
        for name, left in (("agrees", ["lost", "as the person"]), ("person", ["lost", "parts compared"]), ("lost", ["parts compared", "as the person"])):
            with self.subTest(name):
                self.setUp()
                self.finished(*self.go([{"at": name, "do": "broken", "times": 9}]))
                self.assertEqual([o["from"] for o in self.json("objections-2.json")], left)
                self.assertIn(f"NOT DONE, {name}: ", self.file("checks.md"))

    def test_odd_replies_of_the_readers(self):
        """Notes given as a list lost the whole second correction and checks.md; finds without a problem went away in silence."""
        self.finished(*self.go(extra="def change(text, run):\n    return json.dumps(dict(json.loads(text), notes=['N-ONE', 'N-TWO']))\n" + REPLY.format(turn="lost agrees person")))
        self.assertIn("N-ONE; N-TWO", self.prompt("amend"))
        self.assertIn("N-ONE; N-TWO", self.file("checks.md"))
        for name, field in (("agrees", "found"), ("person", "found"), ("lost", "lost")):
            with self.subTest(name):
                self.setUp()
                self.finished(*self.go(extra=f"def change(text, run):\n    return json.dumps({{'{field}': [{{'fault': 'x'}}], 'notes': ''}})\n" + REPLY.format(turn=f"{name} {name}-again")))
                self.assertIn(f"NOT DONE, {name}: ", self.file("checks.md"))

    def test_who_reads_is_told_that_the_correction_was_not_taken(self):
        code, events = self.go([{"at": "correction", "do": "error", "times": 9}])
        self.finished(code, events)
        self.assertIn("as it stands now, without your correction, which could not be used:", self.prompt("amend"))
        self.assertIn("with only the small changes of the second look", self.said(code, events))
        self.setUp()
        self.go()
        self.assertIn("as it stands now:", self.prompt("amend"))

    def said(self, code, events):
        """The last words on the screen, made again from the run."""
        run = research.Run(self.folder(), self.project, "en")
        return research.ending(run, "")

    def test_the_author_is_told_to_repeat_nothing_and_not_to_be_short(self):
        """Length is a fault only when something is told twice. With a limit of words the author turns down what this person needs."""
        self.finished(*self.go())
        said = self.prompt("amend")
        self.assertIn("the same information in fewer words, and not less information", said)
        self.assertIn("What is told twice is a fault", said)
        self.assertNotRegex(said, r"It has \d+ words")

    def test_nothing_found_is_nothing_to_ask(self):
        self.finished(*self.go(extra="def change(text, run):\n    return json.dumps({'lost': [], 'found': [], 'notes': ''})\n" + REPLY.format(turn="lost agrees person")))
        self.assertEqual(self.answered(), [name for name in ALL if name != "amend"])
        self.assertEqual(self.file("amended.md"), self.file("corrected.md"))

    def test_a_reason_to_keep_is_told(self):
        self.finished(*self.go(extra="def change(text, run):\n    return json.dumps({'edits': [], 'kept': [{'id': 'r-1', 'reason': 'it is said'}]})\n"
                                     + REPLY.format(turn="amend")))
        self.assertIn("-> kept: it is said", self.file("checks.md"))
        self.assertEqual(self.file("amended.md"), self.file("corrected.md"))

    def test_a_second_correction_that_ruins_the_answer_is_thrown_away(self):
        self.finished(*self.go(extra="def change(text, run):\n    text = run.read('corrected.md')\n    line = next(x for x in text.split('\\n') if x.startswith('Another figure'))\n"
                                     "    return json.dumps({'edits': [{'id': 'R-01', 'old': line, 'new': 'Nothing.'}]})\n" + REPLY.format(turn="amend")))
        self.assertEqual(self.file("amended.md"), self.file("corrected.md"))
        self.assertIn("- NOT DONE, amend: it has less than 60% of the draft's words", self.file("checks.md"))

    def test_a_checker_that_failed_is_asked_again_while_it_serves(self):
        for name in ("lost", "agrees", "person"):
            with self.subTest(name):
                self.setUp()
                other = {"lost": "agrees", "agrees": "person", "person": "lost"}[name]         # its limit stops the run, with the first one failed
                plan = [{"at": name, "do": "error", "times": 3}, {"at": other, "do": "limit"}]
                self.assertEqual(self.go(plan)[0], 3)
                self.assertFalse(os.path.exists(os.path.join(self.folder(), "objections-2.json")))
                self.finished(*self.go(plan))
                self.assertEqual((self.json("run-report.json")["not_done"], self.answered()), ({}, ALL))


if __name__ == "__main__":
    unittest.main()
