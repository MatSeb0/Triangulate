"""A false `claude` for the tests: it answers like a session, by the prompt it gets, and fails where FALSE_PLAN says.

FALSE_DIR holds what it keeps: calls.jsonl (one line for each launch) and one file for each session. FALSE_PLAN is a list of
{"at": <part>, "do": <fault>, "times": <n>}; the parts are lead, gaps-1, gaps-2, citations, refuter, correction, replies,
scout-1, scout-2, scout-1-draft, scout-2-draft; and, of the simple mode, choice and repair.
"""
import fcntl
import json
import os
import re
import signal
import sys
import time

HOME = os.environ["FALSE_DIR"]
ARGS = sys.argv[1:]
PROMPT = sys.stdin.buffer.read().decode("utf-8")       # with its line breaks as they came
SHORT = "## Short answer\n\nThe figure is 12 ([a](https://a.org/1)). SECRET-DRAFT.\n\n"
SOURCES = '\n\n## Sources\n\n- [a](https://a.org/1)\n  - "The figure of the study was 12 in the whole group"\n  - "Words that this page never said to anybody"\n'
DRAFT = SHORT + "## Detail\n\nAnother figure is 13 ([b](https://b.org/2)). " + "A sentence without source that explains. " * 6 + SOURCES
FIXED = DRAFT.replace("Another figure is 13", "Another figure, corrected, is 14")


def option(name):
    return ARGS[ARGS.index(name) + 1] if name in ARGS else None


def part(known):
    if "Here is the answer that the other person wrote" in PROMPT:       # a new session is told its finds, an old one has them
        return "scout-2-draft" if "X-2" in PROMPT or (known or {}).get("part", "").startswith("scout-2") else "scout-1-draft"
    for mark, name in (("Here are all the connected sources", "choice"),
                       ("A program compared the links", "repair"), ("Independent reviewers checked", "correction"), ("This is the answer. Compare it", "gaps-2"),
                       ("Say what a very good answer has to hold", "gaps-1"), ("You check whether sources say", "citations"),
                       ("You try to prove this answer wrong", "refuter"), ("You are the researcher", "lead"),
                       ("Your part is the records", "scout-1"), ("Your part is people", "scout-2"),
                       ("These objections have no reply", "replies"), ("Which word did I ask", "word"),
                       ("This is a test of your tools", "probe")):
        if mark in PROMPT:
            return name
    return None


def reply(name, prompt):
    if name == "lead":
        return DRAFT
    if name == "probe":
        return json.dumps({"steps": [{"step": n, "worked": n != 4, "note": ""} for n in (2, 3, 4, 5, 6)], "helper_refused": ["ls"]})
    if name == "choice":
        names = re.findall(r"^(\w+) \(", prompt.split("THE SOURCES")[1].split("THE REQUEST")[0], re.M)
        return json.dumps({"sources": [{"id": n, "queries": [{"words": n + " one", "lang": "en"}, {"words": n + " two", "lang": "es"}]}
                                       for n in names if n != "delta"]})
    if name == "repair":
        return json.dumps({"edits": [
            {"old": "Another figure is 13 ([b](https://b.org/2))", "new": "Another figure, corrected, is 14 ([c](https://c.org/3))"},
            {"old": "A sentence without source that explains. A sentence", "new": "x"}, {"old": "## Detail", "new": "## Everything"}]})
    if name == "gaps-1":
        return '{"points":[{"id":"P-01","point":"SECRET-LIST","why":"w","must":true,"url":""}]}'
    if name == "gaps-2":
        return '{"gaps":[{"point":"P-01","missing":"SECRET-GAP","why_it_matters":"w","serious":true,"url":"","quote":""}],"notes":""}'
    if name == "citations":
        ids = re.findall(r"^### (S-\d+)", prompt, re.M)
        return "```json\n" + json.dumps({"results": [{"id": i, "verdict": "partly" if i == "S-001" else "supported", "second_hand": False,
                                                      "problem": "SECRET-VERDICT", "url": "https://a.org/1", "quote": ""} for i in ids],
                                         "notes": ""}) + "\n```"
    if name == "refuter":
        return json.dumps({"conclusions": [], "objections": [{"sentence": "Another figure is 13", "problem": "SECRET-REFUTATION", "change": "14",
                                                              "url": "", "quote": "", "serious": True}], "interests": [], "notes": "n"})
    if name in ("scout-1", "scout-2"):
        n = name[-1]
        return json.dumps({"finds": [{"id": "X-" + n, "point": "SECRET-FIND-" + n, "why": "w", "url": f"https://s{n}.org/1", "quote": "q" * 20,
                                      "source": "openalex", "kind": "news", "who_gains": ""}],
                           "tried": [{"source": "zenodo", "words": "w", "result": "nothing useful"}], "notes": ""})
    if name.startswith("scout-"):
        n = name[6]
        return json.dumps({"new": [{"id": "X-" + n, "point": "SECRET-NEW-" + n, "why": "w", "against": n == "2", "sentence": "Another figure is 13",
                                    "url": f"https://s{n}.org/1", "quote": "", "kind": "news", "who_gains": ""}],
                           "confirms": [{"sentence": "The figure is 12", "url": f"https://s{n}.org/2", "quote": "The figure of the study was 12",
                                         "origin": "ORIGIN-" + n}], "notes": ""})
    if name == "word":
        return "walnut"
    ids = list(dict.fromkeys(re.findall(r"\bO-\d\d\b", prompt.split("OBJECTIONS\n")[-1] if name == "correction" else prompt)))
    lines = "\n".join(f"{i} | corrected | done" for i in ids)
    return lines if name == "replies" else FIXED + "\n=====OBJECTIONS=====\n" + lines


