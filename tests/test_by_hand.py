"""The commands of INSTRUCTIONS.md, part B, as an assistant without Claude Code runs them in a shell: python3 -B tests/test_by_hand.py

The commands are taken from that text, so that it cannot say one that does not work. Those that ask the network are answered
here by a false one, in this process; what they stored is then read by the real command, in a shell.
"""
import contextlib
import io
import os
import re
import shlex
import shutil
import subprocess
import sys
import unittest
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from test_web import PROGRAM, RUNS, WebCase, article, web  # noqa: E402
import guard  # noqa: E402
import test_tables  # noqa: E402  (its false network for files)

HOME = os.path.dirname(PROGRAM)
with open(os.path.join(HOME, "INSTRUCTIONS.md"), encoding="utf-8") as handle:
    PART_B = handle.read().split("## Part B")[1]
COMMANDS = re.findall(r'`(TRIANGULATE_RUN="\$PWD/runs/NAME" python3 -I program/web\.py [^`]+)`', PART_B)
FEED = (b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2506.00001v1</id>'
        b"<title>Coral reef counts</title><published>2025-06-08T01:33:05Z</published></entry></feed>")


class TestByHand(WebCase):
    def setUp(self):
        super().setUp()
        os.symlink(PROGRAM, os.path.join(self.folder, "program"))              # the folder of the repository, with its runs/ apart
        self.run_folder = os.path.join(self.folder, "runs", "NAME")
        os.makedirs(self.run_folder)

    def shell(self, command):
        done = subprocess.run(["/bin/sh", "-c", command], cwd=self.folder, env={"PATH": os.environ["PATH"], "HOME": self.folder}, capture_output=True, text=True,
                              timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, ""), command)
        return done.stdout

    def here(self, command):
        """The same command in this process, where the network is false."""
        words = shlex.split(command)[4:]
        with contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO(), encoding="utf-8")) as out, \
                mock.patch.dict(os.environ, TRIANGULATE_RUN=self.run_folder), mock.patch.object(web, "_env", lambda: self.env):
            code = web.main(words)
            out.flush()
            text = out.buffer.getvalue().decode("utf-8")
        self.assertEqual(code, 0, text)
        return text

    def test_the_commands_of_the_text(self):
        by = {command.split("web.py ")[1].split()[0]: command for command in COMMANDS}
        self.assertEqual(sorted(by), ["calc", "links", "read", "search", "sources", "table"])
        for command in COMMANDS:                             # and they are the forms of the guard and of common.md
            self.assertIsNotNone(guard.COMMAND.fullmatch("python3 -I " + PROGRAM + "/web.py " + command.split("web.py ")[1]), command)
        self.assertIn("arxiv (preprints)", self.shell(by["sources"]))
        self.assertIn("price / years = 90", self.shell(by["calc"]))
        self.assertNotIn("searxng", self.shell(by["sources"]))                 # without that service, it is not offered
        page = article("Some words of a page.").replace(b"</body>", b'<a href="https://example.org/other">The original study</a></body>')
        self.add("https://example.org/page", page)
        self.add("https://example.org/data.csv", b"year,amount\n2024,2\n2024,3\n2025,7\n", headers=(("Content-Type", "text/csv"),))
        self.t.add("https://export.arxiv.org/api/query", body=FEED)
        real = self.t.send
        self.t.send = lambda **given: real(**dict(given, target=given["target"].split("?")[0]))
        self.assertIn("https://arxiv.org/abs/2506.00001", self.here(by["search"]))
        self.here(by["read"])
        with mock.patch.object(web, "ToFile", lambda path, cap: test_tables.Saving(self.t, path, cap)):
            self.here(by["table"])
        sent = len(self.t.requests)
        # The real commands, in a shell: they answer from the run's folder.
        self.assertIn("Some words of a page", self.shell(by["read"]))
        self.assertIn("https://example.org/other", self.shell(by["links"]))
        self.assertRegex(self.shell(by["table"]), r"2024\D+5\b")
        quote = by["read"].replace("'words'", "'Some words of a page. Number 7.'")
        self.assertIn("Some words of a page. Number 7.", self.shell(quote))
        self.assertEqual(len(self.t.requests), sent)

    def test_an_agent_with_only_the_common_rules_can_open_a_page(self):
        """What the text says to put in the forms of common.md is enough to run them; without the run's folder they fail."""
        self.add("https://example.org/page", article("Some words of a page."))
        self.here('TRIANGULATE_RUN="$PWD/runs/NAME" python3 -I program/web.py read \'https://example.org/page\'')
        with open(os.path.join(PROGRAM, "prompts", "common.md"), encoding="utf-8") as fh:
            forms = re.findall(r"^  (python3 -I \{web\} .+)$", fh.read(), re.M)
        self.assertEqual(len(forms), 6)
        form = next(form for form in forms if " read " in form).split(" [")[0].replace("{web}", "program/web.py").replace(
            "https://address", "https://example.org/page")
        self.assertIn("Some words of a page", self.shell('TRIANGULATE_RUN="$PWD/runs/NAME" ' + form))
        self.assertEqual(subprocess.run(["/bin/sh", "-c", form], cwd=self.folder, env={"PATH": os.environ["PATH"], "HOME": self.folder}, capture_output=True).returncode, 2)
        before = PART_B.split("\n1. ")[0]                                     # so the text says it before the first step, for all of them
        self.assertIn("`{web}` is `program/web.py`", before)
        self.assertRegex(before, r"(?s)agent or a helper.*knows nothing.*common\.md.*TRIANGULATE_RUN=")

    def test_each_field_of_a_named_prompt_is_explained(self):
        for name in sorted(set(re.findall(r"`(?:program/prompts/)?([\w-]+\.md)`", PART_B))):
            path = os.path.join(PROGRAM, "prompts", name)
            if os.path.exists(path):
                with open(path, encoding="utf-8") as fh:
                    for field in sorted(set(re.findall(r"\{(\w+)\}", fh.read()))):
                        with self.subTest(prompt=name, field=field):
                            self.assertIn("`{%s}`" % field, PART_B)

    def test_nobody_is_sent_to_the_files_of_the_pages(self):
        """They hold also the words that a page hides, which `read` gives to nobody."""
        said = [line for line in PART_B.split("\n") if "pages/" in line]
        self.assertEqual(len(said), 1)
        self.assertRegex(said[0], r"[Nn]obody opens the files of `runs/NAME/pages/`")

    def test_every_count_is_checked(self):
        review = PART_B.split("\n7. ")[1]
        self.assertRegex(review.split("\n8. ")[1], r"T-")

    def test_the_reader_of_what_was_left_out_is_given_what_it_reads(self):
        """Its own file says that it has no tools and that all is above: by hand neither is so, and who launches it has to say it."""
        said = next(line for line in PART_B.split("\n") if line.strip().startswith("- `program/prompts/left-out.md`"))
        self.assertRegex(said, r"[Gg]ive it `opened\.md`")
        self.assertRegex(said, r"tables.*helpers")
        self.assertRegex(said, r"tell it that it has tools")

    def test_what_is_missing_by_hand_is_told(self):
        with open(os.path.join(HOME, "README.md"), encoding="utf-8") as fh:
            by_hand = next(line for line in fh if line.startswith("By hand there is no automatic last check"))
        for text in (PART_B.split("\n\n")[1], by_hand):
            self.assertIn("no record of the cost", text)

    def test_what_a_closed_network_looks_like(self):
        self.assertRegex(PART_B, r"`dead: dns` on every page, or `down` from every source")

    def test_the_files_that_the_text_names(self):
        for path in set(re.findall(r"`(program/[\w./-]+)`", PART_B)):
            self.assertTrue(os.path.exists(os.path.join(HOME, path)), path)
        for name in ("CLAUDE.md", "AGENTS.md", "GEMINI.md"):
            with open(os.path.join(HOME, name), encoding="utf-8") as fh:
                self.assertIn("Read INSTRUCTIONS.md.", fh.read())
        # Every part of the method that an assistant can do by hand is named: what is left out is only of the program.
        with os.scandir(os.path.join(PROGRAM, "prompts")) as files:
            left = {entry.name for entry in files} - set(re.findall(r"`program/prompts/([\w-]+\.md)`", PART_B))
        self.assertEqual(left, {"repair.md"})


