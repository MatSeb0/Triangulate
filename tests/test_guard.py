"""Tests of guard.py, run as Claude Code runs it: python3 -B tests/test_guard.py"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
PROGRAM = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "program")
sys.path.insert(0, PROGRAM)
import guard  # noqa: E402

GUARD = os.path.join(PROGRAM, "guard.py")
WEB = "python3 -I " + os.path.join(PROGRAM, "web.py") + " "
PAGE = WEB + "read 'https://example.org/a'"


def denied(raw: bytes) -> bool:
    """What the hook answers in a process of its own; anything but a clean allow or a clean denial is an error."""
    done = subprocess.run([sys.executable, "-I", GUARD], input=raw, capture_output=True, timeout=30)
    if done.returncode != 0 or done.stderr:
        raise AssertionError((done.returncode, done.stderr))
    if not done.stdout:
        return False
    answer = json.loads(done.stdout)["hookSpecificOutput"]
    return (answer["hookEventName"], answer["permissionDecision"], bool(answer["permissionDecisionReason"])) == (
        "PreToolUse", "deny", True)


def bash(command: object) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


GOOD = (
    PAGE, PAGE + "\n", PAGE + " --find 'rent law'", PAGE + " --from 8000", PAGE + " --find 'x' --from 16000",
    WEB + "read 'http://example.org/a?b=1&c=(2);d=$3|4%27'", WEB + "links 'https://example.org/a' --find 'ley 27.551'",
    WEB + "table 'https://example.org/a.csv'", WEB + "table 'https://example.org/a.zip' --part 'x/a.xlsx' --sheet 'Hoja 1' --header 3",
    WEB + "table 'https://example.org/a' --where 'año=2020..2025' --where 'tipo=a;b|c' --by 'x' --by '#2' --sum 'm3 (total)' --mean 'y' "
    "--min 'z' --max 'z' --share 'z' --times '1000/365' --count --sort 'sum of y' --desc --limit 40 --decimal comma", WEB + "table 'https://example.org/a' --select '$(ls)'",
    WEB + "calc 'a = 540; (a / 6) * 1.21 - 2 ** 3'", WEB + "calc 'round(1.5, 0); $(ls) `ls`'",
    WEB + "links 'https://example.org/a'", WEB + "sources", WEB + "search eur-lex 'arrecifes de coral' --lang es",
    WEB + "search arxiv 'cost > 5; \"exact words\" `a` $(b) | c \\'",     # between single quotes the shell reads nothing
)
BAD = (
    "", " ", "ls", "python3 -I web.py sources", "python3 " + os.path.join(PROGRAM, "web.py") + " sources",
    "python3 -I " + os.path.join(PROGRAM, "research.py") + " go", "python3 -I " + os.path.join(PROGRAM, "web.pyc") + " sources",
    "python3 -I " + PROGRAM + "/lib/../web.py sources", "python3 -c 'import os'", "TRIANGULATE_RUN=/tmp " + PAGE, "timeout 9 " + PAGE,
    PAGE + "; ls", PAGE + ";ls", PAGE + " && ls", PAGE + " || ls", PAGE + " & ls", PAGE + " &", PAGE + " | sh", PAGE + "|sh",
    PAGE + " > /tmp/x", PAGE + " >> x", PAGE + " 2>&1", PAGE + " < /etc/passwd", PAGE + " <(ls)", PAGE + " $(ls)", PAGE + " `ls`",
    PAGE + " $HOME", PAGE + "\nls", PAGE + "\r\nls", PAGE + "\\\nls", "ls\n" + PAGE, PAGE + " # x", PAGE + " {a,b}", PAGE + " *",
    PAGE + "''", PAGE + "'; ls '", PAGE + "$'\\n'", PAGE + "\"$(ls)\"",
    WEB + "read https://example.org/a", WEB + 'read "https://example.org/a"', WEB + 'read "https://example.org/$(ls)"',
    WEB + "read 'https://example.org/a\nb'", WEB + "read 'https://example.org/a b'", WEB + "read 'https://example.org/a",
    WEB + "read 'https://example.org/'$(ls)''", WEB + "read '-o'", WEB + "read '--find' 'https://example.org/'",
    WEB + "read 'file:///etc/passwd'", WEB + "read -- 'https://example.org/a'", WEB + "read '/etc/passwd'",
    PAGE + " --find x", PAGE + " --find '-x'", PAGE + " --find 'a\nb'", PAGE + " --find 'a\x00b'", PAGE + " --find ''",
    PAGE + " --from -5", PAGE + " --from 8000x", PAGE + " --from $(ls)", PAGE + " --output 'x'", PAGE + " 'https://b.example.org/'",
    WEB + "table", WEB + "table 'a.csv'", WEB + "table '/etc/passwd'", WEB + "table 'https://example.org/a' --by x",
    WEB + "table 'https://example.org/a' --by '-x'", WEB + "table 'https://example.org/a' --limit x", WEB + "table 'https://example.org/a' "
    "--decimal '.'", WEB + "table 'https://example.org/a' --eval 'x'", WEB + "table 'https://example.org/a' --count; ls",
    WEB + "table 'https://example.org/a' --sum 'x' > y", WEB + "table 'https://example.org/a' --find 'x'",
    WEB + "table 'https://example.org/a' --count --count=$(ls)", WEB + "table 'https://example.org/a'" + " --count" * 31,
    WEB + "links '-x'", WEB + "links 'https://example.org/a' --from 5", WEB + "sources x", WEB + "sources; ls",
    WEB + "search 'arxiv' 'x'", WEB + "search arxiv x", WEB + "search arxiv '--help'", WEB + "search ../x 'x'",
    WEB + "search -h 'x'", WEB + "search arxiv 'x' --lang $(ls)", WEB + "search arxiv 'x' --lang 'es'", WEB + "delete 'x'", WEB,
    WEB + "calc", WEB + "calc 1+1", WEB + "calc '1+1'; ls", WEB + "calc '-1'", WEB + "calc '1' '2'", WEB + "calc \"$(ls)\"", WEB + "calc '1' > x",
)


class TestGuard(unittest.TestCase):
    def test_the_forms_pass(self):
        for command in GOOD:
            with self.subTest(command=command):
                self.assertIsNone(guard.refusal(bash(command)))

    def test_everything_else_is_denied(self):
        for command in BAD:
            with self.subTest(command=command):
                self.assertTrue(guard.refusal(bash(command)))

    def test_what_passes_reaches_the_program_as_it_was_written(self):
        """The shell gives web.py the very words between the quotes, and runs nothing else."""
        show = "import sys, json; print(json.dumps(sys.argv[1:]))"
        for command in GOOD:
            command = command.strip("\n")
            with self.subTest(command=command):
                other = command.replace("python3 -I " + os.path.join(PROGRAM, "web.py"), sys.executable + " -I -c '" + show + "'")
                done = subprocess.run(["bash", "-c", other], capture_output=True, text=True, timeout=30)
                self.assertEqual((done.stderr, done.stdout.count("\n")), ("", 1))
                for word in json.loads(done.stdout):
                    self.assertIn(word, command)

    def test_the_process(self):
        for command, expected in ((GOOD[0], False), (GOOD[-1], False), (PAGE + "; ls", True), (PAGE + "\nls", True)):
            with self.subTest(command=command):
                self.assertIs(denied(json.dumps(bash(command)).encode("utf-8")), expected)

    def test_a_broken_input_is_denied(self):
        for raw in (b"", b"{", b"null", b"[]", b"3", b"\xff\xfe", b"{}", b'{"tool_name": "Bash"}', b"[" * 100_000,
                    json.dumps({"tool_name": "Bash", "tool_input": {}}).encode(), json.dumps(bash(None)).encode(),
                    json.dumps(bash([PAGE])).encode(), json.dumps(bash({"a": PAGE})).encode(),
                    json.dumps({"tool_name": "Bash", "tool_input": PAGE}).encode(),
                    json.dumps({"tool_name": ["Bash"], "tool_input": {"command": PAGE}}).encode()):
            with self.subTest(raw=raw[:60]):
                self.assertTrue(denied(raw))

    def test_the_other_tools(self):
        for tool, given, refused in (("WebSearch", {"query": "x"}, False), ("Agent", {"prompt": "x", "subagent_type": "helper"}, False),
                                     *(("Agent", {"prompt": "x", "subagent_type": place}, False) for place in guard.PLACES),
                                     ("Agent", {"prompt": "x", "subagent_type": "shops", "isolation": "worktree"}, True),
                                     ("Agent", {"prompt": "x"}, True), ("Agent", {"prompt": "x", "subagent_type": "general-purpose"}, True),
                                     ("Agent", {"prompt": "x", "subagent_type": ["helper"]}, True), ("Agent", {"prompt": "x", "subagent_type": "Helper"}, True),
                                     ("Agent", {"prompt": "x", "subagent_type": "helper", "isolation": "remote"}, True), ("Agent", None, True),
                                     ("WebFetch", {"url": "https://example.org/"}, True), ("Read", {"file_path": "/x"}, True),
                                     ("Write", {"file_path": "/x", "content": "a"}, True), ("Edit", {}, True), ("NotebookEdit", {}, True),
                                     ("Grep", {}, True), ("Glob", {}, True), ("Skill", {}, True), ("mcp__x__y", {}, True),
                                     ("bash", {"command": PAGE}, True)):
            with self.subTest(tool=tool, given=given):
                self.assertIs(denied(json.dumps({"tool_name": tool, "tool_input": given}).encode("utf-8")), refused)


class WhoAsks(unittest.TestCase):
    def test_it_is_written_down_with_the_words_that_the_program_gets(self):
        with tempfile.TemporaryDirectory() as run:
            env = dict(os.environ, TRIANGULATE_RUN=run, TRIANGULATE_WHO="lead")
            for given in (bash(PAGE + " --find 'a $b \\\\ ñ'"), dict(bash(PAGE), agent_id="a1", session_id="s1"), bash(WEB + "sources"), bash("ls"), {"tool_name": "WebSearch", "tool_input": {}}):
                subprocess.run([sys.executable, "-I", GUARD], input=json.dumps(given).encode(), env=env, capture_output=True, timeout=30, check=True)
            with open(os.path.join(run, "askers.jsonl"), encoding="utf-8") as handle:
                rows = [json.loads(line) for line in handle]
        self.assertEqual(rows, [{"by": "lead", "agent": " main", "argv": ["read", "https://example.org/a", "--find", "a $b \\\\ ñ"]},
                                {"by": "lead", "agent": "s1 a1", "argv": ["read", "https://example.org/a"]}])

    def test_a_folder_that_cannot_be_written_denies_nothing(self):
        done = subprocess.run([sys.executable, "-I", GUARD], input=json.dumps(bash(PAGE)).encode(), env=dict(os.environ, TRIANGULATE_RUN="/proc/1"),
                              capture_output=True, timeout=30)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b"", b""))


if __name__ == "__main__":
    unittest.main()
