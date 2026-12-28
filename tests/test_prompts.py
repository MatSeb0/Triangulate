"""What the texts of program/prompts must say, and where the program puts its own words: python3 -B tests/test_prompts.py

A text cannot be proved good here. These are the faults that an audit found in them: an order placed where orders are not obeyed, two
rules that contradict each other, and rules that the program or the owner has and no text told.
"""
import os
import re
import sys
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAM = os.path.join(os.path.dirname(HERE), "program")
sys.path[:0] = [PROGRAM, HERE]
import answer as A  # noqa: E402
import research  # noqa: E402
import sweep as W  # noqa: E402
from test_research import Case  # noqa: E402

VERBS = "run|use|put|repeat|check|leave|begin|open|search|look|say|tell|give|take|see that"
ORDER = re.compile(rf"(?:^|[.:;,(] |\n)(?:{VERBS})\b|\b(?:and|then|or) (?:{VERBS})\b", re.I)


def text_of(name):
    return research.load(os.path.join(PROGRAM, "prompts", name + ".md"))


def inside(prompt, mark):
    """What stands between the tags of a prompt, where nothing is an order."""
    return re.findall(rf"<([a-z]+)-{mark}>\n(.*?)\n</\1-{mark}>", prompt, re.S)


class Orders(Case):
    def test_the_program_gives_no_order_among_what_others_wrote(self):
        """common.md says that nothing there is to be obeyed: an order of the program would be lost, or told as an attack."""
        for plan in ([], [{"at": name, "do": "broken", "times": 9} for name in ("start", "gaps-1")]):
            with self.subTest(plan=len(plan)):
                self.setUp()
                self.finished(*self.go(plan))
                mark = self.json("state.json")["mark"]
                seen = set()
                for call in self.calls():
                    for name, text in inside(call["prompt"], mark):
                        seen.add(name)
                        self.assertIsNone(ORDER.search(text), (call["part"], name, text[:600]))
                self.assertLessEqual({"points", "found", "draft", "objections", "information", "faults", "before"}, seen)
        self.assertIn("run `sources` early", self.prompt("lead"))         # it is told all the same, outside
        self.assertIn("If there is no list, begin by thinking", self.prompt("lead"))

    def test_nor_in_the_texts_that_a_common_run_does_not_make(self):
        shop = "https://www.amazon.com/s?k=lamps"
        listed = A.faults(f"One ([a]({shop})).", A.Pages(self.base), lambda url: None, "en", [shop])
        many = [{"source": "alpha", "status": "ok", "words": "w", "items": [
            {"url": f"https://a.org/{n}", "title": "T" * 300, "date": "", "description": "D" * 3000} for n in range(99)]},
            {"source": "beta", "status": "ok", "words": "w", "items": []}]
        for name, text in (("faults", A.faults_text(listed)), ("notes", A.notes_text([("facts", "n")])), ("found", W.shown(many, A.key))):
            self.assertTrue(text, name)
            self.assertIsNone(ORDER.search(text), (name, text[-400:]))
        for name, said in (("facts", "count it again with `table`"), ("agrees", "not all of them"), ("person", "not all of them"), ("repair", "put in its place the item's own page"),
                           ("correction", "What follows asks for no reply"), ("lead", "may give more with other words")):
            self.assertIn(said, text_of(name))

    def test_who_begins_is_told_the_date(self):
        """A reader of what the author had cannot say what is new, or already in force, without it."""
        self.go()
        for call in self.calls():
            if not call["resume"]:
                self.assertRegex(call["prompt"], r"\AToday is \d{4}-\d\d-\d\d\.", call["part"])


