"""The commands that common.md gives to the agents, run in a shell, and what the files for people say: python3 -B tests/test_commands.py

They are taken from that text, so that it cannot give one that does not work. Those that ask the network are answered here
by a false one, in this process; what they stored is then read by the real command, in a shell.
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
with open(os.path.join(PROGRAM, "prompts", "common.md"), encoding="utf-8") as handle:
    FORMS = re.findall(r"^  (python3 -I \{web\} .+)$", handle.read(), re.M)
FEED = (b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2506.00001v1</id>'
        b"<title>Coral reef counts</title><published>2025-06-08T01:33:05Z</published></entry></feed>")


def filled(form):
    """The form as an agent gives it: without what is optional, and with a source and an address."""
    command = re.sub(r" \[[^\]]*\]", "", form).replace("{web}", PROGRAM + "/web.py").replace("<source> 'words'", "arxiv 'coral reef counts'")
    return command.replace("https://address", "https://example.org/data.csv" if " table " in form else "https://example.org/page")


class TestCommands(WebCase):
    def shell(self, command, code=0, **env):
        done = subprocess.run(["/bin/sh", "-c", command], cwd=self.folder, env={"PATH": os.environ["PATH"], "HOME": self.folder, **env}, capture_output=True,
                              text=True, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (code, ""), command)
        return done.stdout

    def here(self, command):
        """The same command in this process, where the network is false."""
        with contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO(), encoding="utf-8")) as out, \
                mock.patch.dict(os.environ, TRIANGULATE_RUN=self.folder), mock.patch.object(web, "_env", lambda: self.env):
            code = web.main(shlex.split(command)[3:])
            out.flush()
            text = out.buffer.getvalue().decode("utf-8")
        self.assertEqual(code, 0, text)
        return text

    def test_the_commands_of_the_text(self):
        by = {form.split("{web} ")[1].split()[0]: filled(form) for form in FORMS}
        self.assertEqual(sorted(by), ["calc", "links", "read", "search", "sources", "table"])
        whole = [filled(form.replace(" [options]", "").replace("[", "").replace("]", "")) for form in FORMS]          # with what is optional
        self.assertEqual({word for command in whole for word in command.split() if word.startswith("--")}, {"--find", "--from", "--lang"})
        for command in [*by.values(), *whole]:
            self.assertIsNotNone(guard.COMMAND.fullmatch(command), command)
        run = {"TRIANGULATE_RUN": self.folder}
        self.assertIn("arxiv (preprints)", self.shell(by["sources"], **run))
        self.assertIn("price / years = 90", self.shell(by["calc"], **run))
        self.assertNotIn("searxng", self.shell(by["sources"], **run))          # without that service, it is not offered
        page = article("Some words of a page.", 900).replace(b"</body>", b'<a href="https://example.org/other">The original study</a></body>')
        self.add("https://example.org/page", page)
        self.add("https://example.org/data.csv", b"year,amount\n2024,2\n2024,3\n2025,7\n", headers=(("Content-Type", "text/csv"),))
        self.t.add("https://export.arxiv.org/api/query", body=FEED)
        real = self.t.send
        self.t.send = lambda **given: real(**dict(given, target=given["target"].split("?")[0]))
        self.assertIn("https://arxiv.org/abs/2506.00001", self.here(by["search"]))
        self.here(by["read"])
        by["table"] += " --by 'year' --sum 'amount'"
        with mock.patch.object(web, "ToFile", lambda path, cap: test_tables.Saving(self.t, path, cap)):
            self.here(by["table"])
        sent = len(self.t.requests)
        # The real commands, in a shell: they answer from the run's folder.
        self.assertIn("Some words of a page", self.shell(by["read"], **run))
        self.assertIn("https://example.org/other", self.shell(by["links"], **run))
        self.assertRegex(self.shell(by["table"], **run), r"2024\D+5\b")
        self.assertNotIn("Number 880.", self.shell(by["read"], **run))         # it is beyond the first part of the page
        self.assertIn("Some words of a page. Number 880.", self.shell(by["read"] + " --find 'Some words of a page. Number 880.'", **run))
        self.assertEqual(len(self.t.requests), sent)

    def test_without_the_folder_of_the_run_nothing_is_done(self):
        self.assertIn("TRIANGULATE_RUN does not name the run folder", self.shell(filled(FORMS[0]), code=2))


class TestInstructions(unittest.TestCase):
    """The prompts were written for Claude and tried only with it: no file offers the method to another assistant."""

    def test_only_claude_is_served(self):
        with os.scandir(HOME) as files:
            self.assertEqual({entry.name for entry in files} & {"AGENTS.md", "GEMINI.md", "CLAUDE.md"}, {"CLAUDE.md"})
        for name in ("CLAUDE.md", "INSTRUCTIONS.md", "README.md"):
            with open(os.path.join(HOME, name), encoding="utf-8") as fh:
                self.assertNotRegex(fh.read(), r"(?i)gemini|chatgpt|codex|\bpart [ab]\b|by hand", name)

    def test_claude_is_sent_to_the_instructions(self):
        with open(os.path.join(HOME, "CLAUDE.md"), encoding="utf-8") as fh:
            self.assertIn("Read INSTRUCTIONS.md.", fh.read())

    def test_the_command_and_the_files_that_the_instructions_name(self):
        done = subprocess.run([sys.executable, "-B", os.path.join(HOME, "triangulate.py"), "go", "--help"], capture_output=True, text=True, timeout=60)
        options = set(re.findall(r"--[a-z]+", done.stdout))
        with open(os.path.join(PROGRAM, "research.py"), encoding="utf-8") as fh:
            writes = fh.read()
        for name in ("INSTRUCTIONS.md", "README.md"):
            with open(os.path.join(HOME, name), encoding="utf-8") as fh:
                given = re.findall(r"python3 triangulate\.py go [^`\n]+", fh.read())
            self.assertTrue(given, name)
            for command in given:
                self.assertLessEqual(set(re.findall(r"--[a-z]+", command)), options, command)
        with open(os.path.join(HOME, "INSTRUCTIONS.md"), encoding="utf-8") as fh:
            for name in set(re.findall(r"`([\w-]+\.md)`", fh.read())):
                self.assertIn(f'"{name}"', writes)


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
