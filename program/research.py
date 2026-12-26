"""A research: one author who researches and writes, and a last check by program. With --review, also two scouts who search
the connected sources, three kinds of checker and a correction.

  python3 -I research.py go    [--project <folder>] [--request <file>] [--language en] [--review [--no-scouts]]     starts, or goes on
  python3 -I research.py probe [--project <folder>]         one short real session: which tools the lead and a helper have

- ../triangulate.py is the command for people: it prepares the project folder and calls main().
- The project's request.md is the request. A run lives in <project>/tmp/triangulate/<YYYYMMDD-HHMMSS-xxxx>/, called R.
- Each agent is a session of `claude -p`. What it is asked is one turn: R/prompts/<turn>-<n>.md is its input,
  R/streams/<turn>-<n>.jsonl its events and R/replies/<turn>.txt its last reply, saved before anything reads it. A turn with
  a saved reply is never asked again, so `go` after a usage limit or a kill does only what is missing.
- Standard output is one stream with the events of every session (their own `result` is renamed `session_result`), and ends
  with one `result` event: the cost and the models of this process, and whether it failed. R/run-report.json has the whole run.
- Simple mode (no option): the author's session is the only one. Its first turn chooses connected sources and gives their
  queries; the program searches them (sweep.py), and the author gets what they gave and researches freely. When the last check would mark something, that session is asked
  once to repair just those places, by small edits that the program applies.
- The mode is chosen when a run starts and holds until its end.
- The scouts search beside the lead and compare their finds with the draft beside the checkers, each at its own pace: a slow one
  delays only the correction, and never by more than LIMITS["scout"] for each of its two turns.
- There is no limit of money. The limits of time are LIMITS; a turn cut by time is asked once for what it has.
"""
import argparse
import fcntl
import hashlib
import json
import os
import random
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import answer as A  # noqa: E402
import sweep as W  # noqa: E402

WEB, GUARD = os.path.join(HERE, "web.py"), os.path.join(HERE, "guard.py")
MODEL = "claude-opus-5-6"
# session: (effort, tools). A packet's session is citations-<n>.
AGENTS = {"lead": ("high", "WebSearch,Bash,Agent"), "gaps": ("medium", "WebSearch,Bash"),
          "citations": ("medium", "WebSearch,Bash"), "refuter": ("high", "WebSearch,Bash"),
          "scout": ("medium", "Bash")}         # without WebSearch they can only use the connected sources of web.py
SCOUTS = (1, 2)
DENIED = ["WebFetch", "Read", "Write", "Edit", "NotebookEdit", "Grep", "Glob", "mcp__*"]
# Seconds. `again`: a reply asked for once more, or what there is when the time is over; `open`: pages in the last check.
# `sweep`: the program's own search of the sources. `scout`, `repair`, `choice`: all the calls of one such turn together; `scout-close`: the part of it kept to ask for what there is.
LIMITS = {"lead": 2700, "checker": 900, "correction": 1200, "again": 600, "open": 600, "scout": 900, "scout-close": 180,
          "repair": 600, "choice": 360, "sweep": 120}
TRIES, PAUSE = 3, 10     # of a session that fails for a technical cause; seconds between them
SEARCHES = "2000"
RUN_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-z]{4}$")
LIMIT_RE = re.compile(r"(hit your [\w\s-]*limit|usage limit|limit reached|rate[- ]limit)[^\n]{0,120}", re.I)
LOST_RE = re.compile(r"no conversation found|session\b[^\n]{0,80}\b(?:not found|does not exist|already in use)", re.I)
# USD for a million tokens: input, output, cache read, cache written for 5 minutes and for 1 hour (list prices, 2026-12).
PRICES = {"claude-opus-5-6": (4.0, 20.0, 0.2, 5.0, 8.0), "claude-sonnet-5-6": (2.0, 10.0, 0.1, 2.5, 4.0),
          "claude-haiku-5-5": (0.1, 0.5, 0.005, 0.125, 0.2)}

INTERRUPTED = "You were interrupted. Go on and finish as asked. Your last reply must be whole: only that reply is read."
NO_SOURCE = "THE ANSWER CITES NO SOURCE, and it may be unfinished: the program had nothing to compare."
NOT_CHECKED = "THE LAST CHECK DID NOT RUN: nobody compared its links and quotes. The same command tries it again, without cost."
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


def fill(name, date, common=True, **values):
    """A prompt with its values, in one pass: what a value holds is never read as a field."""
    text = (load(os.path.join(HERE, "prompts", "common.md")) if common else "") + load(
        os.path.join(HERE, "prompts", name + ".md"))
    values.update(date=date, web=WEB)
    return re.sub(r"\{(" + "|".join(values) + r")\}", lambda m: values[m.group(1)], text).rstrip("\n")


def settings():
    """The permissions and the hook that the project's .claude/settings.json must hold."""
    return {"permissions": {"allow": ["WebSearch", "Agent", f"Bash(python3 -I {WEB} *)"], "deny": list(DENIED)},
            "hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": f"python3 -I {GUARD}"}]}]}}


