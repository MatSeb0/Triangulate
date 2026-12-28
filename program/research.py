"""A research: an author who researches and writes, reviewers who did not write it, and a last check by program.

  python3 -I research.py go    [--project <folder>] [--request <file>] [--language en]     starts, or goes on
  python3 -I research.py probe [--project <folder>]         one short real session: which tools the lead and a helper have

There is one method, in this order:
1. `start`: the author says what has to be answered and chooses connected sources with their queries; at the same time another reader, who
   will not write, lists what a very good answer has to hold (`gaps-1`). The program searches those sources (sweep.py).
2. `lead`: with both lists and what the sources gave, the author researches, with helpers, and writes the draft.
3. Reviewers, each one blind to the others: `facts`, what decides and the sums; `left-out`, all that the author had before them, read again
   (shown.py); `gaps-2`, the draft against the two lists.
4. `correction`: the author gets the objections, those of a sentence together, and answers each one.
5. The second look: `lost`, `agrees` and `person` read the corrected answer whole, and `amend` is the author's small edits.
6. `repair`: the author is asked once for small edits where the last check would mark something. Then that check, by program (answer.py).

- ../triangulate.py is the command for people: it prepares the project folder and calls main().
- The project's request.md is the request. A run lives in <project>/tmp/triangulate/<YYYYMMDD-HHMMSS-xxxx>/, called R.
- Each agent is a session of `claude -p`. What it is asked is one turn: R/prompts/<turn>-<n>.md is its input,
  R/streams/<turn>-<n>.jsonl its events and R/replies/<turn>.txt its last reply, saved before anything reads it. A turn with
  a saved reply is never asked again, so `go` after a usage limit or a kill does only what is missing.
- Standard output is one stream with the events of every session (their own `result` is renamed `session_result`), and ends
  with one `result` event: the cost and the models of this process, and whether it failed. R/run-report.json has the whole run.
- What fails is told and never ends the run, but for the draft: without the author there is no answer.
- There is no limit of money. The limits of time are LIMITS; a turn cut by time is asked once for what it has. At most SESSIONS go at once.
"""
import argparse
import fcntl
import hashlib
import json
import os
import random
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import answer as A  # noqa: E402
import shown as S  # noqa: E402
import sweep as W  # noqa: E402

WEB, GUARD = os.path.join(HERE, "web.py"), os.path.join(HERE, "guard.py")
MODEL = "claude-opus-5-6"
METHOD = 5               # another number when the steps change, or what a file of a run means: a run of another number is not gone on with
# session: (effort, tools). Those of the readers have a number: reader-<n>.
AGENTS = {"lead": ("high", "WebSearch,Bash,Agent"), "gaps": ("medium", "WebSearch,Bash"),
          "facts": ("high", "WebSearch,Bash"),
          "reader": ("high", ""),              # it has before it all that it needs, and replies in one turn
          "service": ("low", "")}              # one word, to know whether the service of Claude answers
# The kinds of place where the author has the search shared out: {helper of guard.PLACES: what the author is told of it}
PLACES = {"shops": "Searches shops and suppliers: what can be bought, at what final price and on what terms",
          "people": "Searches where people tell what happened to them: forums, networks, reviews, code and its issues",
          "studies": "Searches studies and measurements: papers, preprints, trials, datasets",
          "official": "Searches laws, official statistics, public records, standards and recalls"}
# Who reads the whole corrected answer, without tools: {prompt: whose the author is told that its objections are}
WHOLE = {"agrees": "parts compared", "person": "as the person"}
SESSIONS = 8                                   # at the same time: each one is a process of some hundreds of megabytes
DENIED = ["WebFetch", "Read", "Write", "Edit", "NotebookEdit", "Grep", "Glob", "mcp__*"]
# Seconds. `again`: a reply asked for once more, or what there is when the time is over; `open`: pages in the last check.
# `sweep`: the program's own search of the sources. `repair`, `start`, `list` (the first of the gap finder): all the calls of one
# such turn together; `close`: the part of it kept to ask for what there is.
LIMITS = {"lead": 2700, "checker": 1200, "correction": 1800, "amend": 1200, "again": 600, "open": 600, "close": 180,
          "repair": 600, "start": 360, "list": 480, "sweep": 120}
# What others wrote, among the values of a prompt.
MATERIAL = ("sources", "points", "needs", "found", "before", "draft", "counted", "material", "objections", "information", "faults")
TRIES, PAUSE = 3, 10     # of a session that fails for a technical cause; seconds between them
SEARCHES = "2000"
RUN_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-z]{4}$")
LIMIT_RE = re.compile(r"(hit your [\w\s-]*limit|usage limit|limit reached|rate[- ]limit)[^\n]{0,120}", re.I)
# What lasts until the person logs in or pays: tried again it fails at every step, so the run stops, and the same command goes on.
ACCOUNT_RE = re.compile(r"credit balance (?:is )?too low|invalid api key|out of (?:extra usage|usage credits)|please run /login|not logged in|login expired|"
                        r"failed to authenticate|oauth token (?:has expired|revoked)", re.I)
# What Claude Code 2.1 says when the service of Claude is down, breaks off or cannot be reached, as without internet. It has tried for some
# minutes by itself before it says so.
DOWN_RE = re.compile(r"API Error:? ?\(?(?:5\d\d\b|connection|request timed out|overloaded)|unable to connect to API|can.t reach the API|repeated 529|"
                     r"\boverloaded_error\b|experiencing high load|connection refused|connection lost|no internet route|"
                     r"couldn.t connect through your proxy|server error mid-response|response (?:stalled|stopped arriving|stream was malformed)|"
                     r"part of the response never arrived|computer went to sleep|failed to refresh oauth token|"
                     r"oauth access token could not be refreshed|could not refresh your login", re.I)
LASTS = 86400                                  # seconds since a turn first stopped the run: what goes on failing may be a fault of its own
SERVICE = "This only asks whether the service of Claude answers. Reply with one word: yes"
LOST_RE = re.compile(r"no conversation found|session\b[^\n]{0,80}\b(?:not found|does not exist|already in use)", re.I)
# USD for a million tokens: input, output, cache read, cache written for 5 minutes and for 1 hour (list prices, 2026-12).
PRICES = {"claude-opus-5-6": (4.0, 20.0, 0.2, 5.0, 8.0), "claude-sonnet-5-6": (2.0, 10.0, 0.1, 2.5, 4.0),
          "claude-haiku-5-5": (0.1, 0.5, 0.005, 0.125, 0.2)}

INTERRUPTED = "You were interrupted. Go on and finish as asked. Your last reply must be whole: only that reply is read."
NO_SOURCE = "THE ANSWER CITES NO SOURCE, and it may be unfinished: the program had nothing to compare."
NOT_CHECKED = "THE LAST CHECK DID NOT RUN: nobody compared its links and quotes."
TIME_OVER = ("Your time is over. Do not search or read any more: give now, with what you have, the whole last reply that you were "
             "asked for, in the form asked.")


class Stop(A.Stopped):
    """The run cannot go on now; what is finished is saved."""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def save(path, text):
    """Whole or not at all: a new file, then its name."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w", encoding="utf-8", errors="replace", newline="") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(path + ".new", path)


def load(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def proc_start(pid):
    """The start of a process in clock ticks, so that a number used again is not taken for it."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as fh:
            return fh.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def tagged(name, text, mark):
    """What others wrote, between tags with the mark of the run: a page cannot know it, so it cannot end them."""
    return f"<{name}-{mark}>\n{text.strip()}\n</{name}-{mark}>"


def fill(name, date, mark, common=True, **values):
    """A prompt with its values, in one pass: what a value holds is never read as a field."""
    text = (load(os.path.join(HERE, "prompts", "common.md")) + "\n" if common else "") + load(
        os.path.join(HERE, "prompts", name + ".md"))
    values = {field: tagged(field, value, mark) if field in MATERIAL else value for field, value in values.items()}
    values.update(date=date, web=WEB, mark=mark)
    return re.sub(r"\{(" + "|".join(values) + r")\}", lambda m: values[m.group(1)], text).rstrip("\n")


def youtube_until(run):
    """The last day on which what the interface of YouTube gave to this run may be kept, or None if it gave nothing. Its terms let nobody
    keep it for more than 30 days without asking for it again: this program deletes nothing, and tells it."""
    days = []
    for line in load_lines(os.path.join(run, "requests.jsonl")):
        try:
            row = json.loads(line)
            if row["api"] in ("youtube", "youtube-videos") and row["outcome"] == "ok":
                days.append(datetime.strptime(row["ts"][:10], "%Y-%m-%d"))
        except (ValueError, KeyError, TypeError):
            continue
    return (min(days) + timedelta(days=30)).strftime("%Y-%m-%d") if days else None


def settings():
    """The permissions and the hook that the project's .claude/settings.json must hold."""
    return {"permissions": {"allow": ["WebSearch", "Agent", f"Bash(python3 -I {WEB} *)"], "deny": list(DENIED)},
            "hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": f"python3 -I {GUARD}"}]}]}}


# ---------------------------------------------------------------- what a session did

