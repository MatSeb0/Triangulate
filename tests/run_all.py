"""All the tests, at once and without network or cost: python3 tests/run_all.py [name ...], as in `run_all.py web ways`"""
import concurrent.futures
import importlib
import os
import re
import subprocess
import sys
import time
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
PROGRAMS = ["research", "tables", "web", "answer", "calc", "commands", "commerce", "entry", "guard", "networks", "prompts", "searxng", "second_look", "shown", "ways"]
IN_PARTS = {"research": 3, "second_look": 3, "tables": 12, "web": 12}      # the slow ones, first: so many tests in each process


def every(suite):
    for one in suite:
        yield from every(one) if isinstance(one, unittest.TestSuite) else [one]


def commands():
    """(program, its command) of each process."""
    for name in PROGRAMS:
        path = os.path.join(HERE, f"test_{name}.py")
        if name not in IN_PARTS:
            yield name, [path]
            continue
        tests = [test.id().split(".", 1)[1] for test in every(unittest.defaultTestLoader.loadTestsFromModule(importlib.import_module(f"test_{name}")))]
        for k in range(0, len(tests), IN_PARTS[name]):
            yield name, [path, *tests[k:k + IN_PARTS[name]]]
    yield "sources", ["-m", "unittest", "discover", "-s", "sources", "-t", "."]


def asked(names):
    """Those of the programs named, or all."""
    return [(name, command) for name, command in commands() if not names or name in names]


def run(command):
    done = subprocess.run([sys.executable, "-B", *command], cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return done.returncode, done.stdout, sum(map(int, re.findall(r"^Ran (\d+) tests? in", done.stdout, re.M)))


def main():
    began, good, ran = time.time(), {}, {}
    names, each = zip(*asked(sys.argv[1:]))
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        for name, (code, out, count) in zip(names, pool.map(run, each)):
            fine = code == 0 and count > 0
            if not fine:
                print(out)
            good[name], ran[name] = good.get(name, True) and fine, ran.get(name, 0) + count
    for name in good:
        print(f"{name}: {ran[name]} tests, {'all pass' if good[name] else 'FAILED'}")
    print(f"{sum(ran.values())} tests in {time.time() - began:.0f} s: {'all pass' if all(good.values()) else 'FAILED'}")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
