"""PreToolUse hook of Claude Code for a research: an agent runs web.py in its six forms, searches, launches helpers, and nothing else.

A Bash command passes only when the whole of it is one of the forms of prompts/common.md, with every free text
between single quotes, where the shell reads nothing. What cannot be read is denied. The permission rules of the project say
the same; this is the second lock, and it also acts on helpers.
"""

import json
import os
import re
import shlex
import sys

WEB = re.escape(os.path.join(os.path.dirname(os.path.abspath(__file__)), "web.py"))
# Inside single quotes: no quote, no control character, and no dash first, which would be read as an option.
WORDS = r"'(?!-)[^'\x00-\x1f\x7f]{1,1000}'"
ADDRESS = r"'https?://[^'\s\x00-\x1f\x7f]{1,2000}'"
# The options of `table`: names of columns and values as free text, and a few fixed words. Nothing in them is ever run.
OPTION = (r"(?: --(?:part|sheet|where|select|by|sum|mean|min|max|share|times|sort) " + WORDS +
          r"| --(?:header|limit) [0-9]{1,3}| --decimal (?:comma|point)| --count| --desc)")
FIND = r"(?: --find " + WORDS + r")?"
COMMAND = re.compile(
    r"python3 -I " + WEB + r" (?:read " + ADDRESS + FIND + r"(?: --from [0-9]{1,8})?"
    r"|links " + ADDRESS + FIND +
    r"|table " + ADDRESS + OPTION + r"{0,30}"
    r"|sources"
    r"|calc " + WORDS +
    r"|search [a-z][a-z0-9-]{0,39} " + WORDS + r"(?: --lang [a-z]{2,3}(?:-[A-Za-z]{2,4})?)?)")
HELPER = "helper"                # defined by research.py for each session of the author, with prompts/common.md as its rules
PLACES = ("shops", "people", "studies", "official")          # the same, each with the kind of place that it searches: prompts/place-<name>.md
FORMS = ("Only web.py runs here, alone, one command per call, with every text between single quotes: "
         "read 'https://address' [--find 'words'] [--from 20000] | links 'https://address' [--find 'words'] | "
         "table 'https://address' [--where 'column=value'] [--by 'column'] [--sum 'column'] [--count] [--sort 'column'] "
         "[--desc] [--limit 40] | sources | calc 'a = 540; a / 6' | "
         "search <source> 'words' [--lang es]. Write %27 for a single quote inside an address, "
         "and (-5) + 3 for a sum that begins with a minus.")


def refusal(call):
    """Why a call is denied, or None."""
    tool, given = call["tool_name"], call["tool_input"]
    if tool == "WebSearch":
        return None
    if tool in ("Agent", "Task"):
        # Another folder or computer is a place where these rules may not act; another kind of helper would not know the rules.
        return "Launch helpers without isolation." if given.get("isolation") else None if given.get("subagent_type") in (HELPER, *PLACES) else (
            f'Launch helpers with subagent_type "{HELPER}" or one of {", ".join(PLACES)}: they are the ones that know the rules of this research.')
    if tool != "Bash":
        return "This tool is not available. Pages are opened only with web.py."
    return None if COMMAND.fullmatch(given["command"].strip(" \n")) else FORMS


def note(call):
    """Who asks for each page: web.py runs for an agent without knowing which, and gives no agent twice what it was given (shown.asker). A
    session that is lost and opened anew has another number: it was given nothing."""
    run = os.environ.get("TRIANGULATE_RUN") or ""
    if call["tool_name"] != "Bash" or not os.path.isabs(run) or not os.path.isdir(run):
        return
    argv = shlex.split(call["tool_input"]["command"])[3:]
    if argv[0] == "read":
        row = {"by": os.environ.get("TRIANGULATE_WHO") or "", "agent": "%s %s" % (call.get("session_id") or "", call.get("agent_id") or "main"), "argv": argv}
        handle = os.open(os.path.join(run, "askers.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(handle, (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8"))
        finally:
            os.close(handle)


def main():
    try:
        call = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        reason = refusal(call)
    except BaseException:
        reason = "The guard could not read this call."
    if not reason:
        try:
            note(call)
        except Exception:                # what is not written down costs a repetition, and never a call
            pass
    if reason:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": reason}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
