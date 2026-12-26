"""PreToolUse hook of Claude Code for a research: an agent runs web.py in its five forms, searches, launches helpers, and nothing else.

A Bash command passes only when the whole of it is one of the forms of prompts/common.md, with every free text
between single quotes, where the shell reads nothing. What cannot be read is denied. The permission rules of the project say
the same; this is the second lock, and it also acts on helpers.
"""

import json
import os
import re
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
    r"|search [a-z][a-z0-9-]{0,39} " + WORDS + r"(?: --lang [a-z]{2,3}(?:-[A-Za-z]{2,4})?)?)")
FORMS = ("Only web.py runs here, alone, one command per call, with every text between single quotes: "
         "read 'https://address' [--find 'words'] [--from 8000] | links 'https://address' [--find 'words'] | "
         "table 'https://address' [--where 'column=value'] [--by 'column'] [--sum 'column'] [--count] [--sort 'column'] "
         "[--desc] [--limit 40] | sources | "
         "search <source> 'words' [--lang es]. Write %27 for a single quote inside an address.")


def refusal(call):
    """Why a call is denied, or None."""
    tool, given = call["tool_name"], call["tool_input"]
    if tool == "WebSearch":
        return None
    if tool in ("Agent", "Task"):
        # Another folder or computer is a place where these rules may not act.
        return "Launch helpers without isolation." if given.get("isolation") else None
    if tool != "Bash":
        return "This tool is not available. Pages are opened only with web.py."
    return None if COMMAND.fullmatch(given["command"].strip(" \n")) else FORMS


def main():
    try:
        reason = refusal(json.loads(sys.stdin.buffer.read().decode("utf-8")))
    except BaseException:
        reason = "The guard could not read this call."
    if reason:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": reason}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
