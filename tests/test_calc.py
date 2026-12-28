"""Tests of calc.py: python3 -B tests/test_calc.py"""

from __future__ import annotations

import io
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
PROGRAM = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "program")
sys.path.insert(0, PROGRAM)
import calc  # noqa: E402


class TestCalc(unittest.TestCase):
    def last(self, text: str) -> str:
        return calc.work(text).split("\n")[-1]

    def test_the_sums(self):
        for text, result in (("540 / 6", "90"), ("0.1 + 0.2", "0.3"), ("6.30 * 1.1", "6.93"), ("1 / 3", "about 0.3333333333"), ("2 ** 10", "1024"),
                             ("-(3 - 5) * +2", "4"), ("round(32.765, 2)", "32.77"), ("round(2.5)", "3"), ("min(4, 2, 9) + max(1, 7)", "9"),
                             ("30.94 - 10 - 32.77", "-11.83"), ("1_000 * 2", "2000"), ("0.000001 * 3", "0.000003"), ("10 ** 14 + 0.5", "100000000000000.5"), ("100 / 3 * 3 - 100", "0"), ("10 ** 40 + 1 - 10 ** 40", "1"),
                             ("round(12345678901.891, 2)", "12345678901.89"), ("1234567890.55 + 0.40", "1234567890.95"), ("123456789012.34 / 7", "17636684144.62"), ("123456789012.34 / 9", "about 13717421001.37"),
                             ("2 ** 0.5", "about 1.414213562"), ("4 ** 0.5", "about 2"), ("-2 ** 2", "-4"), ("round(-2.5)", "-3"), ("round(1255, -1)", "1260"), ("1 / 8", "0.125"),
                             ("10 ** 30", "about 1E+30"), ("1 / 3 / 10 ** 12", "about 3.333333333E-13"), ("0.05 * 1", "0.05"), ("7 ** -1", "about 0.1428571429"),
                             ("0 * -1", "0")):
            with self.subTest(text=text):
                self.assertEqual(self.last(text), "%s = %s" % (text, result))

    def test_the_steps_with_names(self):
        self.assertEqual(calc.work("price = 540; years = 6; a_year = price / years; a_year * 1.21; años = 3; price / años").split("\n"), [
            "price = 540", "years = 6", "a_year = price / years = 90", "a_year * 1.21 = 108.9", "años = 3", "price / años = 180"])

    def test_what_cannot_be_worked_out_says_why(self):
        for text, said in (("1,234 * 2", "a comma stands between figures"), ("max(1,200, 900)", "a comma stands between figures"), ("round(2.345,2)", "leave a space"), ("15% * 3", "error in"), ("price * 2", "price has no value yet"), ("1 / 0", "it divides by zero"),
                           ("", "from 1 to"), (";;", "from 1 to"), ("1;" * 41, "from 1 to"), ("2 ** 1001", "exponent"), ("round(1, 0.5)", "whole number"),
                           ("max = 3", "max cannot be a name"), ("2 ^ 3", "a power is written 2 ** 3"), ("yield * 2", "yield has no value yet"), ("1 if 2 else 3", "cannot be read"), ("max(3)", "does not take 1"), ("1e99999", "too large"),
                           ("1e-9999", "too large"), ("-5 ** 0.5 + (-5) ** 0.5", "no such root"), ("0 ** 0", "error in"), ("(-8) ** 0.5", "error in"), ("round()", "does not take 0"), ("3 4", "error in"),
                           ("9 ** 999 ** 9", "exponent"), ("(9 ** 999) ** 999", "error in")):
            with self.subTest(text=text):
                self.assertIn(said, calc.work(text))
        self.assertEqual(calc.work("n_º = 3; n_º * 2").split("\n")[1], "n_º * 2 = 6")
        self.assertEqual(calc.work("yield = 51310 / 29.7; yield / 2; from = 3; from + from").split("\n")[1:], ["yield / 2 = about 863.8047138", "from = 3", "from + from = 6"])
        self.assertIn("cannot be a name", calc.work("precio_m² = 5; precio_m² * 3"))
        self.assertEqual(calc.work("a = 2; a * 3; b * 2").split("\n")[:2], ["a = 2", "a * 3 = 6"])         # what was worked out before is not lost

    def test_every_combination_of_the_cases(self):
        self.assertEqual(calc.work("saving = 675 | 500; fee = 0 | 218; years = 6.5; limit = (saving - fee) * years").split("\n"), [
            "The last step, for each combination:"] + ["saving = %s, fee = %s: limit = (saving - fee) * years = %s" % row for row in (
                (675, 0, 4387.5), (675, 218, 2970.5), (500, 0, 3250), (500, 218, 1833))])
        self.assertIn("With a = 0:\na = 0\nerror in '3 / a': it divides by zero", calc.work("a = 1 | 0; 3 / a"))
        self.assertIn("32 combinations at most", calc.work("a = 1|2|3|4|5|6; b = 1|2|3|4|5|6; a * b").replace("36 combinations: ", ""))
        for text in ("2 | 3", "a = 1 |; a * 2", "a = | 1; a", "a = (1 | 2) * 3; a"):
            self.assertIn("error", calc.work(text), text)

    def test_nothing_else_runs(self):
        for text in ("__import__('os').system('ls')", "().__class__", "open('/etc/passwd')", "[1, 2]", "'a' * 3", "lambda: 1", "1 if 1 else 2", "1 < 2", "a := 3",
                     "f'{1}'", "min(*[1])", "round(1, ndigits=1)", "True + 1", "1j * 2", "7 // 2", "7 % 2", "1 << 9", "max.__name__", "eval('1')", "(" * 300 + "1" + ")" * 300):
            with self.subTest(text=text[:40]):
                start = time.monotonic()
                self.assertTrue(calc.work(text).startswith(("error in ", "error: ")), calc.work(text))
                self.assertLess(time.monotonic() - start, 1)

    def test_as_a_command(self):
        import web
        with tempfile.TemporaryDirectory() as run:
            done = subprocess.run([sys.executable, "-I", os.path.join(PROGRAM, "web.py"), "calc", "a = 3; a * 2"], capture_output=True, text=True,
                                  env={"PATH": os.environ["PATH"], "TRIANGULATE_RUN": run}, timeout=60)
            self.assertEqual((done.stdout, done.stderr, done.returncode), ("a = 3\na * 2 = 6\n", "", 0))
            with open(os.path.join(run, "sums.jsonl"), encoding="utf-8") as handle:      # it asks for nothing, and keeps what it gave
                self.assertEqual(json.loads(handle.read())["text"], "a = 3\na * 2 = 6")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            web._arguments(["calc"])


if __name__ == "__main__":
    unittest.main()