def outcome(stream, errors, returncode=None, timed_out=False):
    """What the saved events of one call say: status, text, cost, models. Also read after a kill."""
    result, usage, reached, helpers, failed, trying = None, {}, False, [], set(), False
    for line in load_lines(stream):
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "result":
            result = ev
        msg = ev.get("message")
        if ev.get("subtype") == "api_retry":                     # the service did not answer; a limit of requests (429) is another thing
            code = ev.get("error_status")
            trying = not isinstance(code, (int, float)) or not code or code >= 500
        elif ev.get("type") == "assistant" and isinstance(msg, dict) and msg.get("model") != "<synthetic>":
            trying = False                                       # it answered after all
        if ev.get("type") == "assistant" and isinstance(msg, dict) and msg.get("model") != "<synthetic>":
            reached = True
            blocks = msg.get("content")
            helpers += [(b.get("id"), str((b.get("input") if isinstance(b.get("input"), dict) else {}).get("subagent_type")))
                        for b in (blocks if isinstance(blocks, list) else [])
                        if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in ("Agent", "Task")]
            if isinstance(msg.get("usage"), dict):
                usage.setdefault((msg.get("id"), msg.get("model")), []).append(msg["usage"])
        elif ev.get("type") == "user" and isinstance(msg, dict) and isinstance(msg.get("content"), list):
            failed |= {str(b.get("tool_use_id")) for b in msg["content"] if isinstance(b, dict) and b.get("is_error") is True}
    helpers = [kind for number, kind in helpers if str(number) not in failed]            # one that was refused searched nothing
    text = (result or {}).get("result")
    text = text if isinstance(text, str) else ""
    bad = result is None or bool(result.get("is_error"))
    said = (text + "\n" + "\n".join(load_lines(errors))).strip()
    alone = len(text) < 300 and not re.search(r"[{|]|\]\(", text) and LIMIT_RE.search(text[:80])   # told as if it were a reply
    if alone or (bad or not text) and LIMIT_RE.search(said) or bad and ACCOUNT_RE.search(said):
        status = "usage-limit"
    elif not bad and text.strip():
        status = "ok"
    else:
        status = "timeout" if timed_out else "error"
    models = {}
    for (_id, model), rows in usage.items():
        rates = next((r for m, r in PRICES.items() if (model or "").startswith(m)), None)
        if rates:
            models[model] = models.get(model, 0.0) + sum(n * r for n, r in zip(tokens(rows), rates)) / 1e6
    cost = (result or {}).get("total_cost_usd")
    return {"status": status, "text": text, "message": said[-600:], "reached": reached,
            "down": status in ("error", "timeout") and bool(trying or DOWN_RE.search(text or said)), "helpers": len(helpers), "places": {p: helpers.count(p) for p in PLACES if p in helpers},
            "returncode": returncode, "cut": timed_out, "cost_usd": cost if isinstance(cost, (int, float)) else None,
            "counted_usd": round(sum(models.values()), 4), "turns": (result or {}).get("num_turns"),
            "models": (result or {}).get("modelUsage") or {m: {"costUSD": round(v, 4)} for m, v in models.items()}}


def load_lines(path):
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read().split("\n")