# ---------------------------------------------------------------- what a session did

def outcome(stream, errors, returncode=None, timed_out=False):
    """What the saved events of one call say: status, text, cost, models. Also read after a kill."""
    result, usage, reached, helpers = None, {}, False, 0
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
        if ev.get("type") == "assistant" and isinstance(msg, dict) and msg.get("model") != "<synthetic>":
            reached = True
            blocks = msg.get("content")
            helpers += sum(isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in ("Agent", "Task")
                           for b in (blocks if isinstance(blocks, list) else []))
            if isinstance(msg.get("usage"), dict):
                usage.setdefault((msg.get("id"), msg.get("model")), []).append(msg["usage"])
    text = (result or {}).get("result")
    text = text if isinstance(text, str) else ""
    bad = result is None or bool(result.get("is_error"))
    said = (text + "\n" + "\n".join(load_lines(errors))).strip()
    alone = len(text) < 300 and not re.search(r"[{|]|\]\(", text) and LIMIT_RE.search(text[:80])   # told as if it were a reply
    if alone or (bad or not text) and LIMIT_RE.search(said):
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
    return {"status": status, "text": text, "message": said[-600:], "reached": reached, "helpers": helpers,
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
    def __init__(self, folder, project, language, review=False, scouts=False):
        self.folder, self.project = folder, project
        self.lock, self.out_lock = threading.RLock(), threading.Lock()
        self.procs, self.stopping, self.mine = set(), False, []      # mine: the calls of this process
        self.began, self.drafted = time.time(), threading.Event()    # drafted: the lead has ended, with a draft or without
        if self.has("state.json"):
            self.state = json.loads(self.read("state.json"))
        else:
            self.state = {"schema": "triangulate-run/1", "run": os.path.basename(folder), "status": "open", "created": now(),
                          "date": datetime.now().strftime("%Y-%m-%d"), "language": language, "mode": "review" if review else "simple",
                          "scouts": scouts, "steps": {}, "sessions": {},
                          "turns": {}, "not_done": {}, "problems": []}
            self.save_state()
        self.review = self.state["mode"] == "review"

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
        rules = settings()["permissions"]
        denied = rules["deny"] + [t for t in ("WebSearch", "Agent") if t not in tools.split(",")]
        return ["claude", "-p", "--model", MODEL, "--effort", effort, "--output-format", "stream-json", "--verbose",
                "--permission-mode", "dontAsk", "--strict-mcp-config", "--setting-sources", "project,local",
                "--disable-slash-commands", "--tools", tools,
                "--allowedTools", ",".join(r for r in rules["allow"] if r.split("(")[0] in tools.split(",")),
                "--disallowedTools", ",".join(denied),
                "--resume" if resume else "--session-id", self.state["sessions"][session]["id"]]

    def environment(self):
        keep = ("CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION", "GIT_CEILING_DIRECTORIES")
        env = {k: v for k, v in os.environ.items() if k in keep or not k.startswith(("ANTHROPIC_", "CLAUDE", "GIT_"))}
        env.setdefault(keep[0], SEARCHES)
        env.setdefault(keep[1], os.path.dirname(os.path.abspath(self.project)))
        # A prompt holds texts of the web: without this, "@/a/file" in one could add that file to it, and no hook would see it.
        return dict(env, DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_FILE_MENTIONS="1", TRIANGULATE_RUN=self.folder)

    def call(self, turn, session, text, resume, seconds):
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
                                 cwd=self.project, env=self.environment())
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
        failures = 0
        while not self.has(saved):
            if data["status"] == "failed":
                return None
            card = self.state["sessions"][session]
            calls = self.calls_of(turn)
            here = [c for c in calls if c["session_id"] == card["id"] and c.get("reached")]
            spent = self.spent(turn)
            over = spent >= 0.98 * limit and any(c.get("reached") for c in calls)
            if over and any(c.get("closing") and c["status"] not in ("usage-limit", "stopped") for c in calls) and not must:
                return self.fail(data, "its time was over")
            if total is not None and spent >= 0.98 * total:
                return self.fail(data, "its time was over")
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
            if resume and (LOST_RE.search(row.get("message") or "") or failures == TRIES - 1 and not row["reached"]):
                self.problem(f"the session of {session} could not be resumed; a new one was opened")
                with self.lock:
                    card.update(id=None, used=False)
            if failures >= TRIES:
                if must:
                    raise Stop("error", f"{turn}: {row.get('message') or status}")
                return self.fail(data, row.get("message") or status)
            time.sleep(PAUSE)
        with self.lock:
            data["status"] = "done"
            self.state["sessions"][session]["used"] = True
            self.save_state()
        return self.read(saved)

    def fail(self, data, reason):
        with self.lock:
            data.update(status="failed", reason=reason[-400:])
            self.save_state()

    def ask_json(self, step, turn, session, prompt, fresh, name, valid, total=None):
        """The JSON of a checker, asked once more when it cannot be read; None when it is recorded as not done. total: see ask;
        here it holds both times."""
        reply = self.ask(turn, session, prompt, fresh, LIMITS["checker"] if total is None else total - LIMITS["scout-close"],
                         total=total)
        for again in (True, False):
            if reply is None:
                fault = self.state["turns"][turn].get("reason") or "no reply"
                break
            try:
                value = A.read_json(reply, name)
                if valid(value):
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
        return fill(name, self.state["date"], **values)

    def web(self):
        os.environ.update(TRIANGULATE_RUN=self.folder)
        import web
        return web

    def choose(self):
        """The author's first turn of the simple mode: the connected sources that can help, and their queries."""
        lines, request = self.web().catalogue(self.folder), self.read("request.md")
        with self.lock:
            self.state["sources_on"] = list(lines)
        prompt = self.fill("sources", common=False, sources="\n".join(lines.values()), request=request)
        value = self.ask_json("choice", "choice", "lead", prompt, prompt, "sources", lambda v: not v["sources"] or W.choices(v, lines),
                              LIMITS["choice"])
        if value:
            self.write("choice.json", W.choices(value, lines))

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

    def lead_prompt(self):
        if self.review:
            return self.fill("lead", request=self.read("request.md"))
        rows = self.maybe("sweep.json")
        try:
            found = W.shown(rows or [], A.key)
        except Exception as err:  # noqa: BLE001
            self.not_done("list of the sweep", f"{type(err).__name__}: {err}")
            rows, found = None, ""
        if rows is None:
            found = "Nothing: that search could not be made. Run `sources` early, choose the ones that fit and search them yourself."
        return self.fill("lead-simple", request=self.read("request.md"), found=found or "Nothing: no source was chosen.")

    def research(self):
        prompt = self.lead_prompt()
        draft = self.ask("lead", "lead", prompt, prompt, LIMITS["lead"], must=True)
        if not A.links(draft):
            second = self.ask("lead-again", "lead", "Your last reply holds no source, and only your last reply is read. If your helpers "
                              "are still working, wait for them. Reply with the whole answer, in the form asked, and nothing else.",
                              prompt, LIMITS["again"])
            draft = second if second and (A.links(second) or len(second) > len(draft)) else draft
        self.write("draft.md", self.still(self.inline(draft)).strip("\r\n"))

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
        value = self.ask_json("gaps-1", "gaps-1", "gaps", prompt, prompt, "points",
                              lambda v: any(A.word(p, "point") for p in v["points"]))
        if value:
            self.write("expected.json", value)

    def scout(self, n):
        """Both turns of a scout, one after the other; between them it waits only for the draft."""
        self.step(f"scout-{n}", f"scout-{n}.json", lambda: self.look(n))
        self.drafted.wait()
        if self.has("draft.md"):
            self.step(f"scout-{n}-draft", f"scout-{n}-draft.json", lambda: self.compare(n))

    def look(self, n):
        prompt = self.fill("scout", field=self.fill(f"scout-{n}", common=False), request=self.read("request.md"))
        value = self.ask_json(f"scout-{n}", f"scout-{n}", f"scout-{n}", prompt, prompt, "finds", lambda v: not v["finds"] or any(
            A.word(f, "point") and A.word(f, "url") for f in v["finds"]), LIMITS["scout"])
        if value:
            self.write(f"scout-{n}.json", value)

    def compare(self, n):
        name = f"scout-{n}-draft"
        if not self.has(f"scout-{n}.json"):      # the finds come before the draft, or the comparison is not blind
            self.not_done(name, "the first turn gave no finds that could be read")
            return
        if not self.json(f"scout-{n}.json")["finds"]:
            self.write(name + ".json", {"new": [], "confirms": []})         # nothing to compare, and nothing to pay
            return
        prompt = self.fill("scout-draft", draft=self.read("draft.md"))
        fresh = prompt + "\n\nYOUR FINDS\n" + self.read(f"scout-{n}.json") + "\nTHE REQUEST\n" + self.read("request.md")
        value = self.ask_json(name, name, f"scout-{n}", prompt, fresh, "new", lambda v: True, LIMITS["scout"])
        if value:
            self.write(name + ".json", value)

    def prepare(self):
        draft, pages = self.read("draft.md"), A.Pages(self.folder)
        rows = A.statements(draft, pages)
        try:
            groups = A.origins(rows, pages)
        except Exception as err:  # noqa: BLE001
            groups = []
            self.not_done("origins", f"{type(err).__name__}: {err}")
        self.write("origins.json", groups)
        for n, text in enumerate(A.packets(rows, draft, pages), 1):
            self.write(f"packet-{n}.md", text + "\n")
        self.write("program-objections.json", A.program_objections(draft, rows, pages, groups))
        self.write("statements.json", rows)              # the last one: it says that the step is done

    def citations(self, n):
        packet = self.read(f"packet-{n}.md")
        prompt = self.fill("citations", packet=packet)
        known = set(re.findall(r"^### (S-\d+)", packet, re.M))
        value = self.ask_json(f"citations-{n}", f"citations-{n}", f"citations-{n}", prompt, prompt, "results", lambda v: any(
            A.word(r, "id") in known and A.word(r, "verdict") in A.VERDICTS for r in v["results"]))
        if value:
            value["results"] = [r for r in value["results"] if A.word(r, "id") in known and A.word(r, "verdict") in A.VERDICTS]
            self.write(f"citations-{n}.json", value)

    def refute(self):
        prompt = self.fill("refuter", request=self.read("request.md"), draft=self.read("draft.md"))
        value = self.ask_json("refuter", "refuter", "refuter", prompt, prompt, "objections", lambda v: True)
        if value:
            self.write("refutation.json", value)

    def find_gaps(self):
        if not self.has("expected.json"):        # the first list comes before the draft, or the comparison is not blind
            self.not_done("gaps-2", "the first list was not made")
            return
        prompt = self.fill("gaps-2", draft=self.read("draft.md"))
        fresh = prompt + "\n\nYOUR LIST\n" + self.read("expected.json") + "\nTHE REQUEST\n" + self.read("request.md")
        value = self.ask_json("gaps-2", "gaps-2", "gaps", prompt, fresh, "gaps", lambda v: True)
        if value:
            self.write("gaps.json", value)

    def packets(self):
        return sorted(int(m.group(1)) for m in map(re.compile(r"^packet-(\d+)\.md$").match, os.listdir(self.folder)) if m)

    def maybe(self, name):
        return self.json(name) if self.has(name) else None

    def gather(self):
        rows, pages = self.maybe("statements.json") or [], A.Pages(self.folder)
        items = self.maybe("program-objections.json") or []
        scouts = [v for n in SCOUTS if (v := self.maybe(f"scout-{n}-draft.json"))]
        for name, given in (("citations", {"citations": [v for n in self.packets() if (v := self.maybe(f"citations-{n}.json"))]}),
                            ("refuter", {"refutation": self.maybe("refutation.json")}), ("gaps", {"gaps": self.maybe("gaps.json")})):
            try:
                items = items + A.checker_objections(rows, pages, known=items, **given)
            except Exception as err:  # noqa: BLE001 - one checker never costs the others
                self.not_done(f"objections of {name}", f"{type(err).__name__}: {err}")
        try:
            items = items + A.scout_objections(rows, pages, scouts)
            self.write("confirms.json", A.confirmations(rows, pages, scouts))
        except Exception as err:  # noqa: BLE001
            self.not_done("finds of the scouts", f"{type(err).__name__}: {err}")
        self.write("objections.json", A.numbered(items))

    def correct(self):
        draft, items = self.read("draft.md"), self.json("objections.json")
        replies, text = {}, draft
        if items:
            shown = A.objections_text(items, self.maybe("statements.json") or [])
            same = A.confirmations_text(self.maybe("confirms.json") or [])
            words = str(A.length(draft))
            prompt = self.fill("correction", objections=shown, information=same, words=words)
            fresh = (self.fill("lead", request=self.read("request.md")) + "\n\nTHE RESEARCH IS DONE. THIS IS YOUR DRAFT\n" + draft
                     + "\n\n" + self.fill("correction", common=False, objections=shown, information=same, words=words))
            reply, fault = self.ask("correction", "lead", prompt, fresh, LIMITS["correction"]), "there was no reply"
            for again in (True, False):
                if reply is not None:
                    new, given = A.split_correction(reply)
                    new = self.inline(new)
                    replies.update({r["id"]: r for r in given})
                    fault = A.correction_fault(new, draft)
                    if not fault:
                        text = new
                        break
                    if again:
                        reply = self.ask("correction-again", "lead", f"Your last reply cannot be used: {fault}. Give it again, whole, in "
                                         f"its two parts: the whole corrected answer, from its first word to the last source, with {words} "
                                         "words at most before the list of sources; then the line "
                                         "=====OBJECTIONS===== and one line for each objection.", fresh, LIMITS["again"])
            if fault:
                replies = {}
                self.not_done("correction", fault)
        self.write("corrected.md", text)
        lost = [o["id"] for o in items if o["id"] not in replies]
        if lost and "correction" not in self.state["not_done"]:
            asked = ("These objections have no reply: " + ", ".join(lost) + '. Do not write the answer again. Reply only with one line for '
                     'each: "O-01 | corrected | what changed" or "O-01 | kept | reason".')
            again = self.ask("correction-replies", "lead", asked, asked + "\n\nOBJECTIONS\n" + A.objections_text(
                [o for o in items if o["id"] in lost], self.maybe("statements.json") or []) + "\n\nTHE ANSWER\n" + text, LIMITS["again"])
            replies.update({r["id"]: r for r in A.read_replies(again or "") if r["id"] in lost})
        self.write("replies.json", [replies[o["id"]] for o in items if o["id"] in replies])

    def find_faults(self):
        draft, lists = self.read("draft.md"), []
        self.note_unread(draft)
        try:
            lists = self.shop_lists(draft)
        except Exception as err:  # noqa: BLE001 - the other faults are looked for all the same
            self.problem(f"links to lists of shops: {type(err).__name__}: {err}")
        self.write("faults.json", A.faults(draft, A.Pages(self.folder), self.opener(), self.state["language"], lists))

    def note_unread(self, text):
        """The cited addresses that are not in the store, written down before the check opens them: afterwards nothing tells them apart."""
        try:
            pages, before = A.Pages(self.folder), self.maybe("unread.json") or []
            self.write("unread.json", list(dict.fromkeys(before + [u for _a, _z, u in A.links(text) if pages.get(u) is None])))
        except Exception as err:  # noqa: BLE001 - a note never costs the check
            self.problem(f"cited addresses that the author did not read: {type(err).__name__}: {err}")

    def repair(self):
        """The simple mode's only other turn, and only when the last check would mark something."""
        draft, found = self.read("draft.md"), self.json("faults.json")
        text = draft
        if found:
            shown = A.faults_text(found)
            fresh = (self.lead_prompt() + "\n\nTHE RESEARCH IS DONE. THIS IS YOUR ANSWER\n" + draft
                     + "\n\n" + self.fill("repair", common=False, faults=shown))
            value = self.ask_json("repair", "repair", "lead", self.fill("repair", faults=shown), fresh, "edits", lambda v: True,
                                  LIMITS["repair"])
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
        self.write("corrected.md", text)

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
        """Steps 5 and 6: report.md first, so that nothing after it can cost the answer."""
        text = self.still(self.read("corrected.md"))
        self.write("corrected.md", text)
        if not self.review:
            self.note_unread(text)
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

    def author_and_checkers(self):
        try:
            self.together([(self.step, "draft", "draft.md", self.research), (self.step, "gaps-1", "expected.json", self.blind_list)])
        finally:
            self.drafted.set()
        self.need_draft()
        self.step("prepare", "statements.json", self.prepare)
        self.together([(self.step, f"citations-{n}", f"citations-{n}.json", lambda n=n: self.citations(n)) for n in self.packets()]
                      + [(self.step, "refuter", "refutation.json", self.refute), (self.step, "gaps-2", "gaps.json", self.find_gaps)])

    def need_draft(self):
        if not self.has("draft.md"):
            with self.lock:
                cause = self.state["not_done"].pop("draft", "unknown cause")      # tried again by the next `go`
                self.save_state()
            raise Stop("error", "there is no draft: " + cause)

    def choose_again(self):
        """A choice of sources that failed, as in an outage, is made by the next `go`, while the author has begun nothing."""
        turns = self.state["turns"]
        if self.has("draft.md") or any(c.get("reached") for c in turns.get("lead", {}).get("calls", [])):
            return
        with self.lock:
            for turn in ("choice", "choice-again"):
                if turns.get(turn, {}).get("status") == "failed":
                    turns[turn].update(status="open", reason="", since=len(turns[turn]["calls"]))
                    self.state["not_done"].pop("choice", None)
            self.save_state()

    def go(self):
        if self.review:
            self.together([(self.author_and_checkers,)] + [(self.scout, n) for n in SCOUTS if self.state.get("scouts")])
            self.step("objections", "objections.json", self.gather, default=[])
            self.step("correction", "replies.json", self.correct, default=[])
        else:
            self.choose_again()
            self.step("choice", "choice.json", self.choose)
            if self.has("choice.json"):
                self.step("sweep", "sweep.json", self.sweep)
            self.step("draft", "draft.md", self.research)
            self.need_draft()
            self.step("faults", "faults.json", self.find_faults, default=[])
            self.step("repair", "corrected.md", self.repair)
        if not self.has("corrected.md"):
            self.write("corrected.md", self.read("draft.md"))
        if self.unchecked() and self.has("final.json"):          # it failed in an earlier `go`
            os.remove(self.path("final.json"))
        with self.lock:
            self.state["not_done"].pop("final", None)
        self.step("final", "final.json", self.check)
        if not self.has("report.md"):
            self.write("report.md", self.read("corrected.md"))
        self.state["status"] = "complete"
        self.deliver()
        self.save_state()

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
        """How far the run went, to compare one with scouts and one without: calls to each connected source, and pages read."""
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
        """Words without the list of sources: the lead was given the draft's as its ceiling. They are told, never enforced."""
        return {name: A.length(self.read(file)) for name, file in (("draft", "draft.md"), ("final", "report.md")) if self.has(file)}

    def sources(self):
        """What became of each connected source: chosen, searched, opened, cited."""
        cited = {A.key(u) for _a, _z, u in A.links(self.read("report.md"))}
        pages = A.Pages(self.folder)
        return W.record(self.maybe("choice.json") or {}, self.maybe("sweep.json") or [], W.found_by(self.folder),
                        lambda url: pages.state(url) == "ok", lambda url: A.key(url) in cited)

    def report(self):
        calls = self.calls()
        return {"schema": "triangulate-run-report/1", "run": self.state["run"], "status": self.state["status"],
                "language": self.state["language"], "mode": "review" if self.review else "simple", "scouts": bool(self.state.get("scouts")), "reach": self.reach(),
                **({} if self.review else {"sources": self.sources(), "sources_on": self.state.get("sources_on") or []}),
                "words": self.lengths(), **totals(calls), "sessions": len({c["session_id"] for c in calls}),
                "helpers": sum(c.get("helpers") or 0 for c in calls), "not_done": self.state["not_done"],
                "problems": self.state["problems"], "calls": [
                    {k: c.get(k) for k in ("turn", "session", "session_id", "resume", "status", "started", "seconds", "turns",
                                           "helpers", "cost_usd", "counted_usd", "models")} for c in calls]}

    def scouts_text(self):
        if not self.state.get("scouts"):
            return ["This run had no scouts."]
        out = []
        for n in SCOUTS:
            first, second = self.maybe(f"scout-{n}.json"), self.maybe(f"scout-{n}-draft.json")
            if first:
                out.append(f"- Scout {n}: {len(first['finds'])} finds, " + (
                    f"{len(second['new'])} new for the draft." if second else "not compared with the draft."))
                out += [f"  - Nothing useful in {A.word(t, 'source')}: {' '.join((A.word(t, 'words') + ' ' + A.word(t, 'result')).split())}"
                        for t in first.get("tried") or [] if isinstance(t, dict)]
        found = self.maybe("confirms.json") or []
        good = [c for c in found if not c["against_it"]]
        looked = any(self.has(f"scout-{n}-draft.json") for n in SCOUTS)
        out += ["", "Said also by another origin, found without knowing the draft:" if good else "No other origin was found that says "
                "the same as the draft." if looked else "The finds of the scouts were not compared with the draft."]
        out += [f"- {', '.join(c['statements'])}: {c['url']} ({' '.join(c['origin'].split())})" for c in good]
        out += [f"- Not counted, {c['against_it']}: {c['url']}" for c in found if c["against_it"]]
        return out

    def sources_text(self):
        out = []
        for name, s in self.sources().items():
            out.append(f"- {name}: {len(s['queries'])} queries of the program and {s['queries_of_the_author']} of the author, "
                       + (f"{s['not_sent']} more not sent because its calls were spent, " if s["not_sent"] else "") +
                       f"{s['results']} results, {len(s['opened'])} pages read, {len(s['cited'])} cited, of those that it found.")
            out += [f"  - {q['words']}: {q['status']}" for q in s["queries"] if q["status"] != "ok"]
        return out

    def repairs_text(self):
        return [f"- {f['id']} {f['url']} {' '.join(f['problem'].split())}" for f in self.maybe("faults.json") or []] + [
            f"- {'Not taken, ' + r['refused'] if r['refused'] else 'Repaired'}. It said: {' '.join(r['old'].split())} "
            f"{'Proposed' if r['refused'] else 'Now'}: {' '.join(r['new'].split())}" for r in self.maybe("repairs.json") or []]

    def compared_text(self, pages):
        """How much the last check could compare, so that a quote that it cannot see is not taken for a good one."""
        if self.unchecked():
            return ["- Nothing was compared: the last check did not run."]
        got = A.compared(self.read("corrected.md"), pages)
        out = [f"- Links: {got['links']} addresses. Quotes of the list of sources compared with their pages: {got['quotes']}."]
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
        results = [r for n in self.packets() for r in (self.maybe(f"citations-{n}.json") or {"results": []})["results"]]
        counts = {v: sum(r["verdict"] == v for r in results) for v in A.VERDICTS}
        judged = len({r["id"] for r in results if r["verdict"] in A.AGAINST_A_SOURCE})
        sent = {s["id"] for s in A.judged(rows)} if self.packets() else set()
        silent, over = len(sent - {r["id"] for r in results}), len(rows) - len(sent) if sent else 0
        pages = A.Pages(self.folder)
        before = {A.plain(s["text"]) for s in rows}
        new = sum(A.plain(s["text"]) not in before for s in A.statements(self.read("corrected.md"), pages)) if rows else None
        total = totals(self.calls())
        out = ["# Checks", "", "## What was judged", ""] + ([
               f"- Sentences of the draft: {len(rows)}. Judged against their sources: {judged}. Not judged against one (none given, none needed or "
               f"not read): {len(rows) - judged}.",
               *[f"- Of these, sent to a checker that gave no verdict: {silent}."] * bool(silent),
               *[f"- Of these, sent to no checker, because they take {len(sent)} at most: {over}."] * bool(over),
               "- Verdicts: " + ", ".join(f"{v} {n}" for v, n in counts.items() if n) + "." if results else "- No verdicts.",
               f"- Sentences new or changed after the correction, seen only by the program: {'unknown' if new is None else new}."]
            if self.review else ["- Simple mode: no other agent read this answer." + (
                "" if self.unchecked() else " The program compared its links, and the quotes in its list of sources, with the pages. Words "
                "quoted only in the text were not compared.")])
        out += ["- Words without the list of sources: " + ", ".join(f"{name} {n}" for name, n in self.lengths().items()) + "."]
        out += self.compared_text(pages)
        out += [f"- NOT DONE, {step}: {' '.join(reason.split())}" for step, reason in self.state["not_done"].items()]
        out += [f"- Note: {' '.join(p.split())}" for p in self.state["problems"]]
        out += ["", "## Objections and replies", ""] if self.review else ["", "## Places that failed, and what the author did", ""] + (
            self.repairs_text() or ["None."])
        for o in items:
            r = replies.get(o["id"])
            said = f"{r['reply']}: {r['reason']}" if r else "NO REPLY"
            out.append(f"- {o['id']} ({o['from']}; {', '.join(o['statements'][:6]) or 'whole answer'}) {' '.join(o['problem'].split())} "
                       f"{o['url']} -> {said}")
        if self.review:
            out += ([] if items else ["None."]) + ["", "## Scouts", ""] + self.scouts_text()
        else:
            out += ["", "## Connected sources", ""] + (self.sources_text() or ["None was searched."])
            out += ["", "## Cited addresses that the author did not read with the program, under that address", ""] + (
                ["- " + u for u in self.maybe("unread.json") or []] or ["None."])
        out += ["", "## Changes made by the program", ""]
        if not final["ran"]:
            out.append(f"THE LAST CHECK DID NOT RUN ({final.get('error') or 'unknown cause'}): the corrected answer was delivered as it "
                       "was.")
        out += [f"- {c['kind']}: {c['url']} ({c['why']})" + (f' It said: {c["old"]} Now: {c["new"]}' if c["old"] else "")
                for c in final["changes"]]
        out += [f"- Not checked: {n['url']} ({n['note']})" for n in final["notes"]]
        out += ["None."] if final["ran"] and not final["changes"] and not final["notes"] else []
        out += ["", "## Links to the front page, a search or a category of " + self.shops() + ", not to a product", ""] + (self.shop_lists_text() or ["None."])
        counted = [(url, row) for url, held in pages.tables.items() for row in held.values()]
        said = {name: f"\n  - What the author says of it, which no program compared: {line}" for name, line in A.said_of_tables(
            self.read("report.md")).items()}
        out += ["", "## Counted in data files", ""] + (list(dict.fromkeys(
            f"- {row['id']}: {row['command']} ({row['counts']}; read as: {'; '.join(row['assumed'])}"
            + (f"; notes: {'; '.join(row['notes'])}" if row["notes"] else "") + ")" + said.get(row["id"], "") for _url, row in counted)) or ["None."])
        cited = {id(p): p for _a, _z, u in A.links(self.read("report.md")) if (p := pages.get(u)) and p.get("archived_at")}
        out += ["", "## Archived copies that the answer cites", ""] + ([
            f"- {p.get('address')}: a copy of {p['archived_at']}, not the page of today" for p in cited.values()] or ["None."])
        out += ["", "## Pages that could not be read", ""]
        seen = {p["doc"]: p for p in pages.by_key.values()}
        refused = [p for p in seen.values() if p.get("state") != "ok"]
        out += [f"- {p.get('state')}: {p.get('address')} {p.get('reason') or ''}".rstrip() for p in refused] or ["None."]
        out += [f"- Read in an archived copy of {p['archived_at']}: {p.get('address')}" for p in seen.values() if p.get("archived_at")]
        notes = [v["notes"] for name in ["expected.json", "refutation.json", "gaps.json"] + [
            f"scout-{n}{turn}.json" for n in SCOUTS for turn in ("", "-draft")] + [
            f"citations-{n}.json" for n in self.packets()] if isinstance(v := self.maybe(name), dict) and A.word(v, "notes")]
        if self.review:
            out += ["", "## Notes of the checkers", ""] + ([f"- {' '.join(n.split())}" for n in notes] or ["None."])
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