def out(event):
    print(json.dumps(event), flush=True)


def fault_of(name):
    """The fault for this launch: each entry of the plan acts `times` times, over all processes."""
    for n, entry in enumerate(json.loads(os.environ.get("FALSE_PLAN") or "[]")):
        if entry["at"] == name:
            path = os.path.join(HOME, f"fault-{n}")
            with open(path, "a+", encoding="utf-8") as fh:
                fcntl.flock(fh, fcntl.LOCK_EX)
                fh.seek(0)
                if len(fh.read()) < entry.get("times", 1):
                    fh.write("x")
                    return entry["do"]
    return None


def main():
    resumed = option("--resume")
    sid = resumed or option("--session-id")
    card = os.path.join(HOME, sid + ".json")
    known = json.load(open(card, encoding="utf-8")) if os.path.exists(card) else None
    name = part(known) or (known or {}).get("part") or "unknown"
    asked = PROMPT if part(known) else (known or {}).get("prompt", "")        # a session remembers what it was asked
    fault = fault_of(name)
    with open(os.path.join(HOME, "calls.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"part": name, "resume": bool(resumed), "session": sid, "prompt": PROMPT, "args": ARGS, "fault": fault,
                             "env": {k: v for k, v in os.environ.items() if k.startswith(("TRIANGULATE", "CLAUDE", "ANTHROPIC"))}}) + "\n")
    if bool(resumed) != (known is not None) or fault == "lost":
        print("No conversation found with session ID " + sid, file=sys.stderr)
        return 1
    out({"type": "system", "subtype": "init", "session_id": sid, "tools": option("--tools").split(",")})
    if fault == "limit-early":
        out({"type": "assistant", "session_id": sid, "message": {"id": "s", "model": "<synthetic>", "content": []}})
        return ended("You've hit your session limit · resets 5pm", error=True, cost=0)
    with open(card, "w", encoding="utf-8") as fh:
        json.dump({"part": name, "prompt": asked}, fh)
    out({"type": "assistant", "session_id": sid, "message": {
        "id": f"m{os.getpid()}", "model": "claude-opus-5-6", "content": [{"type": "text", "text": "SECRET-REASONING"}],
        "usage": {"input_tokens": 1000, "output_tokens": 1000}}})
    if fault == "limit":
        return ended("You've hit your session limit · resets 5pm", error=True)
    if fault == "hang":
        time.sleep(60)
    if fault == "die":
        os.kill(os.getpid(), signal.SIGKILL)
    if fault == "kill-parent":
        os.kill(os.getppid(), signal.SIGKILL)
        time.sleep(60)
    if fault == "error":
        return ended("API Error: 500", error=True)
    text = {"broken": '{"results": [', "empty": "", "no-source": "My helpers are still working.", "short": "Corrected.",
            "no-replies": FIXED, "no-choice": '{"sources":[]}',
            "all": json.dumps({"edits": [{"old": DRAFT, "new": "Corrected."}]}), "none": '{"edits":[]}',
            "nothing": '{"finds":[],"tried":[],"notes":"NO-SOURCE-FITS"}'}.get(fault, reply(name, asked))
    code = ended(text)
    if fault == "slow-end":                 # it replied, and does not end
        time.sleep(60)
    if fault == "kill-parent-after":         # the reply is in the stream, and nobody recorded it
        time.sleep(0.3)
        os.kill(os.getppid(), signal.SIGKILL)
    return code


def ended(text, error=False, cost=0.5):
    """As the real one: a session that goes on tells the cost and the tokens of all its calls together."""
    ledger, before = os.path.join(HOME, (option("--resume") or option("--session-id")) + ".cost"), [0, 0]
    if option("--resume") and os.path.exists(ledger):
        before = json.load(open(ledger, encoding="utf-8"))
    cost, n = before[0] + cost, before[1] + 1
    with open(ledger, "w", encoding="utf-8") as fh:
        json.dump([cost, n], fh)
    out({"type": "result", "subtype": "success", "is_error": error, "result": text, "total_cost_usd": cost, "num_turns": 3,
         "session_id": option("--resume") or option("--session-id"),
         "modelUsage": {"claude-opus-5-6": {"inputTokens": 10 * n, "outputTokens": 20 * n, "costUSD": cost}}})
    return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