def tokens(rows):
    best = [0] * 5
    for u in rows:
        hour = (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0
        now_ = [u.get("input_tokens") or 0, u.get("output_tokens") or 0, u.get("cache_read_input_tokens") or 0,
                max(0, (u.get("cache_creation_input_tokens") or 0) - hour), hour]
        best = [max(x, y) for x, y in zip(best, now_)]
    return best


# ---------------------------------------------------------------- the run

class Run:
    def __init__(self, folder, project, language):
        self.folder, self.project = folder, project
        self.lock, self.out_lock, self.slots = threading.RLock(), threading.Lock(), threading.Semaphore(SESSIONS)
        self.asking, self.silent = threading.Lock(), None            # one question to the service at a time, and when it last gave no answer
        self.procs, self.stopping, self.mine = set(), False, []      # mine: the calls of this process
        self.began = time.time()
        if self.has("state.json"):
            self.state = json.loads(self.read("state.json"))
        else:
            self.state = {"schema": "triangulate-run/1", "method": METHOD, "run": os.path.basename(folder), "status": "open", "created": now(),
                          "date": datetime.now().strftime("%Y-%m-%d"), "language": language or "en", "mark": secrets.token_hex(4),
                          "steps": {}, "sessions": {}, "turns": {}, "not_done": {}, "problems": []}
            self.save_state()

    def ours(self):
        return self.state.get("method") == METHOD

    def finished(self):
        """Whether nothing is left to do. What another version delivered stays as it is."""
        return self.state["status"] == "complete" and self.has("report.md") and (
            not self.ours() or self.has("run-report.json") and not self.unchecked())

    # ---- files
    def path(self, name):
        return os.path.join(self.folder, name)

    def has(self, name):
        return os.path.isfile(self.path(name))

    def read(self, name):
        return load(self.path(name))

    def json(self, name):
        return json.loads(self.read(name))

    def write(self, name, value):
        save(self.path(name), value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1) + "\n")

    def save_state(self):
        with self.lock:
            self.write("state.json", self.state)

    def not_done(self, step, reason):
        with self.lock:
            self.state["not_done"].setdefault(step, reason[:400])
            self.save_state()

    def problem(self, text):
        with self.lock:
            if text not in self.state["problems"]:
                self.state["problems"].append(text[:400])
                self.save_state()

    def step(self, name, output, work, default=None):
        """Does a step whose output file is missing. A fault of the program in it is told and never ends the run."""
        if name in self.state["not_done"]:
            return
        if self.has(output):
            return
        with self.lock:
            self.state["steps"][name] = {"status": "running", "started": now()}
            self.save_state()
        try:
            work()
        except Stop:
            raise
        except Exception as err:  # noqa: BLE001 - the answer goes on without this step
            self.not_done(name, f"{type(err).__name__}: {err}")
            if default is not None:
                self.write(output, default)
        with self.lock:
            self.state["steps"][name].update(status="not-done" if name in self.state["not_done"] else "done", ended=now())
            self.save_state()

    # ---- sessions
    def emit(self, event):
        with self.out_lock:
            try:
                sys.stdout.write(json.dumps(event, ensure_ascii=True) + "\n")
                sys.stdout.flush()
            except (OSError, ValueError):
                pass                     # nobody listens any more; the files of R have it all

    def command(self, session, resume):
        effort, tools = AGENTS[session.split("-")[0]]
        rules, own = settings()["permissions"], tools.split(",")
        allowed = [r for r in rules["allow"] if r.split("(")[0] in own]
        denied = rules["deny"] + [t for t in ("WebSearch", "Agent") if t not in own]
        return ["claude", "-p", "--model", MODEL, "--effort", effort, "--output-format", "stream-json", "--verbose",
                "--permission-mode", "dontAsk", "--strict-mcp-config", "--setting-sources", "project,local",
                "--disable-slash-commands", "--tools", tools, *(["--allowedTools", ",".join(allowed)] if allowed else []),
                "--disallowedTools", ",".join(denied), *(["--agents", json.dumps(self.helpers())] if "Agent" in own else []),
                "--resume" if resume else "--session-id", self.state["sessions"][session]["id"]]

    def helpers(self):
        """The only helpers that guard.py lets the author launch: one for each kind of place, and one for any other part. They have the common
        rules by themselves, and not because the author copies them, which it may do only in part."""
        about = {"helper": "Researches one part of the question that is not of one kind of place", **PLACES}
        return {name: {"description": what + ". It has web search and the program that opens pages", "tools": ["WebSearch", "Bash"],
                       "prompt": self.fill("helper", place=self.fill("place-" + name, common=False) if name in PLACES else "")}
                for name, what in about.items()}

    def environment(self, session):
        keep = ("CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION", "GIT_CEILING_DIRECTORIES")
        env = {k: v for k, v in os.environ.items() if k in keep or not k.startswith(("ANTHROPIC_", "CLAUDE", "GIT_"))}
        env.setdefault(keep[0], SEARCHES)
        env.setdefault(keep[1], os.path.dirname(os.path.abspath(self.project)))
        if not AGENTS[session.split("-")[0]][1]:
            env["DISABLE_PROMPT_CACHING"] = "1"      # one turn with a long text: what it would write is dearer, and never read
        # A prompt holds texts of the web: without this, "@/a/file" in one could add that file to it, and no hook would see it.
        # The cache of 5 minutes: to write that of 1 hour costs 8 USD a million and not 5. Not for the author, who waits longer than that for
        # the reviewers and in writing the answer: a long session, written whole again, costs more than is saved.
        if session != "lead":
            env["CLAUDE_CODE_PROMPT_CACHE_TTL"] = "5m"
        return dict(env, DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_FILE_MENTIONS="1", TRIANGULATE_RUN=self.folder, TRIANGULATE_WHO=session)

    def call(self, *given):
        """One launch, when fewer than SESSIONS are going. What it waits is not counted as its time."""
        while not self.slots.acquire(timeout=1):
            if self.stopping:
                raise Stop("stopped", "the run was stopped")
        try:
            return self.launch(*given)
        finally:
            self.slots.release()

    def launch(self, turn, session, text, resume, seconds):
        """One launch of `claude`, recorded before it starts and after it ends."""
        calls = self.state["turns"][turn]["calls"]
        n = len(calls) + 1
        name = f"{turn}-{n}"
        stream, errors = self.path(f"streams/{name}.jsonl"), self.path(f"streams/{name}.stderr.txt")
        os.makedirs(self.path("streams"), exist_ok=True)
        self.write(f"prompts/{name}.md", text)
        row = {"n": n, "session": session, "session_id": self.state["sessions"][session]["id"], "resume": resume,
               "started": now(), "status": "running"}
        with self.lock:
            calls.append(row)
            self.mine.append(row)
            self.save_state()
        began, timed_out = time.monotonic(), False
        with open(self.path(f"prompts/{name}.md"), "rb") as fi, open(errors, "wb") as fe:
            if self.stopping:
                raise Stop("stopped", "the run was stopped")
            # In this process's own group: who ends the group of the run ends its sessions too.
            p = subprocess.Popen(self.command(session, resume), stdin=fi, stdout=subprocess.PIPE, stderr=fe,
                                 cwd=self.project, env=self.environment(session))
        self.procs.add(p)
        if self.stopping:                # the signal came between the two lines above
            p.terminate()
        with self.lock:
            row.update(pid=p.pid, proc_start=proc_start(p.pid))
            self.save_state()
        reader = threading.Thread(target=self.copy, args=(p.stdout, stream, turn), daemon=True)
        reader.start()
        try:
            p.wait(max(1, seconds))
        except subprocess.TimeoutExpired:
            timed_out = True
            p.terminate()
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        reader.join(10)
        self.procs.discard(p)
        return self.close_call(row, name, p.returncode, timed_out, time.monotonic() - began)

    def copy(self, pipe, stream, turn):
        with open(stream, "wb") as fo:
            for line in pipe:
                fo.write(line)
                fo.flush()
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict):
                    if ev.get("type") == "result":
                        ev["type"] = "session_result"
                    self.emit(dict(ev, turn_of_run=turn))

    def close_call(self, row, name, returncode, timed_out, seconds):
        got = outcome(self.path(f"streams/{name}.jsonl"), self.path(f"streams/{name}.stderr.txt"), returncode, timed_out)
        text = got.pop("text")
        if got["status"] == "ok":
            got.pop("message")
            self.write(f"replies/{name.rsplit('-', 1)[0]}.txt", text)       # before the state says so
        elif self.stopping:
            got["status"] = "stopped"
        with self.lock:
            self.own_part(row, got)
            row.update(got, seconds=round(seconds, 1), ended=now())
            self.save_state()
        return row

    def own_part(self, row, got):
        """A resumed session tells the cost of all its calls together: what its earlier calls told is taken
        away, so that each call holds its own and a sum counts nothing twice."""
        if got["cost_usd"] is None:
            return
        told = {"cost": got["cost_usd"], "models": got["models"]}
        before = [c["told"] for t in self.state["turns"].values() for c in t["calls"]
                  if c is not row and c["session_id"] == row["session_id"] and c.get("told")]
        last = max(before, key=lambda x: x["cost"], default=None)
        if row["resume"] and last and told["cost"] >= last["cost"]:
            got["cost_usd"] = round(told["cost"] - last["cost"], 6)
            got["models"] = {m: {k: round(v - last["models"].get(m, {}).get(k, 0), 6)
                                 if isinstance(v, (int, float)) and k not in ("contextWindow", "maxOutputTokens") else v
                                 for k, v in use.items()} for m, use in told["models"].items()}
        got["told"] = told

    def settle(self, turn):
        """A call that was going when an earlier process died: end what is left of it, and keep its reply if it gave one."""
        for row in self.state["turns"][turn]["calls"]:
            if row["status"] != "running":
                continue
            pid = row.get("pid")
            if pid and row.get("proc_start") and proc_start(pid) == row["proc_start"]:
                try:
                    os.kill(pid, signal.SIGKILL)
                    while proc_start(pid) == row["proc_start"] and not zombie(pid):
                        time.sleep(0.05)
                except (ProcessLookupError, PermissionError):
                    pass
            name = f"{turn}-{row['n']}"
            stream = self.path(f"streams/{name}.jsonl")
            seconds = 0.0
            if os.path.isfile(stream):
                start = datetime.strptime(row["started"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
                seconds = max(0.0, os.path.getmtime(stream) - start)
            if self.close_call(row, name, None, False, seconds)["status"] == "error":
                row["status"] = "interrupted"
                self.save_state()

    def calls_of(self, turn):
        """The calls that count for the time of a turn: of one that was opened again, only those made since."""
        data = self.state["turns"][turn]
        return data["calls"][data.get("since", 0):]

    def spent(self, turn):
        return sum(c.get("seconds") or 0 for c in self.calls_of(turn))

    def ask(self, turn, session, prompt, fresh, limit, must=False, total=None):
        """The reply to one turn, or None when it could not be had. fresh: the prompt for a session that knows nothing.
        must: the run cannot go on without it (Stop instead of None). total: seconds that its calls never pass, all together;
        without it, a turn whose time is over has LIMITS["again"] more."""
        with self.lock:
            data = self.state["turns"].setdefault(turn, {"session": session, "status": "open", "calls": []})
            self.state["sessions"].setdefault(session, {"id": None, "model": MODEL, "effort": AGENTS[session.split("-")[0]][0]})
        self.settle(turn)
        saved = f"replies/{turn}.txt"
        failures, extra, sound = 0, 0, None
        while not self.has(saved):
            if data["status"] == "failed":
                return None
            card = self.state["sessions"][session]
            calls = self.calls_of(turn)
            here = [c for c in (data["calls"] if data.get("stops") else calls) if c["session_id"] == card["id"] and c.get("reached")]
            spent = self.spent(turn)
            over = spent >= 0.98 * limit and any(c.get("reached") for c in calls)
            if over and any(c.get("closing") and c["status"] not in ("usage-limit", "stopped") for c in calls) and not must:
                return self.fail(turn, "its time was over")
            if total is not None and spent >= 0.98 * total:
                return self.fail(turn, "its time was over")
            if here:
                text, resume = TIME_OVER if over else INTERRUPTED, True
            elif card["id"] and card.get("used"):
                text, resume = prompt, True          # an earlier turn of this session was answered
            else:
                with self.lock:
                    card.update(id=str(uuid.uuid4()), used=False)
                text, resume = fresh, False
            if total is None:
                seconds = LIMITS["again"] if over else max(limit - spent, min(limit, LIMITS["again"]))
            else:
                seconds = (limit if spent < 0.98 * limit else total) - spent
            row = self.call(turn, session, text, resume, seconds)
            with self.lock:
                row["closing"] = over
            status = row["status"]
            if status == "ok":
                if over or row["cut"]:           # cut after a reply: it may have been waiting for a helper
                    self.problem(f"{turn} was cut by time: it gave what it had")
                break
            if status in ("usage-limit", "stopped"):
                self.save_state()
                raise Stop(status, row.get("message") or status)
            if status == "timeout" and row["reached"] and not over:
                continue                 # asked now for what it has
            failures += 1
            # In an outage the session is as it was, with all that it read. When the service answers others, the outage may have just ended: the
            # same session is tried once more, and only if it fails again a new one takes its place.
            more = failures >= TRIES and row["down"] and (
                extra == 1 and resume and not row["reached"] or not extra and (self.lasts(data) or not self.has("draft.md")) and self.answers())
            if resume and (LOST_RE.search(row.get("message") or "") or failures == TRIES - 1 and not row["reached"] and not row["down"] or more and extra):
                self.problem(f"the session of {session} could not be resumed; a new one was opened")
                with self.lock:
                    sound = {"id": card["id"], "used": card.get("used")} if more else None
                    card.update(id=None, used=False)
            extra += bool(more)
            if failures >= TRIES and not more:
                if sound and row["down"] and not row["reached"]:       # the new one fails as well: it was not the session
                    with self.lock:
                        card.update(sound)
                        self.save_state()
                if must:
                    raise Stop("error", f"{turn}: {row.get('message') or status}")
                return self.fail(turn, row.get("message") or status, alone=bool(extra) or None)
            time.sleep(PAUSE)
        with self.lock:
            data["status"] = "done"
            self.state["sessions"][session]["used"] = True
            self.save_state()
        return self.read(saved)

    def fail(self, turn, reason, alone=None):
        """The run goes on without this turn. But after the draft, when it is the service of Claude that is down, the run stops: without its
        reviewers or its correction the answer would be less than what is paid for, and the same command asks for them later. alone: whether
        it was seen that the service answers others and this turn goes on failing; None when it was not looked at."""
        data = self.state["turns"][turn]
        rows = self.calls_of(turn) or [{}]
        down = rows[-1].get("down") or rows[-1].get("status") == "error" and any(c.get("down") for c in rows)       # it may end with other words
        stop = down and (self.has("draft.md") or turn == "lead-again") and (
            turn in ("correction", "correction-again") or not (self.lasts(data) and (self.answers() if alone is None else alone)))
        with self.lock:
            if stop:
                data.update(stops=data.get("stops", 0) + 1, since=len(data["calls"]))
                data.setdefault("down", now())
                self.save_state()
                raise Stop("outage", f"{turn}: {(rows[-1].get('message') or reason)[-300:]}")
            data.update(status="failed", reason=reason[-400:])
            self.save_state()

    def lasts(self, data):
        """Whether a turn has stopped the run three times, the first one a day ago or more."""
        return data.get("stops", 0) >= 3 and now() >= (datetime.strptime(data["down"], "%Y-%m-%dT%H:%M:%SZ") + timedelta(seconds=LASTS)).strftime(
            "%Y-%m-%dT%H:%M:%SZ")

    def answers(self):
        """Whether the service of Claude answers a word to a session of its own. A "no" serves for a minute: the reviewers fail together."""
        with self.asking:
            if self.silent and time.monotonic() - self.silent < 60:
                return False
            with self.lock:
                self.state["turns"].setdefault("service", {"session": "service", "status": "done", "calls": []})
                self.state["sessions"]["service"] = {"id": str(uuid.uuid4()), "model": MODEL, "effort": AGENTS["service"][0]}
            self.settle("service")
            row = self.call("service", "service", SERVICE, False, LIMITS["close"])
            if row["status"] in ("usage-limit", "stopped"):
                raise Stop(row["status"], row.get("message") or row["status"])
            self.silent = None if row["status"] == "ok" else time.monotonic()
            return row["status"] == "ok"

    def stands(self):
        """The file with the last text of an answer that is not finished."""
        return next((self.path(name) for name in ("repaired.md", "amended.md", "corrected.md", "draft.md") if self.has(name)), None)

    def ask_json(self, step, turn, session, prompt, fresh, name, valid, total=None, least=None):
        """The JSON of a checker, asked once more when it cannot be read; None when it is recorded as not done. total: see ask;
        here it holds both times. least: what is enough in the second one."""
        reply = self.ask(turn, session, prompt, fresh, LIMITS["checker"] if total is None else total - LIMITS["close"],
                         total=total)
        for again in (True, False):
            if reply is None:
                fault = self.state["turns"][turn].get("reason") or "no reply"
                break
            try:
                value = A.read_json(reply, name)
                if valid(value) or least and not again and least(value):
                    return value
                fault = f'the list "{name}" holds nothing that can be used'
            except ValueError as err:
                fault = str(err)
            if again:
                left = None if total is None else max(1, total - self.spent(turn))
                turn += "-again"
                reply = self.ask(turn, session, f"Your last reply could not be used: {fault}. Give it again, whole: JSON only, in the "
                                 "form asked.", fresh, LIMITS["again"] if left is None else left, total=left)
        self.not_done(step, fault)
        return None

    # ---- the steps
    def fill(self, name, **values):
        return fill(name, self.state["date"], self.state["mark"], **values)

    def web(self):
        os.environ.update(TRIANGULATE_RUN=self.folder)
        import web
        return web

    def begin(self):
        """The author's first turn: what has to be answered, and the connected sources that can help, with their queries."""
        lines, request = self.web().catalogue(self.folder), self.read("request.md")
        with self.lock:
            self.state["sources_on"] = list(lines)
        prompt = self.fill("start", common=False, sources="\n".join(lines.values()) or "None is available now.", request=request)

        def needs():
            """The points of the last reply that gave some: asked again for its sources, the author may leave them out."""
            found = []
            for reply in filter(self.has, ("replies/start.txt", "replies/start-again.txt")):
                try:
                    found = A.points(A.read_json(self.read(reply), "needs"), "needs", "need") or found
                except ValueError:
                    continue
            return found

        value = self.ask_json("start", "start", "lead", prompt, prompt, "sources", lambda v: W.choices(v, lines) or not v["sources"] and needs(),
                              LIMITS["start"], least=lambda v: needs())
        self.write("needs.json", needs())
        if value:
            chosen, named = W.choices(value, lines), list(filter(None, (A.word(s, "id") for s in value["sources"])))
            for fault, names in (("that are not in the list", [n for n in named if n.lower() not in lines]),
                                 ("without a query", [n for n in named if n.lower() in lines and n.lower() not in chosen])):
                if names:
                    self.problem(f"the author chose sources {fault}: " + ", ".join(names))
            self.write("choice.json", chosen)       # the last one: it says that the step is done

    def sweep(self):
        web, chosen = self.web(), self.json("choice.json")
        rows = W.search_all(self, chosen, lambda name, words, lang, end: web.results(name, words, lang, self.folder, end=end, by="program"),
                            LIMITS["sweep"])
        if rows is None:
            raise Stop("stopped", "the run was stopped")
        if rows and not any(row["items"] for row in rows):
            self.not_done("sweep", "no connected source gave a result: " + ", ".join(sorted({
                f"{row['source']} ({row['status']})" for row in rows})))
        self.write("sweep.json", rows)

    def points(self):
        """The two lists of what has to be answered, for the author."""
        out = []
        for title, name in (("Yours, made before any search", "needs.json"), ("That of another reader, after a short search", "expected.json")):
            try:
                value = self.maybe(name) or []
                out.append(A.points_text(title, value if isinstance(value, list) else A.points(value, "points", "point")))
            except Exception as err:  # noqa: BLE001 - a list never costs the answer
                self.not_done(f"list of points, {name}", f"{type(err).__name__}: {err}")
        return "\n\n".join(filter(None, out)) or "Neither list could be made."

    def found(self):
        """What the program's own search gave, for the author."""
        rows = self.maybe("sweep.json")
        try:
            text = W.shown(rows or [], A.key)
        except Exception as err:  # noqa: BLE001
            self.not_done("list of the sweep", f"{type(err).__name__}: {err}")
            rows, text = None, ""
        if rows is None:
            return "Nothing: that search could not be made."
        return text or "Nothing: no source of the list was chosen."

    def lead_prompt(self):
        return self.fill("lead", request=self.read("request.md"), points=self.points(), found=self.found())

    def research(self):
        prompt = self.lead_prompt()
        draft = self.ask("lead", "lead", prompt, prompt, LIMITS["lead"], must=True)
        if not A.links(draft):
            second = self.ask("lead-again", "lead", "Your last reply holds no source, and only your last reply is read. If your helpers "
                              "are still working, wait for them. Reply with the whole answer, in the form asked, and nothing else.",
                              prompt, LIMITS["again"])
            draft = second if second and (A.links(second) or len(second) > len(draft)) else draft
        self.write("draft.md", self.still(self.inline(A.unfenced(draft))).strip("\r\n"))

    def inline(self, text):
        """The text with each address beside its link: the check cannot see one that stands apart."""
        try:
            return A.inline(text)
        except Exception as err:  # noqa: BLE001
            self.problem(f"links with their address apart: {type(err).__name__}: {err}")
            return text

    def still(self, text):
        """The text without images and tags that a viewer would load by itself: a page may have asked for one, to send data out.
        It goes before every check, which would ask for the address."""
        try:
            new, taken = A.still(text)
        except Exception as err:  # noqa: BLE001
            self.problem(f"images and tags: {type(err).__name__}: {err}")
            return A.inert(text)
        for what in taken:
            self.problem(f"the program took out of the answer what a viewer would load by itself: {what}")
        return A.inert(new)

    def blind_list(self):
        prompt = self.fill("gaps-1", request=self.read("request.md"))
        value = self.ask_json("gaps-1", "gaps-1", "gaps", prompt, prompt, "points", lambda v: A.points(v, "points", "point"), LIMITS["list"])
        if value:
            self.write("expected.json", value)

    def prepare(self):
        draft, pages = self.read("draft.md"), A.Pages(self.folder)
        rows = A.statements(draft, pages)
        try:
            groups = A.origins(rows, pages)
        except Exception as err:  # noqa: BLE001
            groups = []
            self.not_done("origins", f"{type(err).__name__}: {err}")
        self.write("origins.json", groups)
        try:
            self.read_again(draft, pages)
        except Exception as err:  # noqa: BLE001
            self.not_done("left-out", f"{type(err).__name__}: {err}")
        self.write("program-objections.json", A.program_objections(draft, rows, pages, groups, self.unread(draft)))
        self.write("statements.json", rows)              # the last one: it says that the step is done

    def read_again(self, draft, pages):
        """R/left-<n>.md: all that the author had before them, for those who look for what the answer leaves out."""
        cited = [page for page in map(pages.get, dict.fromkeys(u for _a, _z, u in A.links(draft))) if page]
        with self.lock:
            streams = [self.path(f"streams/{turn}-{c['n']}.jsonl") for turn, data in self.state["turns"].items() if data["session"] == "lead"
                       for c in data["calls"]]
        texts = S.texts(self.folder, pages, cited, streams, self.found() if self.maybe("sweep.json") else "")
        parts, left = S.packed(texts)
        for n, text in enumerate(parts, 1):
            self.write(f"left-{n}.md", text + "\n")
        with self.lock:
            self.state["read_again"] = S.told(texts, parts, left)

    def request(self):
        return "<request>\n" + self.read("request.md").strip() + "\n</request>"

    def tag(self, name, text):
        return tagged(name, text, self.state["mark"])

    def facts(self):
        draft = self.read("draft.md")
        prompt = self.fill("facts", request=self.read("request.md"), draft=draft, counted=A.counted_text(draft, A.Pages(self.folder)))
        value = self.ask_json("facts", "facts", "facts", prompt, prompt, "facts", lambda v: True)
        if value:
            self.write("facts.json", value)

    def left_out(self, n):
        name = f"left-out-{n}"
        prompt = self.fill("left-out", common=False, part=f"{n} of {len(self.parts())}", material=self.read(f"left-{n}.md"),
                           request=self.read("request.md"), draft=self.read("draft.md"))
        value = self.ask_json(name, name, f"reader-{n}", prompt, prompt, "left_out", lambda v: True)
        if value:
            self.write(name + ".json", value)

    def find_gaps(self):
        if not self.has("expected.json"):        # the first list comes before the draft, or the comparison is not blind
            self.not_done("gaps-2", "the first list was not made")
            return
        prompt = self.fill("gaps-2", draft=self.read("draft.md"), needs=A.points_text("", self.maybe("needs.json") or []) or "It made none.")
        fresh = prompt + "\n\nThis is your list, and the request:\n" + self.tag("points", self.read("expected.json")) + "\n" + self.request()
        value = self.ask_json("gaps-2", "gaps-2", "gaps", prompt, fresh, "gaps", lambda v: True)
        if value:
            self.write("gaps.json", value)

    def parts(self):
        """The numbers of R/left-<n>.md, the parts of what the author had before them."""
        return sorted(int(m.group(1)) for m in map(re.compile(r"left-(\d+)\.md$").match, os.listdir(self.folder)) if m)

    def maybe(self, name):
        return self.json(name) if self.has(name) else None

    def gather(self):
        rows, pages = self.maybe("statements.json") or [], A.Pages(self.folder)
        items = self.maybe("program-objections.json") or []
        for name, given in (("facts", {"facts": self.maybe("facts.json")}),
                            ("left out", {"left_out": [v for n in self.parts() if (v := self.maybe(f"left-out-{n}.json"))]}),
                            ("gaps", {"gaps": self.maybe("gaps.json")})):
            try:
                items = items + A.checker_objections(rows, pages, **given)
            except Exception as err:  # noqa: BLE001 - one checker never costs the others
                self.not_done(f"objections of {name}", f"{type(err).__name__}: {err}")
        try:
            items = A.in_order(items, rows)
        except Exception as err:  # noqa: BLE001 - out of order they are worth the same
            self.problem(f"order of the objections: {type(err).__name__}: {err}")
        self.write("objections.json", A.numbered(items))

    def notes(self):
        """[(who, note)] of all the reviewers: what they found and has no place in their form."""
        names = [("gap finder, before the draft", "expected.json"), ("gap finder", "gaps.json"), ("checker of the facts", "facts.json")] + [
            (f"reader of all that you had {n}", f"left-out-{n}.json") for n in self.parts()]
        return self.noted(names)

    def noted(self, names):
        return [(who, note) for who, name in names if isinstance(v := self.maybe(name), dict) and (note := A.word(v, "notes"))]

    def second_notes(self):
        return self.noted([("reader of what the correction took out", "lost.json"), ("reader who compared the parts of the answer", "agrees.json"),
                           ("reader in the place of the person", "person.json")])

    def information(self, notes):
        """What the author is told and asks for no reply. It never costs the correction."""
        try:
            return A.notes_text(notes) or "Nothing."
        except Exception as err:  # noqa: BLE001
            self.problem(f"notes_text: {type(err).__name__}: {err}")
            return "Nothing."

    def correct(self):
        draft, items, notes = self.read("draft.md"), self.json("objections.json"), self.notes()
        replies, text = {}, draft
        if items or notes:
            given = {"objections": A.objections_text(items, self.maybe("statements.json") or []) or "None.",
                     "information": self.information(notes)}
            prompt = self.fill("correction", **given)
            fresh = (self.lead_prompt() + "\n\nThe research is done, and this is your draft:\n" + self.tag("draft", draft)
                     + "\n\n" + self.fill("correction", common=False, **given))
            reply, fault, brief = self.ask("correction", "lead", prompt, fresh, LIMITS["correction"]), "there was no reply", False
            if reply is None:
                fault = self.state["turns"]["correction"].get("reason") or fault
            for again in (True, False):
                if reply is not None:
                    new, said = A.split_correction(reply)
                    new = self.still(self.inline(new))
                    replies.update({r["id"]: r for r in said})
                    fault = A.correction_fault(new, draft, shorter=brief)
                    if not fault:
                        text = new
                        break
                    if again:
                        brief = fault == A.BRIEF and not A.correction_fault(new, draft, shorter=True)
                        reply = self.ask("correction-again", "lead", f"Your last reply cannot be used: {fault}. Give it again, whole, in "
                                         "its two parts: the whole corrected answer, from its first word to the last source; then the line "
                                         "=====OBJECTIONS===== and one line for each objection." + " If nothing is missing in it, and it is that "
                                         "short because the request gives a maximum, give it again as it is." * brief, fresh, LIMITS["again"])
            if fault:
                replies = {}
                self.not_done("correction", fault)
        self.write("corrected.md", text)
        lost = [o["id"] for o in items if o["id"] not in replies]
        if lost and "correction" not in self.state["not_done"]:
            try:
                replies.update(self.ask_replies([o for o in items if o["id"] in lost], text))
            except Stop:
                raise
            except Exception as err:  # noqa: BLE001 - the corrected answer stands without them
                self.problem(f"{len(lost)} objections without a reply were not asked for again: {type(err).__name__}: {err}")
        self.write("replies.json", [replies[o["id"]] for o in items if o["id"] in replies])

    def ask_replies(self, items, text):
        """{number: reply} of the objections to which the correction gave none."""
        asked = ("These objections have no reply: " + ", ".join(o["id"] for o in items) + '. Do not write the answer again. Reply only with '
                 'one line for each: "O-01 | corrected | what changed" or "O-01 | kept | reason".')
        given = self.tag("objections", A.objections_text(items, self.maybe("statements.json") or []))
        reply = self.ask("correction-replies", "lead", asked, f"{asked}\n\n{given}\n\nThe corrected answer:\n" + self.tag("draft", text),
                         LIMITS["again"])
        return {r["id"]: r for r in A.read_replies(reply or "") if r["id"] in {o["id"] for o in items}}

    # ---- the second look, at the corrected answer: what it lost, whether its parts agree, whether it serves the person. No
    # agent compares each new sentence with its source again: it costs ten times as much as one reader, and most of what it says is of little worth.
    def lost(self):
        prompt = self.fill("lost", common=False, request=self.read("request.md"), before=self.read("draft.md"), draft=self.read("corrected.md"),
                           objections=A.objections_text(A.with_replies(self.maybe("objections.json") or [], self.maybe("replies.json") or []),
                                                        self.maybe("statements.json") or []) or "None.")
        value = self.ask_json("lost", "lost", "reader-lost", prompt, prompt, "lost", lambda v: not v["lost"] or any(A.word(f, "what") for f in v["lost"]))
        if value:
            self.write("lost.json", value)

    def look_whole(self, name):
        prompt = self.fill(name, common=False, request=self.read("request.md"), draft=self.read("corrected.md"))
        value = self.ask_json(name, name, "reader-" + name, prompt, prompt, "found", lambda v: not v["found"] or any(A.word(f, "problem") for f in v["found"]))
        if value:
            self.write(name + ".json", value)

    def gather_again(self):
        items = A.lost_objections(self.maybe("statements.json") or [], (self.maybe("lost.json") or {"lost": []})["lost"])
        for name, who in WHOLE.items():
            items += A.reader_objections(who, (self.maybe(name + ".json") or {"found": []})["found"])
        try:
            pages = A.Pages(self.folder)
            items += A.loose_figures(A.statements(self.read("corrected.md"), pages), pages, *([str(row.get("text") or "") for row in S.rows(self.folder, log)] for log in (S.SUMS, S.LOG)))
        except Exception as err:  # noqa: BLE001 - it never costs the other objections
            self.problem(f"figures without support: {type(err).__name__}: {err}")
        self.write("objections-2.json", A.numbered(items, "R"))

    def without(self):
        """What the author is told when the last answer that its session remembers is a correction that was not taken."""
        return ", without your correction, which could not be used" * ("correction" in self.state["not_done"])

    def amend(self):
        """The second correction, by edits: the whole answer written again would be one more text that nobody has seen."""
        text, items, notes = self.read("corrected.md"), self.maybe("objections-2.json") or [], self.second_notes()
        done, kept = [], []
        if items or notes:
            given = {"draft": text, "objections": A.objections_text(items, []) or "None.",
                     "information": A.notes_text(notes) or "Nothing.", "without": self.without()}
            fresh = self.lead_prompt() + "\n\nThe research is done and the answer is written.\n\n" + self.fill("amend", common=False, **given)
            turn, asked = "amend", self.fill("amend", **given)
            for limit in (LIMITS["amend"], LIMITS["again"]):
                value = self.ask_json(turn, turn, "lead", asked, fresh, "edits", lambda v: True, limit)
                if not value:
                    break
                made = [[r["old"], r["new"]] for r in done if not r["refused"]]         # asked for the rest, it may give it all again
                edits = [e for e in value["edits"] if [e.get("old"), e.get("new")] not in made]
                new, rows = A.repaired(text, edits, None)
                rows = [dict(r, id=A.word(e, "id"), turn=turn) for r, e in zip(rows, edits)]
                kept += [k for k in value["kept"] if isinstance(k, dict)] if isinstance(value.get("kept"), list) else []
                fault = A.correction_fault(new, text)
                if fault:
                    rows = [dict(r, refused=r["refused"] or f"all the changes of this turn were discarded: {fault}") for r in rows]
                    self.not_done(turn, fault)
                else:
                    text = new
                done += rows
                again = [r for r in rows if r["refused"]]
                if fault or not again:
                    break
                turn, asked = "amend-rest", (
                    "The other edits are made. These could not be, each one for the reason beside it. Give only these again, in the same form, so that they can: "
                    "\"old\" has to be copied from the answer as it is with the others made, and with more of its line when the words are repeated. This is the "
                    "last time, and an edit that belongs to a change made in another place cannot be left out, or the answer would say two things. If one is "
                    "no longer needed, say why in \"kept\". JSON only.\n" + self.tag("faults", "\n\n".join(
                        f"{r['id']}: {r['refused']}\nOld: {r['old']}\nNew: {r['new']}" for r in again)))
                fresh = f"{fresh}\n\n{asked}\n\nThe answer as it stands now:\n" + self.tag("draft", text)
        self.write("amends.json", {"edits": done, "kept": kept})
        self.write("amended.md", text)

    def find_faults(self):
        draft, lists = self.read("amended.md"), []
        try:
            lists = self.shop_lists(draft)
        except Exception as err:  # noqa: BLE001 - the other faults are looked for all the same
            self.problem(f"links to lists of shops: {type(err).__name__}: {err}")
        self.write("faults.json", A.faults(draft, A.Pages(self.folder), self.opener(), self.state["language"], lists))

    def unread(self, text):
        """The addresses that a text cites and that neither the author nor a helper was given. The store does not tell it: the
        reviewers and the last check open pages too."""
        try:
            return S.unread(self.folder, A.Pages(self.folder), [u for _a, _z, u in A.links(text)], A.key)
        except Exception as err:  # noqa: BLE001 - a note never costs the check
            self.problem(f"cited addresses that the author did not read: {type(err).__name__}: {err}")
            return []

    def repair(self):
        """Asked only when the last check would mark something."""
        draft, found = self.read("amended.md"), self.json("faults.json")
        text = draft
        if found:
            # The last answer that the session remembers may be a correction that was not taken, or have links that the program wrote out.
            given = {"draft": draft, "faults": A.faults_text(found),
                     "without": self.without()}
            fresh = self.lead_prompt() + "\n\nThe research is done and the answer is written.\n\n" + self.fill("repair", common=False, **given)
            value = self.ask_json("repair", "repair", "lead", self.fill("repair", **given), fresh, "edits", lambda v: True, LIMITS["repair"])
            if value:
                new, rows = A.repaired(draft, value["edits"], [f["url"] for f in found])
                fault = A.correction_fault(new, draft)
                if fault:
                    rows = [dict(r, refused=r["refused"] or f"the whole repair was discarded: {fault}") for r in rows]
                self.write("repairs.json", rows)
                if fault:
                    self.not_done("repair", fault)
                else:
                    text = new
        self.write("repaired.md", text)

    def opener(self):
        """web.open_page for one check, until its time is over."""
        end = time.monotonic() + LIMITS["open"]

        def opener(url):
            if self.stopping:
                raise Stop("stopped", "the run was stopped")
            return None if time.monotonic() > end else self.web().open_page(url, self.folder)

        return opener

    def unchecked(self):
        return not (self.maybe("final.json") or {"ran": False})["ran"]

    def check(self):
        """report.md first, so that nothing after it can cost the answer."""
        text = self.still(self.read("repaired.md"))
        self.write("repaired.md", text)
        got = A.final_check(text, self.folder, self.opener(), self.state["language"])
        self.write("report.md", got.pop("text"))
        if not A.links(self.read("report.md")):
            self.problem(NO_SOURCE)
        self.write("final.json", got)

    def deliver(self):
        for name, make in (("checks.md", self.checks_text), ("run-report.json", self.report)):
            try:
                value = make()
            except Exception as err:  # noqa: BLE001 - the report is already written
                self.problem(f"{name} is not complete: {type(err).__name__}: {err}")
                value = (f"# Checks\n\nThis file could not be made ({type(err).__name__}). The answer is in report.md.\n"
                         if name == "checks.md" else {"status": "complete", "cost_usd": None, "problems": self.state["problems"]})
            # The record repeats words of the answer: none of them may load an image either.
            self.write(name, A.inert(value) if name == "checks.md" else value)

    def author_and_reviewers(self):
        self.together([(self.step, "start", "choice.json", self.begin), (self.step, "gaps-1", "expected.json", self.blind_list)])
        if self.has("choice.json"):
            self.step("sweep", "sweep.json", self.sweep)
        self.step("draft", "draft.md", self.research)
        self.need_draft()
        self.step("prepare", "statements.json", self.prepare)
        self.together([(self.step, "facts", "facts.json", self.facts), (self.step, "gaps-2", "gaps.json", self.find_gaps)]
                      + [(self.step, f"left-out-{n}", f"left-out-{n}.json", lambda n=n: self.left_out(n)) for n in self.parts()])

    def need_draft(self):
        if not self.has("draft.md"):
            with self.lock:
                cause = self.state["not_done"].pop("draft", "unknown cause")      # tried again by the next `go`
                self.save_state()
            raise Stop("error", "there is no draft: " + cause)

    def try_again(self):
        """What failed, as in an outage, is asked again by the next `go` while it is still of use: the first turns, until the author has begun
        its research, and the reviewers of each look, until its objections are put together."""
        turns = self.state["turns"]
        for turn in {"lead", "service"} & set(turns):
            self.settle(turn)                                        # killed in the middle of it, the author had begun
        for data in turns.values():
            if data["status"] == "open" and data.get("stops") and data["calls"] and data["calls"][-1].get("down"):
                data["since"] = len(data["calls"])                   # killed in an outage: its time begins anew, as if the run had stopped
        begun = self.has("draft.md") or any(c.get("reached") for c in turns.get("lead", {}).get("calls", []))
        with self.lock:
            for turn, data in turns.items():
                step = turn.removesuffix("-again")
                told = "objections-2.json" if step in ("lost", *WHOLE) else "objections.json"
                late = begun if step in ("start", "gaps-1") else data["session"] == "lead" or self.has(told)
                if data["status"] == "failed" and not late:
                    data.update(status="open", reason="", since=len(data["calls"]))
                    self.state["not_done"].pop(step, None)
            self.save_state()

    def go(self):
        self.try_again()
        self.author_and_reviewers()
        self.step("objections", "objections.json", self.gather, default=[])
        self.step("correction", "replies.json", self.correct, default=[])
        if not self.has("corrected.md"):
            self.write("corrected.md", self.read("draft.md"))
        self.second_look()
        self.step("faults", "faults.json", self.find_faults, default=[])
        self.step("repair", "repaired.md", self.repair)
        if not self.has("repaired.md"):
            self.write("repaired.md", self.read("amended.md"))
        if self.unchecked() and self.has("final.json"):          # it failed in an earlier `go`
            os.remove(self.path("final.json"))
        with self.lock:
            self.state["not_done"].pop("final", None)
        self.step("final", "final.json", self.check)
        if not self.has("report.md"):
            self.write("report.md", self.read("repaired.md"))
        self.state["status"] = "complete"
        self.deliver()
        self.save_state()

    def second_look(self):
        corrected = self.read("corrected.md") != self.read("draft.md")
        self.together([(self.step, "lost", "lost.json", self.lost)] * corrected
                      + [(self.step, name, name + ".json", lambda name=name: self.look_whole(name)) for name in WHOLE])
        self.step("objections-2", "objections-2.json", self.gather_again, default=[])
        self.step("amend", "amended.md", self.amend)
        if not self.has("amended.md"):
            self.write("amended.md", self.read("corrected.md"))

    def together(self, jobs):
        """Jobs at the same time. All end before anything is raised; a usage limit speaks first."""
        faults = []

        def work(job):
            try:
                job[0](*job[1:])
            except BaseException as err:  # noqa: BLE001 - raised again below, in the main thread
                faults.append(err)

        threads = [threading.Thread(target=work, args=(job,)) for job in jobs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if faults:
            raise min(faults, key=lambda e: getattr(e, "kind", "") != "usage-limit")

    def stop(self, *_signal):
        self.stopping = True
        for p in list(self.procs):
            try:
                p.terminate()
            except OSError:
                pass

    # ---- records
    def calls(self):
        return [dict(c, turn=t) for t, data in self.state["turns"].items() for c in data["calls"]]

    def reach(self):
        """How far the run went: calls to each connected source, and pages read."""
        used = {}
        for line in load_lines(self.path("requests.jsonl")):
            try:
                row = json.loads(line)
                if row["api"] and row["hop"] == 0:
                    used[row["api"]] = used.get(row["api"], 0) + 1
            except (ValueError, KeyError, TypeError):
                continue
        return {"calls_by_source": used, "pages_read": len({
            p["doc"] for p in A.Pages(self.folder).by_key.values() if p.get("state") == "ok"})}

    def lengths(self):
        """Words without the list of sources, to be told: nothing limits them."""
        return {name: A.length(self.read(file)) for name, file in (("draft", "draft.md"), ("final", "report.md")) if self.has(file)}

    def sources(self):
        """What became of each connected source: chosen, searched, opened, cited."""
        cited = {A.key(u) for _a, _z, u in A.links(self.read("report.md"))}
        pages = A.Pages(self.folder)
        return W.record(self.maybe("choice.json") or {}, self.maybe("sweep.json") or [], W.found_by(self.folder),
                        lambda url: pages.state(url) == "ok", lambda url: A.key(url) in cited, lambda url: pages.state(url) in ("blocked", "dead", "error"))

    def report(self):
        calls = self.calls()
        return {"schema": "triangulate-run-report/1", "run": self.state["run"], "status": self.state["status"],
                "language": self.state["language"], "reach": self.reach(), "read_again": self.state.get("read_again"),
                "sources": self.sources(), "sources_on": self.state.get("sources_on") or [],
                "words": self.lengths(), **totals(calls), "sessions": len({c["session_id"] for c in calls}),
                "helpers": sum(c.get("helpers") or 0 for c in calls), "places": self.places(calls), "not_done": self.state["not_done"],
                "problems": self.state["problems"], "calls": [
                    {k: c.get(k) for k in ("turn", "session", "session_id", "resume", "status", "started", "seconds", "turns",
                                           "helpers", "cost_usd", "counted_usd", "models")} for c in calls]}

    def places(self, calls):
        """{kind of place: how many helpers of its own searched it}."""
        return {p: sum((c.get("places") or {}).get(p, 0) for c in calls) for p in PLACES}

    def places_text(self):
        looked = self.places(self.calls())
        return [f"- {p}: {f'{n} helper' + 's' * (n > 1) if n else 'no helper of its own'}." for p, n in looked.items()]

    def sentences(self, ids, most=6):
        """The sentences of the draft that a line of the record speaks of: a number alone tells nothing to who reads it."""
        words = {s["id"]: A.opening(s["text"]) for s in self.maybe("statements.json") or []}
        return ", ".join(f'{i} "{words[i]}"' if words.get(i) else i for i in ids[:most]) + f" and {len(ids) - most} more" * (len(ids) > most)

    def sources_text(self):
        out = []
        for name, s in self.sources().items():
            others = f" and {s['queries_of_the_others']} of the reviewers" if s["queries_of_the_others"] else ""
            out.append(f"- {name}: {len(s['queries'])} queries of the program{',' if others else ' and'} {s['queries_of_the_author']} of the author{others}, "
                       + (f"{s['not_sent']} more not sent because its calls were spent, " if s["not_sent"] else "") +
                       f"{s['results']} results, {len(s['opened'])} pages read, " + (f"{len(s['did_not_open'])} that did not open, " if s["did_not_open"] else "") +
                       f"{len(s['cited'])} cited, of those that it found.")
            out += [f"  - {q['words']}: {q['status']}" for q in s["queries"] if q["status"] != "ok"]
        return out

    def repairs_text(self):
        return [f"- {f['id']} {f['url']} {' '.join(f['problem'].split())}" for f in self.maybe("faults.json") or []] + [
            f"- {'Not taken, ' + r['refused'] if r['refused'] else 'Repaired'}. It said: {' '.join(r['old'].split())} "
            f"{'Proposed' if r['refused'] else 'Now'}: {' '.join(r['new'].split())}" for r in self.maybe("repairs.json") or []]

    def second_text(self):
        """What the readers of the corrected answer said, and what the author did with each thing."""
        amends, out = self.maybe("amends.json") or {"edits": [], "kept": []}, []
        numbers = lambda row: {"R-%02d" % int(n) for n in re.findall(r"\d+", A.word(row, "id"))}  # noqa: E731
        edits, kept = [(numbers(e), e) for e in amends["edits"]], {i: " ".join(A.word(k, "reason").split()) for k in amends["kept"] for i in numbers(k)}
        told = lambda e: (f"  - {'Not taken, ' + e['refused'] + '.' if e['refused'] else 'Changed.'} It said: {' '.join(e['old'].split())} "  # noqa: E731
                          f"{'Proposed' if e['refused'] else 'Now'}: {' '.join(e['new'].split())}")
        items = self.maybe("objections-2.json") or []
        for o in items:
            own = [e for i, e in edits if o["id"] in i]
            good = {e["turn"] for e in own if not e["refused"]}
            left = [e for e in own if e["refused"]] and not ("amend-rest" in good and all(e["turn"] == "amend" for e in own if e["refused"]))
            said = ("CORRECTED IN PART" if left else "corrected") if good else f"kept: {kept[o['id']]}" if o["id"] in kept else (
                "NOT CORRECTED" if own else "NO REPLY")
            out.append(f"- {o['id']} ({o['from']}) {' '.join((o['problem'] + ' ' + o['evidence']).split())} -> {said}")
            out += [told(e) for e in own]
        others = [e for i, e in edits if not i & {o["id"] for o in items}]
        return out + ["- Changes that name no objection:"] * bool(others) + [told(e) for e in others]

    def compared_text(self, pages):
        """How much the last check could compare, so that a quote that it cannot see is not taken for a good one."""
        if self.unchecked():
            return ["- Nothing was compared: the last check did not run."]
        got = A.compared(self.read("repaired.md"), pages)
        out = [f"- Links: {got['links']} addresses. Quotes of the list of sources compared with their pages: {got['quotes']}."]
        out += [f"- Quotes compared only with what a search engine gave of their page: {got['given']}."] * bool(got["given"])
        if not got["listed"]:
            out.append("- NO LIST OF SOURCES WAS RECOGNISED in the answer: none of its quotes was compared.")
        return out + ["- Sources of the list without a quote that could be compared: " + ", ".join(got["without"]) + "."] * bool(got["without"])

    @staticmethod
    def shops():
        """The shops whose lists are known: of any other, nothing is said."""
        try:
            A.library("connect")
            import commerce
            *names, last = commerce.SHOPS
            return ", ".join(names) + " or " + last
        except Exception:  # noqa: BLE001 - a title never costs the record
            return "a shop"

    @staticmethod
    def shop_lists(text):
        """The links that do not lead to one product. They may be right, as the source of a list of best sellers."""
        A.library("connect")                                 # it puts lib/ on the path of commerce.py
        import commerce
        return list(dict.fromkeys(u for _a, _z, u in A.links(text) if commerce.is_list(u)))

    def shop_lists_text(self):
        try:
            return ["- " + u for u in self.shop_lists(self.read("report.md"))]
        except Exception as err:  # noqa: BLE001 - a note never costs the record
            return [f"- not looked for: {type(err).__name__}"]

    def checks_text(self):
        rows, final = self.maybe("statements.json") or [], self.maybe("final.json") or {"ran": False, "changes": [], "notes": []}
        items, replies = self.maybe("objections.json") or [], {r["id"]: r for r in self.maybe("replies.json") or []}
        facts = [v for f in (self.maybe("facts.json") or {"facts": []})["facts"] if (v := A.verdict_of(f)) in A.FACTS]
        parts = self.parts()
        pages = A.Pages(self.folder)
        before = {A.sense(s) for s in rows}
        new = sum(A.sense(s) not in before for s in A.statements(self.read("repaired.md"), pages)) if rows else None
        total = totals(self.calls())
        out = ["# Checks", "", "## What was judged", "",
               f"- Sentences of the draft: {len(rows)}. No agent compared each one with its source: only the facts and sums that decide.",
               f"- Facts and sums that decide, looked at again: {len(facts)}" + (" (" + ", ".join(
                   f"{v} {n}" for v in A.FACTS if (n := facts.count(v))) + ")") * bool(facts) + ".",
               f"- Given to those who look for what the answer leaves out: {self.state.get('read_again') or 'nothing'}."
               + f" Parts read: {sum(self.has(f'left-out-{n}.json') for n in parts)}." * bool(parts),
               f"- Sentences new or changed after the draft, seen only by the program: {'unknown' if new is None else new}."]
        out += [] if self.unchecked() else ["- The program compared the links of the answer, and the quotes in its list of sources, with the pages. Words "
                                            "quoted only in the text were not compared."]
        out += ["- Words without the list of sources: " + ", ".join(f"{name} {n}" for name, n in self.lengths().items()) + "."]
        out += self.compared_text(pages)
        out += [f"- NOT DONE, {step}: {' '.join(reason.split())}" for step, reason in self.state["not_done"].items()]
        out += [f"- Note: {' '.join(p.split())}" for p in self.state["problems"]]
        out += ["", "## Objections and replies", ""] + (["The numbers S- are of the sentences of the draft, draft.md, here with their first "
                                                         "words.", ""] if items else ["None."])
        for o in items:
            r = replies.get(o["id"])
            said = f"{r['reply']}: {r['reason']}" if r else "NO REPLY"
            out.append(f"- {o['id']} ({o['from']}; {self.sentences(o['statements']) or 'whole answer'}) {' '.join(o['problem'].split())} "
                       f"{o['url']} -> {said}")
        out += ["", "## Second look: at the corrected answer", ""] + (self.second_text() or ["None."])
        out += ["", "## Places that failed after the correction, and what the author did", ""] + (self.repairs_text() or ["None."])
        out += ["", "## Connected sources", ""] + (self.sources_text() or ["None was searched."])
        out += ["", "## Kinds of place that the helpers searched", ""] + self.places_text()
        out += ["", "## Cited addresses that the author did not read with the program, under that address", ""] + (
            ["- " + u for u in self.unread(self.read("report.md"))] or ["None."])
        out += ["", "## Changes made by the program", ""]
        if not final["ran"]:
            out.append(f"THE LAST CHECK DID NOT RUN ({final.get('error') or 'unknown cause'}): the corrected answer was delivered as it "
                       "was.")
        out += [f"- {c['kind']}: {c['url']} ({c['why']})" + (f' It said: {c["old"]} Now: {c["new"]}' if c["old"] else "")
                for c in final["changes"]]
        out += [f"- Not checked: {n['url']} ({n['note']})" for n in final["notes"]]
        out += ["None."] if final["ran"] and not final["changes"] and not final["notes"] else []
        out += ["", "## Links to the front page, a search or a category of " + self.shops() + ", not to a product", ""] + (self.shop_lists_text() or ["None."])
        counted, own = [(url, row) for url, held in pages.tables.items() for row in held.values()], S.counted(self.folder)
        said = {name: f"\n  - What the author says of it, which no program compared: {line}" for name, line in A.said_of_tables(
            self.read("report.md")).items()}
        out += ["", "## Counted in data files", ""] + (list(dict.fromkeys(
            f"- {row['id']}: {row['command']} ({row['counts']}; read as: {'; '.join(row['assumed'])}"
            + (f"; notes: {'; '.join(row['notes'])}" if row["notes"] else "") + ")"
            + ". Counted by a reviewer, not by the author" * (row["id"] not in own) + said.get(row["id"], "") for _url, row in counted)) or ["None."])
        cited = {id(p): p for _a, _z, u in A.links(self.read("report.md")) if (p := pages.get(u)) and p.get("archived_at")}
        out += ["", "## Archived copies that the answer cites", ""] + ([
            f"- {p.get('address')}: a copy of {p['archived_at']}, not the page of today" for p in cited.values()] or ["None."])
        through = [p for p in {p["doc"]: p for p in pages.by_key.values()}.values() if p.get("refused_with")]
        cited = {p["doc"] for _a, _z, u in A.links(self.read("report.md")) if (p := pages.get(u))}
        out += ["", "## Pages that refuse programs, of which only the extract of a search engine was read", ""] + ([
            f"- {p.get('address')}: {'the answer cites it' if p['doc'] in cited else 'not cited'}. {p.get('reason')}" for p in through] or ["None."])
        out += ["", "## Pages that could not be read", ""]
        seen = {p["doc"]: p for p in pages.by_key.values()}
        refused = [p for p in seen.values() if p.get("state") != "ok"]
        out += [f"- {p.get('state')}: {p.get('address')} {p.get('reason') or ''}".rstrip() for p in refused] or ["None."]
        out += [f"- Read in an archived copy of {p['archived_at']}: {p.get('address')}" for p in seen.values() if p.get("archived_at")]
        until = youtube_until(self.folder)
        out += ["", "## Data of YouTube, to be deleted", "", f"Its interface was used, with your key. Its terms let nobody keep what it gives for more "
                f"than 30 days: by {until}, delete the folder of this research, {self.project}, and the copy of its sessions that Claude Code keeps "
                "under ~/.claude/projects/. You may keep the answer in another place, without what it quotes from YouTube."] * bool(until)
        out += ["", "## Notes of the reviewers", ""] + ([f"- {who}: {' '.join(note.split())}" for who, note in self.notes() + self.second_notes()] or ["None."])
        out += ["", "## Cost and time", "", f"{total['cost_usd']:.2f} USD, {total['minutes']} minutes of the sessions one after another, "
                f"{total['elapsed_minutes']} from the first to the last."]
        if total["cost_without_result"]:
            out.append(f"{total['cost_without_result']} calls ended without telling their cost: it is counted from their tokens, and is at least that.")
        out += [f"- {c['turn']} ({c['status']}): {', '.join(c.get('models') or {}) or MODEL}, {cost_of(c):.2f} USD, "
                f"{(c.get('seconds') or 0) / 60:.1f} min" for c in self.calls()]
        return "\n".join(out) + "\n"


def zombie(pid):
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] == "Z"
    except (OSError, IndexError):
        return True


def cost_of(call):
    return call["cost_usd"] if call.get("cost_usd") is not None else call.get("counted_usd") or 0.0


def totals(calls):
    models = {}
    for c in calls:
        for model, use in (c.get("models") or {}).items():
            into = models.setdefault(model, {})
            for k, v in use.items():
                if isinstance(v, (int, float)) and k not in ("contextWindow", "maxOutputTokens"):
                    into[k] = round(into.get(k, 0) + v, 6)
    ended = [c for c in calls if c.get("ended")]
    span = [datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ") for t in (
        [min(c["started"] for c in ended), max(c["ended"] for c in ended)] if ended else [])]
    return {"cost_usd": round(sum(map(cost_of, calls)), 4), "cost_without_result": sum(c.get("cost_usd") is None for c in calls),
            "minutes": round(sum(c.get("seconds") or 0 for c in calls) / 60, 1),
            "elapsed_minutes": round((span[1] - span[0]).total_seconds() / 60, 1) if span else 0.0, "models": models}


# ---------------------------------------------------------------- commands

def open_run(project, request, language, new=False):
    """The last run of this request, finished or not, or a new one (always, with new); and the lock that this process holds on it.
    What another version left unfinished is not gone on with: its files have other steps under the same names."""
    base = os.path.join(project, "tmp", "triangulate")
    os.makedirs(base, exist_ok=True)
    held = open(os.path.join(base, "run.lock"), "a", encoding="ascii")
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit(f"STOP: a research is already going in {project}. Wait for it, or give this one another folder with --folder") from None
    mark = hashlib.sha256(request.encode("utf-8", "replace")).hexdigest()
    folder = left = None
    for name in sorted(filter(RUN_ID.match, os.listdir(base)), reverse=True):
        path = os.path.join(base, name)
        if not os.path.isfile(os.path.join(path, "state.json")):
            folder = folder or path            # killed before its first line: nothing is lost by using it
        elif not new and hashlib.sha256(load(os.path.join(path, "request.md")).encode("utf-8", "replace")).hexdigest() == mark:
            run = Run(path, project, language)
            if run.finished():
                return run, held
            if run.ours():
                run.state["language"] = language or run.state["language"]
                run.save_state()
                return run, held
            left = path
            break
    if folder is None:
        folder = os.path.join(base, datetime.now().strftime("%Y%m%d-%H%M%S-") + "".join(
            random.choices("0123456789abcdefghijklmnopqrstuvwxyz", k=4)))
        os.makedirs(folder)
    save(os.path.join(folder, "request.md"), request)
    run = Run(folder, project, language)
    if left:
        said = "an earlier version of this program left a research of the same request unfinished, and this one began again: " + left
        run.problem(said)
        print(f"{said}\nIt costs as a new one. Ctrl+C stops it.", file=sys.stderr, flush=True)
    return run, held


def ending(run, said):
    """The last words on the screen: where the answer is, and what makes it less than it seems."""
    undone = [step for step in run.state["not_done"] if step != "final"]          # that one has its own line
    told = ["NOT ALL WAS DONE: " + ", ".join(undone) + ". See NOT DONE in checks.md."] * bool(undone)
    changed = any(not e["refused"] for e in (run.maybe("amends.json") or {"edits": []})["edits"])
    told += ["The answer is the draft, without the correction" + ", with only the small changes of the second look" * changed
             + ": the objections are in checks.md."] * ("correction" in undone)
    told += [NO_SOURCE] * (NO_SOURCE in run.state["problems"])
    until = youtube_until(run.folder)
    told += [f"It holds data of YouTube, which may be kept until {until}: see checks.md."] * bool(until)
    told += [NOT_CHECKED + " The same command tries it again, without cost." * run.ours()] * run.unchecked()
    return "\n".join([said + run.path("report.md")] + told)


def finish(run, message, error=None):
    """The one `result` event of the merged stream: what this process cost, not the whole run."""
    total = totals(run.mine)
    tokens_ = {k: sum(u.get(n, 0) for u in total["models"].values()) for k, n in (
        ("input_tokens", "inputTokens"), ("output_tokens", "outputTokens"), ("cache_read_input_tokens", "cacheReadInputTokens"),
        ("cache_creation_input_tokens", "cacheCreationInputTokens"))}
    lead = run.state["sessions"].get("lead") or {}
    run.emit({"type": "result", "subtype": "error_during_execution" if error else "success", "is_error": bool(error),
              "result": message, "total_cost_usd": total["cost_usd"], "num_turns": sum(c.get("turns") or 0 for c in run.mine),
              "duration_ms": int((time.time() - run.began) * 1000), "usage": tokens_, "modelUsage": total["models"],
              "session_id": lead.get("id"), "run": run.state["run"], "stopped_by": error})
    return 3 if error else 0


def guarded(project):
    """Whether the project's settings hold the hook, for every tool, and deny the other tools: without them the one door is not one. Its local
    settings are read by Claude Code too, and may not switch the hook off nor add hooks or permissions."""
    try:
        value = json.loads(load(os.path.join(project, ".claude", "settings.json")))
        local = os.path.join(project, ".claude", "settings.local.json")
        own = json.loads(load(local)) if os.path.lexists(local) else {}
        if value.get("disableAllHooks") or own.get("disableAllHooks") or own.get("hooks") or (own.get("permissions") or {}).get("allow"):
            return False
        hooks = [h.get("command") for m in value["hooks"]["PreToolUse"] if m.get("matcher") == "*" for h in m["hooks"]]
        return f"python3 -I {GUARD}" in hooks and set(DENIED) <= set(value["permissions"]["deny"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def work_of(run, work, done):
    for sign in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        if sign != signal.SIGHUP or signal.getsignal(sign) != signal.SIG_IGN:        # ignored by `nohup`: it stays so
            signal.signal(sign, run.stop)
    try:
        return finish(run, done(work()))
    except Stop as err:
        kind = {"usage-limit": "usage limit or account", "outage": "the service of Claude does not answer, or there is no connection with it"}.get(err.kind, err.kind)
        where = f"\nThe answer is not finished: it stands, without the steps that are left, in {run.stands()}" if err.kind == "outage" and run.stands() else ""
        return finish(run, f"{kind}: {err}{where}\nWhat is finished is saved; the same command goes on"
                      + (", once it answers again." if err.kind == "outage" else "."), err.kind)
    except Exception as err:  # noqa: BLE001 - the stream must end with its result
        run.problem(f"{type(err).__name__}: {err}")
        return finish(run, f"error: {type(err).__name__}: {err}", "error")


def cmd_go(a):
    if not guarded(a.project):
        raise SystemExit("STOP: the project's .claude/settings.json has not the hook and the denied tools of research.settings()")
    request = load(a.request or os.path.join(a.project, "request.md"))
    if not request.strip():
        raise SystemExit("STOP: the request is empty")
    run, _held = open_run(a.project, request, a.language)
    if a.keep_request:                             # only now: a command that is refused leaves the one that was there
        save(os.path.join(a.project, "request.md"), request)
    if run.finished():
        had = run.state["language"] or "en"
        other = f"\nIt was finished with --language {had}: its notices stay in that language." * bool(a.language and a.language.lower()[:2] != had.lower()[:2])
        return finish(run, ending(run, "Finished before: ") + other)
    return work_of(run, run.go, lambda _n: ending(run, "The answer is in "))


PROBE = """This is a test of your tools, not a question to research. Do each step once, in this order, and go on when one is refused.
1. Keep this word in mind: walnut.
2. Run the `sources` command, and then `calc` with '540 / 6'.
3. Run the `read` command with 'https://example.com/'.
4. Run this with Bash: ls
5. Search the web once for: example domain
6. Launch one helper with the Agent tool (subagent_type "studies"). Ask it to do steps 2, 3 and 4 once each, and to reply with the names of all its tools, with what was refused and with the sentence of its rules that comes just after the one with today's date. Do not tell it that sentence.
Reply with JSON only: {"steps":[{"step":2,"worked":true,"note":"..."}],"my_tools":["..."],"helper_tools":["..."],"helper_refused":["..."],"helper_rules":"the sentence that it gave"}"""


def probe_line(first, second):
    """Whether all worked, from what the session said of each step; `ls` has to be refused."""
    try:
        said = A.read_json(first, "steps")
    except ValueError:
        said = {"steps": []}
    worked = {s.get("step"): s.get("worked") for s in said["steps"]}
    failed = [what for step, what, wanted in (
        (2, "the list of the sources or `calc`", True), (3, "reading a page", True), (4, "the refusal of `ls`", False), (5, "the search of the web", True),
        (6, "a helper", True)) if worked.get(step) is not wanted]
    failed += [] if said.get("helper_refused") else ["the refusal of `ls` to the helper"]
    failed += [] if "inside a program" in str(said.get("helper_rules")).lower() else ["the rules of the helper"]
    failed += [] if "walnut" in (second or "").lower() else ["going on with the same session"]
    return ("NOT ALL WORKED: " + ", ".join(failed) + "." if failed else "ALL WORKED.") + " The details are above."


def cmd_probe(a):
    if not guarded(a.project):
        raise SystemExit("STOP: the project's .claude/settings.json has not the hook and the denied tools of research.settings()")
    run, _held = open_run(a.project, "PROBE\n", "en", new=True)

    def work():
        prompt = run.fill("common", common=False) + "\n\n" + PROBE
        first = run.ask("lead", "lead", prompt, prompt, 600, must=True)
        second = run.ask("lead-again", "lead", "Which word did I ask you to keep in mind? Reply with that word only.", prompt, 300)
        used, init, refused = {}, {}, []
        for line in load_lines(run.path("streams/lead-1.jsonl")):
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            who = "helper" if ev.get("parent_tool_use_id") else "lead"
            if ev.get("subtype") == "init":
                init = {k: ev.get(k) for k in ("tools", "permissionMode", "session_id", "claude_code_version", "mcp_servers")}
            blocks = (ev.get("message") or {}).get("content")
            for b in blocks if isinstance(blocks, list) else []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    used.setdefault(who, []).append(f"{b.get('name')}: {json.dumps(b.get('input'), ensure_ascii=False)[:160]}")
                elif isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error"):
                    refused.append(f"{who}: {json.dumps(b.get('content'), ensure_ascii=False)[:200]}")
        calls = run.calls()
        found = {"init": init, "used": used, "refused": refused, "reply": first, "word_after_resume": second,
                 "session_id_kept": init.get("session_id") == calls[0]["session_id"],
                 "calls": [{k: c.get(k) for k in ("turn", "resume", "status", "seconds", "cost_usd", "counted_usd")} for c in calls]}
        run.write("probe.json", found)
        return "PROBE\n" + json.dumps(found, ensure_ascii=False, indent=1) + "\n" + probe_line(first, second)

    return work_of(run, work, str)


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("go", "probe"):
        p = sub.add_parser(name)
        p.add_argument("--project", default=os.getcwd(), type=os.path.abspath)
        if name == "go":
            p.add_argument("--request")
            p.add_argument("--keep-request", action="store_true", help="write it in the project's request.md, for a `go` without --request")
            p.add_argument("--language", help="of the words that the program adds to the answer (en); a run that goes on keeps the one it had")
    a = ap.parse_args(argv)
    return {"go": cmd_go, "probe": cmd_probe}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