def open_run(project, request, language, review=False, scouts=False, new=False):
    """The last run of this request, finished or not, or a new one (always, with new); and the lock that this process holds on it."""
    base = os.path.join(project, "tmp", "triangulate")
    os.makedirs(base, exist_ok=True)
    held = open(os.path.join(base, "run.lock"), "a", encoding="ascii")
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("STOP: a run of this project is already going") from None
    mark = hashlib.sha256(request.encode("utf-8", "replace")).hexdigest()
    folder = None
    for name in sorted(filter(RUN_ID.match, os.listdir(base)), reverse=True):
        path = os.path.join(base, name)
        if not os.path.isfile(os.path.join(path, "state.json")):
            folder = folder or path            # killed before its first line: nothing is lost by using it
        elif not new and hashlib.sha256(load(os.path.join(path, "request.md")).encode("utf-8", "replace")).hexdigest() == mark:
            run = Run(path, project, language)
            if review and not run.review:
                raise SystemExit("STOP: the run of this request was begun in the simple mode; one with the review needs another folder (--folder)")
            if review and not scouts and run.state.get("scouts"):
                raise SystemExit("STOP: the run of this request was begun with scouts; one without them needs another folder (--folder)")
            return run, held                   # what was chosen at its start holds until its end
    if folder is None:
        folder = os.path.join(base, datetime.now().strftime("%Y%m%d-%H%M%S-") + "".join(
            random.choices("0123456789abcdefghijklmnopqrstuvwxyz", k=4)))
        os.makedirs(folder)
    save(os.path.join(folder, "request.md"), request)
    return Run(folder, project, language, review, scouts), held


