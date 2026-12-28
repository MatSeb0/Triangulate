"""triangulate.py, as a person runs it. A false `claude`, no network: python3 -B tests/test_entry.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from test_research import false_claude  # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
HOME = os.path.dirname(HERE)
SETUP = """import sys, types
sys.dont_write_bytecode = True
sys.path[:0] = [{home!r}, {home!r} + "/program"]
web = types.ModuleType("web")
web.catalogue = lambda run: {{"alpha": "alpha (layer): what it holds"}}
web.results = lambda *a, **k: {{"outcome": "ok", "items": [], "warnings": []}}
web.open_page = lambda url, run: {{"address": url, "final_address": url, "state": "blocked", "reason": "http-403", "archived_at": None, "text": ""}}
sys.modules["web"] = web
import triangulate
sys.exit(triangulate.main({argv!r}))
"""


class Case(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        os.makedirs(os.path.join(self.base, "bin"))
        self.claude = os.path.join(self.base, "bin", "claude")
        false_claude(self.claude)
        self.request = os.path.join(self.base, "My question.txt")
        with open(self.request, "w", encoding="utf-8") as fh:
            fh.write("How do tides work?\n")

    def run_it(self, *argv, plan=(), path=None):
        env = {"PATH": path or os.path.join(self.base, "bin") + ":/usr/bin:/bin", "HOME": self.base, "FALSE_DIR": self.base,
               "FALSE_PLAN": json.dumps(list(plan))}
        return subprocess.run([sys.executable, "-B", "-c", SETUP.format(home=HOME, argv=list(argv))], env=env, cwd=self.base,
                              capture_output=True, text=True, timeout=90)

    def calls(self):
        with open(os.path.join(self.base, "calls.jsonl"), encoding="utf-8") as fh:
            return len(fh.readlines())


class TestEntry(Case):
    def test_a_research_from_a_file(self):
        done = self.run_it("go", "--request", "My question.txt", "--language", "en")
        self.assertEqual(done.returncode, 0, done.stderr)
        folder = os.path.join(self.base, "triangulate-research", "My-question")
        report = done.stdout.split("The answer is in ")[1].split("\n")[0]
        self.assertTrue(report.startswith(folder + "/tmp/triangulate/"))
        for name in ("report.md", "checks.md", "run-report.json", "request.md"):
            self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(report), name)), name)
        self.assertRegex(done.stdout, r"list prices: 6\.\d\d USD")
        self.assertNotIn('"type"', done.stdout)                      # the events go to their file
        calls = self.calls()
        self.assertIn("Finished before", self.run_it("go", "--folder", folder).stdout)
        self.assertEqual(self.calls(), calls)

    def test_a_limit_and_the_same_command(self):
        plan = [{"at": "lead", "do": "limit"}]
        folder = os.path.join(self.base, "mine")
        first = self.run_it("go", "--request", self.request, "--folder", "mine", plan=plan)
        self.assertEqual(first.returncode, 3)
        self.assertIn("the same command goes on", first.stdout)
        self.assertEqual(self.run_it("go", "--request", self.request, "--folder", "mine", plan=plan).returncode, 0)
        self.assertEqual(len([n for n in os.listdir(folder + "/tmp/triangulate") if n != "run.lock"]), 1)

    def test_the_cost_is_told_before_the_research(self):
        said = self.run_it("go", "--request", self.request).stdout
        self.assertRegex(said.split("The answer is in")[0], r"A wide question may cost about \d+ USD at list prices")
        self.assertNotIn("A wide question", self.run_it("probe").stdout)

    def asked_youtube(self, name, day, outcome="ok"):
        run = os.path.join(self.base, "triangulate-research", name, "tmp", "triangulate", "20200101-000000-abcd")
        os.makedirs(run)
        with open(os.path.join(run, "requests.jsonl"), "w", encoding="utf-8") as fh:
            fh.write('not json\n{"ts": "%sT10:00:00Z", "api": "youtube", "outcome": "%s"}\n' % (day, outcome))
        return os.path.dirname(os.path.dirname(os.path.dirname(run)))

    def test_what_youtube_gave_is_told_when_its_thirty_days_are_over(self):
        old, refused = self.asked_youtube("old one", "2020-01-01"), self.asked_youtube("refused", "2020-01-01", "refused")
        new = self.asked_youtube("new", datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        said = self.run_it("go", "--request", self.request).stdout
        self.assertIn("30 days", said)
        self.assertIn(old, said)
        self.assertNotIn(refused, said)
        self.assertNotIn(new, said)
        self.assertTrue(os.path.isdir(old))                          # it is told, and nothing is deleted
        self.assertNotIn("30 days", self.run_it("probe").stdout)

    def test_a_research_in_a_hidden_folder_is_reminded_too(self):
        hidden = self.asked_youtube(".hidden", "2020-01-01")
        self.assertIn(hidden, self.run_it("go", "--request", self.request).stdout)

    def test_a_log_that_cannot_be_read_stops_nothing(self):
        far, closed = self.asked_youtube("far", "9999-12-30"), self.asked_youtube("closed", "2020-01-01")
        log = os.path.join(closed, "tmp", "triangulate", "20200101-000000-abcd", "requests.jsonl")
        os.chmod(log, 0)
        old = self.asked_youtube("old", "2020-01-01")
        done = self.run_it("go", "--request", self.request)
        os.chmod(log, 0o600)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(old, done.stdout)
        self.assertNotIn(far, done.stdout)

    def test_a_file_of_keys_that_others_can_read_is_told(self):
        place = os.path.join(self.base, ".config", "triangulate", "keys.env")
        os.makedirs(os.path.dirname(place))
        with open(place, "w", encoding="utf-8") as fh:
            fh.write("KEENABLE_API_KEY=an-invented-key\n")
        for mode, told in ((0o600, False), (0o644, True)):
            os.chmod(place, mode)
            said = self.run_it("probe").stdout
            self.assertEqual("chmod 600" in said, told, said)
            self.assertNotIn("an-invented-key", said)

    def test_the_language_asked_for_when_it_goes_on(self):
        plan = [{"at": "lead", "do": "limit"}]
        for first, second, wanted in ((None, "es", "(no pude abrir esta página)"), ("es", None, "(no pude abrir esta página)"),
                                      ("es", "en", "(I could not open this page)")):
            with self.subTest(first=first, second=second):
                self.setUp()
                command = ["go", "--request", self.request]
                self.assertEqual(self.run_it(*command, *(["--language", first] if first else []), plan=plan).returncode, 3)
                done = self.run_it(*command, *(["--language", second] if second else []), plan=plan)
                with open(done.stdout.split("The answer is in ")[1].split("\n")[0], encoding="utf-8") as fh:
                    self.assertIn(wanted, fh.read())

    def test_a_language_that_the_notices_do_not_have_is_refused(self):
        for given in ("spanish", "de", ""):
            with self.subTest(given=given):
                done = self.run_it("go", "--request", self.request, "--language", given)
                self.assertEqual(done.returncode, 2)
                self.assertIn("en, es, pt or fr", done.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.base, "calls.jsonl")))
        self.assertEqual(self.run_it("go", "--request", self.request, "--language", "es-AR").returncode, 0)

    def test_another_language_for_what_is_finished_is_told(self):
        self.run_it("go", "--request", self.request, "--language", "es")
        self.assertNotIn("--language", self.run_it("go", "--request", self.request, "--language", "es-AR").stdout)
        self.assertNotIn("--language", self.run_it("go", "--request", self.request).stdout)
        self.assertIn("finished with --language es", self.run_it("go", "--request", self.request, "--language", "en").stdout)

    def test_a_request_that_is_not_plain_text_says_what_to_do(self):
        for data in ("¿Qué son las mareas?".encode("latin-1"), "Tides".encode("utf-16"), b"PK\x03\x04\xff\xfe"):
            with open(self.request, "wb") as fh:
                fh.write(data)
            said = self.run_it("go", "--request", self.request).stderr
            self.assertIn("plain text in UTF-8", said)
            self.assertNotIn("UnicodeDecodeError", said)

    def test_an_old_claude_is_refused_before_any_cost(self):
        """It would add to a prompt the file that a page names after "@"."""
        os.rename(self.claude, self.claude + "-real")
        for number, stopped in (("2.1.298", True), ("1.9.900", True), ("v2.1.100", True), ("node 22.1.0\n2.1.100", True), ("mise 1.2.3\n2.1.358", False),
                                ("2.1.299", False), ("2.2.0", False), ("no number", False)):
            with self.subTest(number=number):
                with open(self.claude, "w", encoding="utf-8") as fh:
                    fh.write('#!/bin/sh\n[ "$1" = --version ] && echo "%s (Claude Code)" && exit\nexec "$0-real" "$@"\n' % number)
                os.chmod(self.claude, 0o700)
                done = self.run_it("probe")
                self.assertEqual("claude update" in done.stderr, stopped, done.stderr)
                self.assertEqual(done.returncode != 0, stopped)

    def test_a_folder_that_cannot_be_written_is_told_in_words(self):
        closed = os.path.join(self.base, "closed")
        os.makedirs(closed, mode=0o500)
        done = self.run_it("go", "--request", self.request, "--folder", os.path.join(closed, "x"))
        self.assertIn("STOP: the folder cannot be written", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        used = os.path.join(self.base, "used")
        self.assertEqual(self.run_it("go", "--request", self.request, "--folder", used).returncode, 0)
        with open(self.request, "a", encoding="utf-8") as fh:
            fh.write("And in rivers?\n")
        for place, mode in ((used, 0), (os.path.join(used, "events.jsonl"), 0o400), (os.path.join(used, "tmp", "triangulate"), 0o500)):
            with self.subTest(place=place):
                before = os.stat(place).st_mode
                os.chmod(place, mode)
                done = self.run_it("go", "--request", self.request, "--folder", used)
                os.chmod(place, before)
                self.assertNotEqual(done.returncode, 0)
                self.assertRegex(done.stderr, "^STOP: ")
                self.assertIn("the same command goes on" if place.endswith("triangulate") else "Give another with --folder", done.stderr)
                self.assertNotIn("Traceback", done.stderr)

    def test_a_probe_or_a_refused_command_leaves_the_question_as_it_was(self):
        import fcntl
        folder = os.path.join(self.base, "mine")
        self.run_it("go", "--request", self.request, "--folder", folder)
        place = os.path.join(folder, "request.md")
        self.run_it("probe", "--folder", folder)
        with open(place, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "How do tides work?\n")
        other = os.path.join(self.base, "other.txt")
        with open(other, "w", encoding="utf-8") as fh:
            fh.write("Another question\n")
        with open(os.path.join(folder, "tmp", "triangulate", "run.lock"), "a", encoding="ascii") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            said = self.run_it("go", "--request", other, "--folder", folder).stderr
            for words in ("already going", folder, "--folder"):
                self.assertIn(words, said)
        with open(place, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "How do tides work?\n")
        self.assertIn("Finished before", self.run_it("go", "--folder", folder).stdout)
        self.run_it("go", "--request", other, "--folder", folder)
        with open(place, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "Another question\n")

    def test_each_probe_is_a_new_one(self):
        self.assertEqual(self.run_it("probe").returncode, 0)
        calls = self.calls()
        self.assertGreater(calls, 0)
        self.assertEqual(self.run_it("probe").returncode, 0)
        self.assertEqual(self.calls(), 2 * calls)

    def test_a_folder_of_something_else_is_not_taken(self):
        project = os.path.join(self.base, "project")
        os.makedirs(project)
        with open(os.path.join(project, "notes.txt"), "w", encoding="utf-8") as fh:
            fh.write("mine")
        for folder in (project, self.base):
            for command in (("go", "--request", self.request), ("probe",)):
                with self.subTest(folder=folder, command=command):
                    done = self.run_it(*command, "--folder", folder)
                    self.assertNotEqual(done.returncode, 0)
                    self.assertIn("is used for something else", done.stderr)
                    self.assertFalse(os.path.exists(os.path.join(folder, ".claude")))
        self.assertEqual(os.listdir(project), ["notes.txt"])
        self.assertFalse(os.path.exists(os.path.join(self.base, "calls.jsonl")))

    def test_an_empty_folder_and_our_own_are_taken(self):
        new = os.path.join(self.base, "new")
        os.makedirs(new)
        self.assertEqual(self.run_it("probe", "--folder", new).returncode, 0)
        self.assertEqual(self.run_it("go", "--request", self.request, "--folder", new).returncode, 0)
        shutil.rmtree(os.path.join(new, ".claude"))                      # as the message on other rules says
        self.assertIn("Finished before", self.run_it("go", "--folder", new).stdout)
        stopped = os.path.join(self.base, "stopped")
        os.makedirs(os.path.join(stopped, ".claude"))
        self.assertEqual(self.run_it("probe", "--folder", stopped).returncode, 0)

    def test_what_stops_before_any_cost(self):
        empty = os.path.join(self.base, "empty.txt")
        with open(empty, "w", encoding="utf-8") as fh:
            fh.write(" \n")
        other = os.path.join(self.base, "other")
        os.makedirs(os.path.join(other, ".claude"))
        with open(os.path.join(other, ".claude", "settings.json"), "w", encoding="utf-8") as fh:
            fh.write("{}")
        for argv, path, said in ((("go", "--request", "none.txt"), None, "cannot be read"),
                                 (("go", "--request", empty), None, "the request is empty"),
                                 (("go", "--folder", "empty"), None, "there is no request"),
                                 (("go", "--request", self.request, "--folder", other), None, "has other rules"),
                                 (("go", "--request", self.request, "--folder", os.path.join(HOME, "runs", "x")), None, "outside the program's"),
                                 (("go", "--request", self.request), "/nowhere", "is not installed"), (("go",), None, "needs --request")):
            with self.subTest(said=said):
                done = self.run_it(*argv, path=path)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(said, done.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.base, "calls.jsonl")))
        self.assertFalse(os.path.exists(os.path.join(HOME, "runs", "x")))


if __name__ == "__main__":
    unittest.main()
