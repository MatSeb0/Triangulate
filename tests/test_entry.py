"""triangulate.py, as a person runs it. A false `claude`, no network: python3 -B tests/test_entry.py"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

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
        with open(self.claude, "w", encoding="utf-8") as fh:
            fh.write(f'#!/bin/sh\nexec "{sys.executable}" -I -S -B "{os.path.join(HERE, "false_claude.py")}" "$@"\n')
        os.chmod(self.claude, os.stat(self.claude).st_mode | stat.S_IXUSR)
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
        self.assertRegex(done.stdout, r"list prices: 1\.\d\d USD")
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
            self.assertIn("already going", self.run_it("go", "--request", other, "--folder", folder).stderr)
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
