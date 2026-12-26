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
import answer  # noqa: E402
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
        done = subprocess.run(["/bin/sh", "-c", command], cwd=self.folder, env={"PATH": os.environ["PATH"]}, capture_output=True, text=True,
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
        self.assertEqual(sorted(by), ["links", "read", "search", "sources", "table"])
        for command in COMMANDS:                             # and they are the forms of the guard and of common.md
            self.assertIsNotNone(guard.COMMAND.fullmatch("python3 -I " + PROGRAM + "/web.py " + command.split("web.py ")[1]), command)
        self.assertIn("arxiv (preprints)", self.shell(by["sources"]))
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

    def test_the_files_that_the_text_names(self):
        for path in set(re.findall(r"`(program/[\w./-]+)`", PART_B)):
            self.assertTrue(os.path.isfile(os.path.join(HOME, path)), path)
        for name in ("CLAUDE.md", "AGENTS.md", "GEMINI.md"):
            with open(os.path.join(HOME, name), encoding="utf-8") as fh:
                self.assertIn("Read INSTRUCTIONS.md.", fh.read())
        self.assertTrue(answer.VERDICTS)


if __name__ == "__main__":
    try:
        passed = unittest.main(exit=False).result.wasSuccessful()
    finally:
        shutil.rmtree(RUNS, ignore_errors=True)
    sys.exit(0 if passed else 1)