class TestReadme(unittest.TestCase):
    """What README.md says to a person, against the program."""

    def setUp(self):
        with open(os.path.join(HOME, "README.md"), encoding="utf-8") as fh:
            self.text = fh.read()

    def test_the_price_stands_before_the_command_that_spends_it(self):
        self.assertLess(self.text.index(" USD"), self.text.index("python3 triangulate.py go"))

    def test_the_price_is_the_one_that_the_command_tells(self):
        with open(os.path.join(HOME, "triangulate.py"), encoding="utf-8") as fh:
            told = re.search(r'^COST = ".*?about (\d+) USD', fh.read(), re.M).group(1)
        for part in (self.text.split("python3 triangulate.py go")[0], self.text.split("## What it costs")[1].split("\n## ")[0]):
            self.assertIn(f"about {told} USD", part)
            self.assertNotRegex(part, r"no real research|\bestimate\b")

    def test_every_part_of_the_record_is_explained(self):
        """The headings of checks.md, as research.py writes them, stand in the text."""
        with open(os.path.join(PROGRAM, "research.py"), encoding="utf-8") as fh:
            headings = [h.strip().rstrip(",") for h in re.findall(r'"## ([^"]+)"', fh.read())]
        self.assertGreater(len(headings), 10)
        for heading in headings:
            first = re.split(r",| that | of the | to the |:", heading)[0]
            with self.subTest(heading=heading):
                self.assertIn(first.casefold(), self.text.casefold())

    def test_every_official_interface_is_named(self):
        import ways
        names = {"pubmed": "PubMed", "europe": "Europe PMC", "stack": "Stack Exchange", "bluesky": "Bluesky", "x-": "X", "eur": "EUR-Lex", "youtube": "YouTube"}
        rule = self.text.split("## The rule on blocks")[1].split("\n## ")[0]
        self.assertEqual(len(ways.INTERFACES), len(names))
        for name in names.values():
            self.assertRegex(rule, r"\b%s\b" % name)


if __name__ == "__main__":
    try:
        passed = unittest.main(exit=False).result.wasSuccessful()
    finally:
        shutil.rmtree(RUNS, ignore_errors=True)
    sys.exit(0 if passed else 1)