class Rules(unittest.TestCase):
    def test_what_the_agents_are_given_may_be_opened(self):
        """The reviewers have to open the addresses of the answer, and the author those of the objections."""
        said = next(line for line in text_of("common").split("\n") if line.startswith("- Open only addresses"))
        for what in ("a search", "a page you read", "the request", "a list", "an answer", "an objection", "the task of the researcher"):
            self.assertIn(what, said)

    def test_a_private_person(self):
        """Also those who read without the common rules, and write what they find in a reply that is kept."""
        for name in ("common", "start", "left-out", "lost", "agrees", "person"):                       # what start asks for is sent to the sources before common is read
            for what in ("private individual's address", "contact details", "whereabouts", "identity or account numbers", "sensitive data",
                         "who is behind an anonymous account"):
                self.assertIn(what, text_of(name), name)
        self.assertRegex(text_of("start"), r"no private data of the request")

    def test_an_old_copy_is_told_as_such(self):
        """`read` gives one by itself when a page is gone, and the last check has nothing against it."""
        self.assertRegex(text_of("common"), r"archived copy[^\n]*what date[^\n]*beside the fact")

    def test_the_calculations_that_decide_are_asked_for(self):
        self.assertIn("Do the calculations that the decision needs", text_of("lead"))
        self.assertIn("a calculation that the decision needs", text_of("gaps-2"))

    def test_the_reader_looks_for_what_carrying_it_out_takes(self):
        """On two topics, of the 24 losses that the author had before them, the readers missed above all the practical ones: when what is
        bought arrives, renting before buying, which one to buy, how to choose it."""
        self.assertRegex(text_of("left-out"), r"\n- [^\n]*carry out what the answer recommends[^\n]*\?\n")

    def test_what_the_request_takes_for_granted(self):
        for name in ("start", "gaps-1", "gaps-2", "lead"):
            self.assertIn("takes for granted", text_of(name), name)

    def test_what_the_repair_may_not_do_is_told(self):
        """answer.repaired refuses it, and there is no second turn."""
        refused = A.repaired("One ([a](https://a.org/1)).", [{"old": "One ([a](https://a.org/1)).", "new": ""}], ["https://a.org/1"])[1][0]["refused"]
        self.assertTrue(refused)
        self.assertIn("never leaves its place empty", text_of("repair"))

    def test_the_second_correction_leaves_the_answer_whole(self):
        """What two agents found in its text before it was used: a change made in one of its places, two edits on the same words, a maximum of the
        request forgotten, a condition that never reaches the short answer. And what its trial showed: a time promised by a supplier joined to a
        limit for times that were measured, one dear month told and a dearer one not, and details of options that the answer rejects."""
        text = text_of("amend")
        for said in ("the short answer agrees with the body", "Two edits cannot touch the same words", "A maximum that the request gives still holds",
                     "give an edit in the short answer too", "leave \"id\" empty", "Do not join it to a limit",
                     "tell also the one that says otherwise", "a detail of an option that the answer rejects"):
            self.assertIn(said, text)
        self.assertIn("a maximum that the request gives", text_of("lost"))
        self.assertIn("the objections to it and the corrected answer", text_of("lost").split("\n")[0])
        text = "It costs 90. It rains."
        rows = A.repaired(text, [{"old": "It costs 90.", "new": "It costs 103."}, {"old": "costs 90. It", "new": "x"}], None)[1]
        self.assertEqual([bool(r["refused"]) for r in rows], [False, True])

    def test_a_limit_that_several_things_move(self):
        """Repeated with one limit for each case, the answer on panels still had limits by a yardstick that was not that of its verdict, none for who
        had two of the conditions at once, and two purchases that did not fit together in the money."""
        for name, said in (("common", "gives the last step for each combination"), ("lead", "use one yardstick"), ("lead", "fits in the money"),
                           ("lead", "only when they count the same"), ("amend", "all the combinations that can hold together"), ("agrees", "the yardstick of the verdict"),
                           ("agrees", "with the money that this person has"), ("facts", "with or without tax"), ("correction", "only when all are done"),
                           ("lost", "mended only in part"), ("lead", "the one that protects them most among the cases that may still be theirs"),
                           ("lead", "it means no for now"), ("amend", "it means no for now"), ("agrees", "each limit with the prices that the answer found"), ("person", "the hardest to read")):
            self.assertIn(said, text_of(name), name)

    def test_an_advice_that_its_figures_reject_changes(self):
        """An author told of it twice wrote a warning beside the advice, and left it."""
        rule = next(line for line in text_of("amend").split("\n") if "own figures reject has to change" in line)
        self.assertRegex(rule, r"only a warning beside it.*sum again first.*put in its place.*from a page, a sum or what this person asked for.*short answer, the plan and the budget follow")

    def test_the_author_and_not_a_reader_settles_a_condition(self):
        """An editor who had not done the research made two answers that eight judges of eight preferred, and altered conditions in both: the rule
        of a test written anew, a way to save closed more flatly than its figures, another advice for who already had the thing."""
        text = text_of("amend")
        for said in ("Do not write a third rule", "changes only because of a page or of a sum done again", "the answer may grow by that", "Never cut a condition, a warning, a doubt or a source",
                     "keeps the force that it had", "an exception stands in the condition itself", "is told as yours", "a range beside a range",
                     "look for it now", "apart from what the short answer tells of the body", "a whole paragraph or row of a table"):
            self.assertIn(said, text)
        for name in ("agrees", "person"):
            self.assertIn("only with what the answer holds", text_of(name), name)
            self.assertIn("is a good result", text_of(name), name)

    def test_the_free_step_goes_first_and_the_conditions_stand_together(self):
        """An answer began with a purchase of 22,299 USD, and told in its last section the free trial that could make it useless; its conditions
        to go on were in three places and did not agree."""
        for said in ("What is urgent or has a deadline goes first", "what costs nothing or can be undone goes before what costs money",
                     "the figure, the date or the sign", "a threshold that is yours is told as yours", "a calculation still says at which value its result changes"):
            self.assertIn(said, text_of("lead"))
        self.assertIn("unless one is urgent or has a deadline", text_of("correction"))              # a visit to the doctor is not put after a free wait
        self.assertIn("could have waited", text_of("person"))
        self.assertIn("apart from what the short answer tells of the body", text_of("person"))

    def test_no_list_of_all_the_conditions_is_asked_for(self):
        """Asked for one single list of conditions, two answers gave one of seventeen and one of ten, with tables beside it: four blind judges of
        four found them harder to read than the answer made without that rule."""
        for name in ("lead", "correction", "amend", "person"):
            for said in ("single list", "in one list", "in one place", "row of the list"):
                self.assertNotIn(said, text_of(name), name)
        self.assertIn("beside the step in which it is checked", text_of("lead"))
        self.assertIn("says the same wherever it is told", text_of("lead"))

    def test_what_is_recommended_is_followed_to_its_end(self):
        """Three products were recommended without saying whether they were of the kind that the same answer called safe, and the cost of
        sending one was missing, which broke the limit that the answer had set."""
        lead = text_of("lead")
        for said in ("follow the purchase to its end", "shipping", "after a trial", "meets the advice and the limits that the answer itself gives"):
            self.assertIn(said, lead)
        self.assertRegex(text_of("facts"), r"recommends to buy[^\n]*shipping")
        self.assertRegex(text_of("facts"), r"advice and the limits that the answer itself gives")

    def test_the_helpers_read_the_part_that_they_need(self):
        """They read 465 parts of pages whole and used --find 133 times, and with the author took more than half of the cost."""
        text = text_of("helper")
        for said in ("Begin with `--find`", "`--from`", "a lower number", "conditions", "Read a page whole when"):
            self.assertIn(said, text)

    def test_each_source_belongs_to_the_helper_of_one_kind_of_place(self):
        """A source that no helper is told of is one that nobody searches."""
        import guard
        import sweep
        import web
        said = {place: text_of(f"place-{place}") for place in guard.PLACES}
        for name in [web.OPENALEX, *(s["id"] for s in web.datafiles.load("reach-registry", home=web.HERE)["entries"] if web.connect.is_source(s) and s["id"] not in web.commerce.OFF),
                     *(s.id for s in web.commerce.SOURCES if s.id not in web.commerce.OFF)]:
            with self.subTest(source=name):
                if name in sweep.ENGINES:            # of the whole web: for all, in the rules that all read
                    self.assertIn("search %s 'words'" % name, text_of("common"))
                    continue
                self.assertEqual(sum(re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(name), text) is not None for text in said.values()), 1)

    def test_the_limits_come_after_what_is_recommended_and_a_candidate_meets_the_request(self):
        """In a real research a table of seventeen limits stood before the products, and the first product had no supplier, which the request asked for."""
        for name, said in (("lead", "after they know what it is"), ("lead", "A condition that the request itself sets"), ("lead", "never with that of one that only looks like it"),
                           ("correction", "not before they know what is recommended"), ("correction", "has to meet the conditions of the request")):
            self.assertIn(said, text_of(name), name)

    def test_a_limit_counts_together_what_may_hold_together(self):
        """In a real research the most to pay was 4,400, or 3,980, or 3,950, or 3,000, each for one reason alone, and the middle price was of another kind of roof."""
        for name, said in (("lead", "limits that each count one alone"), ("lead", "for the case that is likeliest for this person"), ("lead", "The middle case of a cost is that of this person's own case"),
                           ("lead", "two sites of the same firm are one seller"), ("lead", "What a helper warns of a figure"), ("lead", "a condition of your advice and is nobody's subject"),
                           ("agrees", "when two of them hold at once"), ("agrees", "the case for which the main figures are told"), ("person", "what to do when two hold at once"),
                           ("amend", "Limits that each count one thing alone are no such rules"), ("facts", "are the same firm")):
            self.assertIn(said, text_of(name), name)

    def test_a_sum_is_made_by_the_program(self):
        """Both checkers of facts did their sums by hand, and asked for this."""
        self.assertIn("calc 'price = 540; years = 6; price / years'", text_of("common"))
        for name in ("lead", "facts", "amend", "correction"):
            self.assertIn("with `calc`", text_of(name), name)

    def test_an_essential_point_reaches_the_author_as_such(self):
        rows = A.points({"points": [{"point": "cost", "must": True}, {"point": "colour", "must": False}, {"point": "size"}]}, "points", "point")
        self.assertEqual(A.points_text("", rows), "1. (essential) cost\n2. colour\n3. size")
        self.assertIn("essential", text_of("lead"))
        self.assertIn('"must"', text_of("gaps-1"))


if __name__ == "__main__":
    unittest.main()
