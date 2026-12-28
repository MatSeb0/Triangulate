"""A false `claude` for the tests: it answers like a session, by the prompt it gets, and fails where FALSE_PLAN says.

FALSE_DIR holds what it keeps: calls.jsonl (one line for each launch) and one file for each session. FALSE_PLAN is a list of
{"at": <part>, "do": <fault>, "times": <n>}; the parts are start, gaps-1, lead, facts, left-out, gaps-2, correction,
replies, lost, agrees, person, amend and repair.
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
BRIEF = SHORT + "## Detail\n\nIt is in fewer words." + SOURCES + "\n=====OBJECTIONS=====\nO-01 | corrected | shorter"
ODD_NAMES = '{"needs":[{"need":"SECRET-NEED","why":"w"}],"sources":[{"id":"The alpha","queries":["alpha one"]}]}'


def option(name):
    return ARGS[ARGS.index(name) + 1] if name in ARGS else None


def part():
    for mark, name in (("one short turn in which nothing is searched", "start"),
                       ("A program compared the links", "repair"), ("Three readers who had no pages", "amend"),
                       ("You compare two versions of an answer", "lost"), ("You compare the parts of one answer", "agrees"),
                       ("You read an answer in the place of the person", "person"), ("Reviewers who did not write your draft", "correction"),
                       ("This is the answer that the other person wrote", "gaps-2"), ("what a very good answer has to hold for this person", "gaps-1"),
                       ("You check the facts and the sums", "facts"), ("You read again all that the author had", "left-out"),
                       ("You are the researcher and the only author", "lead"),
                       ("These objections have no reply", "replies"), ("Which word did I ask", "word"),
                       ("This is a test of your tools", "probe"), ("whether the service of Claude answers", "service")):
        if mark in PROMPT:
            return name
    return None


def reply(name, prompt):
    if name == "lead":
        return DRAFT
    if name == "probe":
        return json.dumps({"steps": [{"step": n, "worked": n != 4, "note": ""} for n in (2, 3, 4, 5, 6)], "helper_refused": ["ls"],
                           "helper_rules": "You work inside a program: nobody can answer."})
    if name == "start":
        names = re.findall(r"^(\w+) \(", prompt.split("<sources-")[1].split("</sources-")[0], re.M)
        return json.dumps({"needs": [{"need": "SECRET-NEED", "why": "w"}], "sources": [
            {"id": n, "queries": [{"words": n + " one", "lang": "en"}, {"words": n + " two", "lang": "es"}]} for n in names if n != "delta"]})
    if name == "repair":
        return json.dumps({"edits": [         # of the answer, corrected or not
            *({"old": f"{said} ([b](https://b.org/2))", "new": "Another figure, corrected, is 14 ([c](https://c.org/3))"}
              for said in ("Another figure is 13", "Another figure, corrected, is 14")),
            {"old": "A sentence without source that explains. A sentence", "new": "x"}, {"old": "## Detail", "new": "## Everything"}]})
    if name == "amend":                   # one sentence more in the short answer
        return json.dumps({"edits": [{"id": "R-01", "old": "SECRET-DRAFT.", "new": "SECRET-DRAFT. SECRET-AMENDED."}],
                           "kept": [{"id": "R-02", "reason": "both hold"}, {"id": "R-03", "reason": "it is said"}]})
    if name == "lost":
        return json.dumps({"lost": [{"what": "SECRET-LOST", "why": "w", "sentence": "Another figure is 13", "serious": True}], "notes": "LOST-NOTE"})
    if name in ("agrees", "person"):
        word = {"agrees": "CLASH", "person": "WISH"}[name]
        return json.dumps({"found": [{"where": "WHERE-" + word, "other": "OTHER-" + word, "problem": "SECRET-" + word, "better": "BETTER-" + word, "serious": True}],
                           "notes": word + "-NOTE"})
    if name == "gaps-1":
        return '{"points":[{"id":"P-01","point":"SECRET-LIST","why":"w","must":true,"url":""}]}'
    if name == "gaps-2":
        return '{"gaps":[{"point":"P-01","missing":"SECRET-GAP","why_it_matters":"w","serious":true,"url":"","quote":""}],"notes":""}'
    if name == "facts":
        return json.dumps({"facts": [{"sentence": "The figure is 12", "verdict": "holds", "problem": "", "change": "", "url": "", "quote": "",
                                      "serious": False}, {"sentence": "Another figure is 13", "verdict": "wrong", "problem": "SECRET-FACT",
                                                          "change": "", "url": "", "quote": "", "serious": True}], "notes": ""})
    if name == "left-out":
        return json.dumps({"left_out": [{"what": "SECRET-LEFT", "why": "w", "sentence": "The figure is 12", "against": False,
                                         "url": "https://a.org/1", "quote": "", "serious": True}], "notes": ""})
    if name == "service":
        return "yes"
    if name == "word":
        return "walnut"
    ids = list(dict.fromkeys(re.findall(r"\bO-\d\d\b", prompt.split("<objections-")[-1].split("</objections-")[0] if name == "correction"
                                        else prompt)))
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
    name = part() or (known or {}).get("part") or "unknown"
    asked = PROMPT if part() else (known or {}).get("prompt", "")        # a session remembers what it was asked
    fault = fault_of(name)
    with open(os.path.join(HOME, "calls.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"part": name, "resume": bool(resumed), "session": sid, "prompt": PROMPT, "args": ARGS, "fault": fault,
                             "env": {k: v for k, v in os.environ.items() if k.startswith(("TRIANGULATE", "CLAUDE", "ANTHROPIC", "DISABLE_P"))}}) + "\n")
    if bool(resumed) != (known is not None) or fault == "lost":
        print("No conversation found with session ID " + sid, file=sys.stderr)
        return 1
    out({"type": "system", "subtype": "init", "session_id": sid, "tools": option("--tools").split(",")})
    if fault == "limit-early":
        out({"type": "assistant", "session_id": sid, "message": {"id": "s", "model": "<synthetic>", "content": []}})
        return ended("You've hit your session limit · resets 5pm", error=True, cost=0)
    if fault in ("outage-early", "dns"):     # the service gave nothing at all
        out({"type": "assistant", "session_id": sid, "message": {"id": "s", "model": "<synthetic>", "content": []}})
        return ended("API Error: Connection error." if fault == "outage-early" else "Can't reach the API server — check your internet or DNS (ENOTFOUND)",
                     error=True, cost=0)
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
    if fault == "kill-parent-begun":         # not before the program has kept what this session said
        folder, end = os.path.join(os.environ["TRIANGULATE_RUN"], "streams"), time.time() + 20
        while time.time() < end and not any(sid in text and "SECRET-REASONING" in text for text in (
                open(os.path.join(folder, name), encoding="utf-8").read() for name in os.listdir(folder))):
            time.sleep(0.02)
    if fault in ("kill-parent", "kill-parent-begun"):
        os.kill(os.getppid(), signal.SIGKILL)
        time.sleep(60)
    if fault == "error":
        return ended("API Error: 400 this request is not valid", error=True)
    if fault == "outage":
        return ended("API Error: 529 Overloaded", error=True)
    if fault in ("retrying", "retrying-429", "retried"):                 # it was still trying when its time was over
        out({"type": "system", "subtype": "api_retry", "session_id": sid, "attempt": 3, "error_status": 429 if fault == "retrying-429" else None})
        if fault == "retried":
            out({"type": "assistant", "session_id": sid, "message": {"id": "again", "model": "claude-opus-5-6", "content": []}})
        time.sleep(60)
    text = {"broken": '{"results": [', "empty": "", "no-source": "My helpers are still working.", "short": "Corrected.",
            "no-replies": FIXED, "brief": BRIEF, "odd-names": ODD_NAMES, "no-choice": '{"needs":[{"need":"n","why":"w"}],"sources":[]}',
            "only-sources": '{"sources":[{"id":"alpha","queries":["alpha one"]}]}', "names": '{"needs":[{"need":"SECRET-NEED","why":"w"}],"sources":["alpha","beta"]}',
            "no-queries": '{"needs":[{"need":"SECRET-NEED","why":"w"}],"sources":[{"id":"Alpha"},{"id":"beta","queries":["beta one"]}]}',
            "all": json.dumps({"edits": [{"old": DRAFT, "new": "Corrected."}]}), "none": '{"edits":[]}',
            "misplaced": '{"edits":[{"id":"R-01","old":"Words that nobody wrote","new":"x"}]}'}.get(fault, reply(name, asked))
    code = ended("```markdown\n" + text + "\n```" if fault == "fenced" else text)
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