def ending(run, said):
    """The last words on the screen: where the answer is, and what makes it less than it seems."""
    undone = [step for step in run.state["not_done"] if step != "final"]          # that one has its own line
    told = ["NOT ALL WAS DONE: " + ", ".join(undone) + ". See NOT DONE in checks.md."] * bool(undone)
    told += ["The answer is the draft, without the correction: the objections are in checks.md."] * ("correction" in undone)
    told += [NO_SOURCE] * (NO_SOURCE in run.state["problems"]) + [NOT_CHECKED] * run.unchecked()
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
        kind = "usage limit" if err.kind == "usage-limit" else err.kind
        return finish(run, f"{kind}: {err}\nWhat is finished is saved; the same command goes on.", err.kind)
    except Exception as err:  # noqa: BLE001 - the stream must end with its result
        run.problem(f"{type(err).__name__}: {err}")
        return finish(run, f"error: {type(err).__name__}: {err}", "error")


def cmd_go(a):
    if not guarded(a.project):
        raise SystemExit("STOP: the project's .claude/settings.json has not the hook and the denied tools of research.settings()")
    request = load(a.request or os.path.join(a.project, "request.md"))
    if not request.strip():
        raise SystemExit("STOP: the request is empty")
    run, _held = open_run(a.project, request, a.language, a.review, a.review and not a.no_scouts)
    if a.keep_request:                             # only now: a command that is refused leaves the one that was there
        save(os.path.join(a.project, "request.md"), request)
    if run.state["status"] == "complete" and run.has("report.md") and run.has("run-report.json") and not run.unchecked():
        return finish(run, ending(run, "Finished before: "))
    return work_of(run, run.go, lambda _n: ending(run, "The answer is in "))


