"""Triangulate: asks Claude to research a question, and checks the answer's links and quotes by program.

  python3 triangulate.py go --request question.txt --language en              one research, or going on with it
  python3 triangulate.py go --request question.txt --language en --review     the same with other agents that check it
  python3 triangulate.py probe                                                one short real session, to see that all works

- --folder is where the research is kept: ~/triangulate-research/<name of the request file> if it is not given.
- The same command goes on with a research that stopped, and does nothing with one that ended.
- What the sessions do is written in <folder>/events.jsonl; the answer and its checks, in <folder>/tmp/triangulate/<run>/.
"""
import argparse
import contextlib
import json
import os
import re
import shutil
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "program"))
import research  # noqa: E402

BASE = os.path.join("~", "triangulate-research")
OURS = {".claude", "events.jsonl", "request.md", "tmp"}      # what the folder of a research holds


def prepare(folder):
    """The folder of a research, with the rules that let its agents use web.py, web search and nothing else."""
    if not re.fullmatch(r"[A-Za-z0-9/._~+@-]+", HERE):
        raise SystemExit(f"STOP: move this program to a folder whose path has only letters without accents, digits and . _ - (now: {HERE})")
    if (folder + os.sep).startswith(HERE + os.sep):
        raise SystemExit("STOP: the research needs a folder outside the program's: there, its agents would read the instructions of this repository")
    if shutil.which("claude") is None:
        raise SystemExit("STOP: the command `claude` (Claude Code) is not installed, or is not in the PATH")
    settings = os.path.join(folder, ".claude", "settings.json")
    if not os.path.exists(settings):
        if os.path.exists(folder) and (not os.path.isdir(folder) or set(os.listdir(folder)) - OURS):
            raise SystemExit(f"STOP: {folder} is used for something else. The rules of a research, written there, would also bind your own sessions "
                             "of Claude Code in it: give a new or an empty folder")
        research.save(settings, json.dumps(research.settings(), indent=1) + "\n")
    elif not research.guarded(folder):
        raise SystemExit(f"STOP: {settings} has other rules, or those of a copy of this program in another place. Use a new folder, or delete "
                         "that file if this program made it")


def last_result(path, start):
    with open(path, "rb") as fh:
        fh.seek(start)
        lines = fh.read().decode("utf-8", "replace").splitlines()
    return next((event for event in map(json.loads, reversed(lines)) if event.get("type") == "result"), None)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=research.load(os.path.join(HERE, "program", "version.txt")).strip())
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("go", "probe"):
        p = sub.add_parser(name)
        p.add_argument("--folder", help=f"where the research is kept; if not given, a folder in {BASE}")
        if name == "go":
            p.add_argument("--request", help="a text file with the question")
            p.add_argument("--language", default="en", help="of the few words that the program itself adds to the answer: en, es, pt or fr (en); the answer comes in the language that the request asks for")
            p.add_argument("--review", action="store_true", help="with scouts, checkers and a correction: slower and dearer")
            p.add_argument("--no-scouts", action="store_true", help="the review without the two scouts")
    a = ap.parse_args(argv)
    if a.cmd == "go" and not a.folder and not a.request:
        ap.error("go needs --request, --folder or both")
    name = "probe" if a.cmd == "probe" else re.sub(r"[^\w-]+", "-", os.path.splitext(os.path.basename(a.request or ""))[0]).strip("-") or "request"
    folder = os.path.realpath(os.path.expanduser(a.folder or os.path.join(BASE, name)))
    try:
        request = research.load(a.request) if a.cmd == "go" and a.request else None
    except (OSError, UnicodeDecodeError) as err:
        raise SystemExit(f"STOP: the request cannot be read ({type(err).__name__}): {a.request}") from None
    if request is not None and not request.strip():
        raise SystemExit(f"STOP: the request is empty: {a.request}")
    prepare(folder)
    if a.cmd == "go" and request is None and not os.path.isfile(os.path.join(folder, "request.md")):
        raise SystemExit("STOP: there is no request. Write it in a text file and give it with --request")
    options = [a.cmd, "--project", folder]
    if a.cmd == "go":
        options += ["--request", os.path.abspath(a.request), "--keep-request"] if a.request else []
        options += ["--language", a.language] + ["--review"] * a.review + ["--no-scouts"] * a.no_scouts
    events = os.path.join(folder, "events.jsonl")
    print(f"Researching in {folder}\nThe events are in {events}. Ctrl+C stops; the same command goes on.", flush=True)
    with open(events, "a", encoding="utf-8") as fh, contextlib.redirect_stdout(fh):
        start = fh.tell()
        code = research.main(options)
    end = last_result(events, start) or {}
    print(f"{end.get('result') or 'No result: look at the events.'}\nCost of this command at list prices: {end.get('total_cost_usd') or 0:.2f} USD")
    return code


if __name__ == "__main__":
    sys.exit(main())
