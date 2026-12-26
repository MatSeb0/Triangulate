"""All the tests, at once and without network or cost: python3 tests/run_all.py"""
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
PROGRAMS = ["answer", "by_hand", "commerce", "entry", "guard", "research", "searxng", "tables", "web"]


def main():
    began, good, total = time.time(), True, 0
    commands = {name: [os.path.join(HERE, f"test_{name}.py")] for name in PROGRAMS}
    commands["sources"] = ["-m", "unittest", "discover", "-s", "sources", "-t", "."]
    running = {name: subprocess.Popen([sys.executable, "-B", *command], cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
               for name, command in commands.items()}
    for name, process in running.items():
        out = process.communicate()[0]
        ran = sum(map(int, re.findall(r"^Ran (\d+) tests? in", out, re.M)))
        fine = process.returncode == 0 and ran > 0
        print(f"{name}: {ran} tests, {'all pass' if fine else 'FAILED'}")
        if not fine:
            print(out)
        good, total = good and fine, total + ran
    print(f"{total} tests in {time.time() - began:.0f} s: {'all pass' if good else 'FAILED'}")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
