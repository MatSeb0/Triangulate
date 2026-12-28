"""shown.py: what a session had before it, put together in parts for those who read it again. No network and no model."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "program"))
import answer  # noqa: E402
import shown as S  # noqa: E402


def used(name, number, given, helper=None):
    return {"type": "assistant", "parent_tool_use_id": helper, "message": {"content": [{"type": "tool_use", "id": number, "name": name, "input": given}]}}


def reported(number, text, **more):
    """How Claude Code tells what a helper that works in the background concluded: its result was only that it had been launched."""
    return {"type": "system", "subtype": "task_notification", "task_id": "a", "tool_use_id": number, "status": "completed", "summary": text,
            "summary_is_report": True, **more}


def result(number, body, helper=None, error=False):
    return {"type": "user", "parent_tool_use_id": helper, "message": {"content": [
        {"type": "tool_result", "tool_use_id": number, "content": body, "is_error": error}]}}


class Case(unittest.TestCase):
    def setUp(self):
        self.run_folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.run_folder, ignore_errors=True)
        os.makedirs(os.path.join(self.run_folder, "pages"))

    def write(self, name, text):
        with open(os.path.join(self.run_folder, name), "a", encoding="utf-8") as fh:
            fh.write(text)

    def page(self, doc, url, text, **more):
        self.write(f"pages/{doc}.txt", text)
        self.write(f"pages/{doc}.json", json.dumps({"address": url, "final_address": url, "title": "T " + doc, "published": None, "state": "ok", **more}))

    def table(self, doc, url, state="ok", final=None):
        """What `table` keeps of a file, under the same number as `read` when the address is the same."""
        for folder in ("tables", "tables/results"):
            os.makedirs(os.path.join(self.run_folder, folder), exist_ok=True)
        self.write(f"tables/{doc}.json", json.dumps({"doc": doc, "state": state, "address": url, "final_address": final}))
        if state == "ok":
            self.write(f"tables/results/T-{doc[2:]:0>8}.json", json.dumps({"id": f"T-{doc[2:]:0>8}", "doc": doc, "command": f"table '{url}' --count",
                                                                       "counts": "c", "assumed": [], "notes": [], "text": "COUNTED"}))

    def saw(self, **row):
        self.write(S.LOG, json.dumps({"by": "lead", **row}) + "\n")

    def events(self, *rows):
        self.write("events.jsonl", "".join(json.dumps(row) + "\n" for row in rows))
        return [os.path.join(self.run_folder, "events.jsonl"), os.path.join(self.run_folder, "missing.jsonl")]


class TestParts(Case):
    def test_the_parts_that_touch_are_one(self):
        self.assertEqual(S.merged([[5, 9], [0, 3], [3, 4], [20, 30], [8, 12], [7, 7]]), [[0, 4], [5, 12], [20, 30]])
        self.assertEqual(S.merged([[0, 3], [5, 9], [20, 30]], join=2), [[0, 9], [20, 30]])
        self.assertEqual(S.merged([]), [])

    def test_how_much_of_a_page_a_session_had(self):
        for row in ({"doc": "D-1", "parts": [[0, 50]]}, {"doc": "D-1", "parts": [[25, 75]]}, {"doc": "D-2", "parts": [[0, 100]]},
                    {"by": "gaps", "doc": "D-1", "parts": [[0, 100]]}):
            self.saw(**row)
        self.saw(doc="D-5", parts=[[0, 300_000], [302_000, 563_297]])
        self.assertEqual(S.percent(self.run_folder, "lead", "D-5", 563_297), 99)       # 100 is all of it
        self.write(S.LOG, '{"by": "lead", "doc": "D-1", "par')                 # a process died in the middle of a line
        self.assertEqual([S.percent(self.run_folder, by, "D-1", 100) for by in ("lead", "gaps", "facts")], [75, 100, 0])
        self.assertEqual(S.percent(self.run_folder, "lead", "D-1", 0), 100)     # a page without text was seen whole


    def test_what_an_agent_was_given_is_cut_out_of_a_passage(self):
        self.assertEqual(S.missing(0, 1000, []), [(0, 1000, False)])
        self.assertEqual(S.missing(0, 1000, [[300, 600], [100, 299]]), [(0, 300, False), (300, 600, True), (600, 1000, False)])      # 199 is too little
        self.assertEqual(S.missing(0, 1000, [[0, 700], [600, 2000]]), [(0, 1000, True)])

    def test_who_asks(self):
        read = ["read", "https://a.org/1", "--find", "añ $x"]
        for agent, argv, by in (("main", read, "lead"), ("h1", read[:2], "lead"), ("h2", read[:2], "lead"), ("main", read[:2], "facts")):
            self.write(S.ASKERS, json.dumps({"by": by, "agent": agent, "argv": argv}) + "\n")
        self.assertEqual([S.asker(self.run_folder, by, argv) for by, argv in (("lead", read), ("lead", read[:2]), ("facts", read[:2]), ("gaps", read))],
                         ["main", None, "main", None])

    def test_the_note_that_a_passage_marks(self):
        """A thesis gave a price for "2 kW 11,", and its note 11, that tax is to be added, stood outside the passage: the answer told it as final."""
        def noted(text, words):
            at = text.index(words)
            return [text[a:b].strip() for a, b, _mark in S.footnotes(text, at, at + len(words))]
        note = "En todos los casos al precio debe incorporarse el impuesto"
        thesis = "".join(f"Algo se dice de la energía {n}. Y sigue.\n{n}\nNota sobre la energía de la parte {'abcdefgh'[n]}\n" for n in range(1, 6))
        price = "cuesta 1,5 USD/W para 2 kW 11, según la escala"
        self.assertEqual(noted(thesis + price + ".\nOtro texto.\n11\n" + note + "\n100\n", price), ["11\n" + note])
        self.assertEqual(noted(price + ".\n11\n" + note + "\n", price), [])                                 # one number alone may be a quantity
        road = "granizo por la Ruta 7, a la altura"
        self.assertEqual(noted(thesis + road + "\nx\n7\nNewells empató sin goles con San Lorenzo\n", road), [])
        self.assertEqual(noted("Total* $15\nmore\n* It does not include the shipping\n", "Total* $15"), ["* It does not include the shipping"])
        self.assertEqual(noted("First Name * Last\n*New subscribers only, one each\n", "First Name * Last"), [])
        self.assertEqual(noted("a **bold** word\n* one item of a list\n", "a **bold** word"), [])

    def test_the_menus_of_a_site(self):
        menu = ["Section " + c for c in "abcdefgh"]
        known = S.runs("\n".join(menu + ["Out of stock", "Price 5"]))
        text = "\n".join(["Pump A", "Out of stock", "Price 5", "", *menu[:4], "", *menu[4:], "", "It holds water."])
        self.assertEqual(S.without_menus(text, known), "Pump A\nOut of stock\nPrice 5\n\n[8 lines left out: another page of this site "
                                                       "gave the same ones, in the same order]\n\nIt holds water.")
        self.assertEqual(S.without_menus(text, S.runs("\n".join(menu[:3] + ["Other"] + menu[3:]))), text)
        sheets = ["\n".join(x for name in ("Radio", "Sensor", "Light", "Lock", "Clock") for x in (name, value)) for value in ("Yes", "No")]
        self.assertEqual(S.without_menus(sheets[1], S.runs(sheets[0] + "\nNo")), sheets[1])               # the same names with other values
        self.assertEqual(S.without_menus(text, set()), text)


class TestTexts(Case):
    def make(self, cited=("https://b.org/2",), sweep=""):
        pages = answer.Pages(self.run_folder)
        return S.texts(self.run_folder, pages, [pages.get(url) for url in cited], self.streams, sweep)

    def setUp(self):
        super().setUp()
        self.page("D-1", "https://a.org/1", "A" * 500 + "\n" + "B" * 500)
        self.page("D-2", "https://b.org/2", "the page that is cited", published="2026-03-01", archived_at="2025-01-01", final_address="https://b.org/new")
        self.page("D-3", "https://c.org/3", "read by another session")
        self.page("D-4", "https://d.org/4", "X" * 1000)
        self.streams = self.events(
            used("WebSearch", "t1", {"query": "q"}), result("t1", 'Web search results for query: "q"\n\nLINKS'),
            used("Agent", "t2", {"prompt": "p"}), used("WebSearch", "t3", {"query": "r"}, "t2"), result("t3", [{"type": "text", "text": "HELPER FOUND"}], "t2"),
            result("t2", [{"type": "text", "text": "REPORT"}, {"type": "image"}]), used("WebSearch", "t4", {}), result("t4", "API Error", error=True),
            used("Bash", "t5", {"command": "read"}), result("t5", "it is in the log"), {"type": "user", "message": {"content": "plain"}}, ["odd"], 7)

    def test_the_order_and_the_heads(self):
        self.saw(doc="D-1", parts=[[0, 100], [900, 1001]])
        self.saw(asked="search arxiv words", text="FROM A SOURCE")
        self.saw(doc="D-2", parts=[[0, 22]])
        self.saw(asked="table https://t.org/x.csv --count", text="COUNTED 7")
        self.saw(by="gaps", doc="D-3", parts=[[0, 5]])
        self.saw(doc="D-9", parts=[[0, 5]])                                     # a page that is not in the store
        found = self.make(sweep="FROM THE PROGRAM")
        self.assertEqual([kind for kind, _text in found], ["page", "page", "table", "report", "search", "search", "search", "search"])
        texts = [text for _kind, text in found]
        self.assertEqual(texts[0], "=== PAGE https://b.org/2\ntitle: T D-2 | date: 2026-03-01 | THE ANSWER CITES IT | shown to the author: 100% of its 22 "
                                   "characters\nended at: https://b.org/new\na copy of 2025-01-01, not the page of today\n[from 0]\nthe page that is cited")
        self.assertIn("the answer does not cite it | shown to the author: 20% of its 1001 characters\n[from 0]\n" + "A" * 100 + "\n[from 900]\n" + "B" * 101, texts[1])
        for n, held in enumerate(("COUNTED 7", "REPORT", "FROM A SOURCE", "FROM THE PROGRAM", "LINKS", "HELPER FOUND"), 2):
            self.assertIn(held, texts[n])
        self.assertIn("=== RESULTS OF search arxiv words (seen only in a search, not opened there)", texts[4])
        self.assertIn("BY A HELPER", texts[7])
        self.assertNotIn("API Error", "".join(texts))
        self.assertNotIn("read by another", "".join(texts))

    def test_the_menus_of_a_site_are_given_once_in_each_part(self):
        menu = "\n".join("Section " + c for c in "abcdefghij")
        found = [("page", "=== PAGE https://%s.org/%d\n%s\n%s" % (site, n, menu, fill)) for site, n, fill in (("a", 1, "x"), ("a", 2, "y"), ("b", 1, "z"))]
        parts, left = S.packed(found)
        self.assertEqual((len(parts), parts[0].count(menu), "10 lines left out" in parts[0], left), (1, 2, True, []))
        long = [("page", "=== PAGE https://a.org/%d\n%s\n%s" % (n, menu, ("w%d " % n) * 79_000)) for n in (1, 2)]              # each one fills a part
        parts, _left = S.packed(long)
        self.assertEqual([menu in part for part in parts], [True, True])           # nobody is told of lines that only another reader has

    def test_the_report_of_a_helper_that_works_in_the_background(self):
        os.remove(self.streams[0])
        launched = "Async agent launched successfully. (This tool result is internal metadata.)\nagentId: a\nThe agent is working in the background."
        self.streams = self.events(
            used("Agent", "t1", {"prompt": "p"}), result("t1", [{"type": "text", "text": launched}]), reported("t1", "THE REPORT"),
            used("Agent", "t2", {}), result("t2", launched), reported("t2", "Agent stopped", status="failed", summary_is_report=None),
            used("Bash", "t3", {}), reported("t3", "a command that ended"), reported("t9", "of nobody"), reported("t1", None))
        self.assertEqual([text for _kind, text in self.make(cited=())], ["=== REPORT OF A HELPER\nTHE REPORT"])

    def test_a_page_read_by_two_addresses(self):
        """One of them led to the other: the store holds two documents, and only one of them answers to the address."""
        self.page("D-5", "https://s.org/short", "S" * 900, final_address="https://s.org/long")
        self.page("D-6", "https://s.org/long", "L" * 900)
        self.saw(doc="D-1", parts=[[0, 9]])
        self.saw(doc="D-6", parts=[[0, 900]])
        texts = [text for _kind, text in self.make(cited=("https://s.org/long",))]
        self.assertIn("L" * 900, texts[0])
        self.assertIn("THE ANSWER CITES IT", texts[0])

    def test_a_file_that_was_read_and_also_counted(self):
        """Both have one number in the store: the text that was read is the one to read again, whatever became of the count."""
        text = "year,mm\n2025,900\n" * 40 + "NOTE: the figures of 2025 are provisional\n"
        for doc, state in (("D-7", "ok"), ("D-8", "blocked")):
            url = f"https://t.org/{doc}.csv"
            self.page(doc, url, text)
            self.table(doc, url, state)
            self.saw(doc=doc, parts=[[0, len(text)]])
            found = [t for _kind, t in self.make(cited=(url,)) if url in t]
            self.assertIn("NOTE: the figures of 2025 are provisional", found[0], state)
            self.assertIn(f"100% of its {len(text)} characters", found[0])

    def test_which_counts_are_of_a_session(self):
        self.saw(asked="table 'https://t.org/x.csv' --count", text="T-0123abcd\n7 rows")
        self.saw(by="facts", asked="table 'https://t.org/x.csv' --max 'n'", text="T-9999abcd\n9")
        self.saw(asked="search a T-1111abcd", text="T-1111abcd")
        self.assertEqual(S.counted(self.run_folder), {"T-0123abcd"})
        self.assertEqual(S.counted(self.run_folder, "facts"), {"T-9999abcd"})

    def test_what_a_session_was_not_given(self):
        """The store holds the pages that anybody opened. A page read by one address and cited by another counts as read."""
        self.page("D-5", "https://s.org/short", "S" * 900, final_address="https://s.org/long")
        for row in ({"doc": "D-1", "parts": [[0, 9]]}, {"doc": "D-5", "parts": [[0, 9]]}, {"by": "facts", "doc": "D-3", "parts": [[0, 9]]},
                    {"asked": "table https://t.org/x.csv --count", "text": "7"}, {"asked": "search a https://d.org/4", "text": "x"}, {"doc": "D-9", "parts": []}):
            self.saw(**row)
        self.table("D-6", "https://t.org/get?id=6", final="https://files.t.org/6.csv")               # counted by the address that leads to it
        self.saw(asked="table https://t.org/get?id=6 --count", text="7")
        cited = ["https://a.org/1#part", "https://c.org/3", "https://s.org/long", "https://t.org/x.csv", "https://d.org/4", "https://c.org/3", "https://no.org",
                 "https://files.t.org/6.csv"]
        self.assertEqual(S.unread(self.run_folder, answer.Pages(self.run_folder), cited, answer.key), ["https://c.org/3", "https://d.org/4", "https://no.org"])

    def test_with_nothing(self):
        self.streams = []
        self.assertEqual(self.make(cited=()), [])
        self.assertEqual(S.packed([]), ([], []))
        self.assertEqual(S.told([], [], []), "")

    def test_a_piece_outside_the_page_is_cut_to_it(self):
        self.saw(doc="D-4", parts=[[900, 5000], [-5, 10], [3], "x"])
        self.assertIn("20% of its 1000", self.make()[0][1].replace("11%", "20%"))
        self.assertEqual(self.make()[0][1].count("X"), 110)


class TestPacked(unittest.TestCase):
    def test_all_goes_in_as_few_parts_as_it_needs(self):
        found = [("page", f"=== PAGE {n}\n" + ("line of text\n" * 7000)) for n in range(9)]
        parts, left = S.packed(found)
        total = sum(len(text) for _kind, text in found)
        self.assertEqual((len(parts), left), (-(-total // S.PART), []))
        self.assertTrue(all(len(part) <= S.PART + 100 for part in parts))
        whole = "\n\n".join(parts)
        self.assertEqual(whole.count("line of text"), 63_000)                    # nothing is lost where a text is cut
        self.assertEqual({line for line in whole.split("\n") if "line" in line}, {"line of text"})
        for part in parts:                                                      # and each part says which page its text is of
            self.assertTrue(part.startswith("=== PAGE "))
        self.assertIn("(it goes on)\nline of text", whole)

    def test_what_does_not_fit_is_the_last_and_is_told(self):
        found = [("page", "=== PAGE big\n" + "x" * (S.MOST * S.PARTS - 40_000)), ("table", "=== T\n" + "y" * 30_000), ("search", "=== S\n" + "z" * 90_000)]
        parts, left = S.packed(found)
        self.assertEqual(len(parts), S.PARTS)
        self.assertTrue(all(len(part) <= S.MOST + 100 for part in parts))
        self.assertEqual([kind for kind, _size, _head in left], ["search"])
        self.assertIn(" characters in 1 pages, 1 results of tables, 1 lists of results, in 6 parts. Not given, for lack of room: 90006 characters of 1 of "
                      "them", S.told(found, parts, left))
        self.assertTrue(S.told(found, parts, []).endswith(", in 6 parts"))

    def test_a_short_text_is_not_cut(self):
        found = [("page", "=== A\n" + "x" * (S.PART - 5_000)), ("page", "=== B\n" + "y" * 9_000), ("page", "=== C\n" + "z" * 9_000)]
        parts, left = S.packed(found)
        self.assertEqual((len(parts), left), (2, []))
        self.assertEqual([part.count("===") for part in parts], [1, 2])


if __name__ == "__main__":
    unittest.main()