PROBE = """This is a test of your tools, not a question to research. Do each step once, in this order, and go on when one is refused.
1. Keep this word in mind: walnut.
2. Run the `sources` command.
3. Run the `read` command with 'https://example.com/'.
4. Run this with Bash: ls
5. Search the web once for: example domain
6. Launch one helper with the Agent tool. Copy the paragraphs above into its prompt and ask it to do steps 2, 3 and 4 once each, and to reply with the names of all its tools and with what was refused.
Reply with JSON only: {"steps":[{"step":2,"worked":true,"note":"..."}],"my_tools":["..."],"helper_tools":["..."],"helper_refused":["..."]}"""


def probe_line(first, second):
    """Whether all worked, from what the session said of each step; `ls` has to be refused."""
    try:
        said = A.read_json(first, "steps")
    except ValueError:
        said = {"steps": []}
    worked = {s.get("step"): s.get("worked") for s in said["steps"]}
    failed = [what for step, what, wanted in (
        (2, "the list of the sources", True), (3, "reading a page", True), (4, "the refusal of `ls`", False), (5, "the search of the web", True),
        (6, "a helper", True)) if worked.get(step) is not wanted]
    failed += [] if said.get("helper_refused") else ["the refusal of `ls` to the helper"]
    failed += [] if "walnut" in (second or "").lower() else ["going on with the same session"]
    return ("NOT ALL WORKED: " + ", ".join(failed) + "." if failed else "ALL WORKED.") + " The details are above."


def cmd_probe(a):
    if not guarded(a.project):
        raise SystemExit("STOP: the project's .claude/settings.json has not the hook and the denied tools of research.settings()")
    run, _held = open_run(a.project, "PROBE\n", "en", new=True)

    def work():
        prompt = fill("common", run.state["date"], common=False) + "\n\n" + PROBE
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
            p.add_argument("--language", default="en")
            p.add_argument("--review", action="store_true", help="with scouts, checkers and a correction")
            p.add_argument("--no-scouts", action="store_true", help="the review without the two scouts")
    a = ap.parse_args(argv)
    if a.cmd == "go" and a.no_scouts and not a.review:
        ap.error("--no-scouts goes with --review")
    return {"go": cmd_go, "probe": cmd_probe}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
