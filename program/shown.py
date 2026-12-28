"""What each session of a run was shown, and the parts in which reviewers read again all that the author had before them.

- R/shown.jsonl is written by web.py, a line each time that a session gets text: {"by", "doc", "parts": [[from, to], ...]} for the parts of a
  page, and {"by", "asked", "text"} for what a search of a connected source or an operation on a table gave. "by" is the session, and that of
  the author includes its helpers; "agent" tells them apart, when it is known. What the web search and the helpers told is taken from the events of the author's sessions.
- Why: an author often has a fact before them, and the answer neither uses it nor says that it goes against. No other agent sees what they saw.
  Here it is put together, the most useful first: the pages that the answer cites, the other pages, the results of tables, the reports of the
  helpers, and last what was only seen in a search. It is cut into parts that one reading can hold; what does not fit is told.
"""
import json
import os
import re
from collections import Counter

LOG, AUTHOR = "shown.jsonl", "lead"           # AUTHOR: the session of the author and its helpers
SUMS = "sums.jsonl"                           # what each sum of `calc` gave, for answer.loose_figures
ASKERS = "askers.jsonl"                       # who asked for each page, written by guard.py
MENU = 8                                      # so many lines in a row, without a figure, that another page of the site gave too
AGAIN = 200                                   # characters of a passage given before: fewer are given again
PART, MOST, PARTS = 240_000, 600_000, 6      # characters of a part, those of a part when there is a lot, and how many parts
NOTE, FOOT, STARS, NOTES = 400, 4_000, 8, 4   # characters of a note, how far its page's foot may be, more stars than these are a list, fewer numbers are no notes
STAR_MARK = re.compile(r"(?:(?<=[\w)%.,\"”])|(?<=[\d)%] ))(\*{1,3})(?![\w*])")
STAR_NOTE = re.compile(r"^[ \t]*(\*{1,3})[ \t]?(?=[^\s*])(.{12,})$", re.M)
NUMBER_MARK = re.compile(r"(?<=[^\W\d_)”\"%.])[ \t]?(?<!\b[a-z] )(?<!\b[a-záéíóú]{2} )(?<!\band )" + "".join(r"(?<!\b[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{%d}[ \t])" % n for n in range(2, 8))
                         + r"([1-9]\d{0,2})(?=[,.;:)](?!\d)|[ \t]*$)", re.M)      # not "la Ruta 5", "de 5" or "Table 5"
NUMBER_NOTE = re.compile(r"^[ \t]*([1-9]\d{0,2})[ \t]*(?:\n[ \t]*|[ \t]+)((?=[A-ZÁÉÍÓÚÑ¿“\"])[^\n]{25,})$", re.M)
JOIN = 200                                   # two pieces of a page nearer than this are given as one
SPLIT = 20_000                               # a text is cut in two only when this much of it fits in the part that is being filled


def rows(run, log=LOG):
    """The lines of a log; one cut by the end of a process is left out."""
    out = []
    if os.path.isfile(os.path.join(run, log)):
        with open(os.path.join(run, log), encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    out.append(row)
    return out


def merged(parts, join=0):
    """The pieces [from, to] in order, those that touch made one."""
    out = []
    for start, end in sorted((a, b) for a, b in parts if b > a):
        if out and start <= out[-1][1] + join:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def asker(run, by, argv):
    """The agent of a session that asks for a page with these words, or None when it is not known or two of them asked for the same."""
    found = {row.get("agent") for row in rows(run, ASKERS) if row.get("by") == by and row.get("argv") == list(argv)}
    return found.pop() if len(found) == 1 else None


def site(address):
    return re.sub(r"^https?://(?:www\.)?([^/?#:]+).*", r"\1", str(address or ""), flags=re.I | re.S).lower()


def runs(text):
    """Every run of MENU lines that follow one another in a text, empty lines apart. Of a sheet of data each line may stand in another page
    ("Yes", "No"), and only its order tells that it is another sheet."""
    lines = [line for line in (" ".join(line.split()) for line in text.split("\n")) if line]
    return {tuple(lines[n:n + MENU]) for n in range(len(lines) - MENU + 1)}


def without_menus(text, known):
    """The text without the long runs of lines that another page of the site gave too, in the same order. known: the runs() of those pages.
    A short run may be "Out of stock" or "Without tax", and a figure may be a price: those stay."""
    lines, out, run = text.split("\n"), [], []
    plain = [(n, words) for n, words in ((n, " ".join(line.split())) for n, line in enumerate(lines)) if words]
    old = {n for k in range(len(plain) - MENU + 1) if tuple(words for _n, words in plain[k:k + MENU]) in known for n, _words in plain[k:k + MENU]}

    def close():
        full = [n for n, line in enumerate(run) if line.strip()]
        if len(full) >= MENU:
            out.extend(run[:full[0]] + ["[%d lines left out: another page of this site gave the same ones, in the same order]" % len(full)]
                       + run[full[-1] + 1:])
        else:
            out.extend(run)
        run.clear()

    for n, line in enumerate(lines):
        if line.strip() and (n not in old or re.search(r"\d", line)):
            close()
            out.append(line)
        else:
            run.append(line)
    close()
    return "\n".join(out)


def footnotes(text, start, end):
    """[(from, to, mark)] of the notes that a passage has a mark for and that stand outside it: "4.500 *", or "2 kW 11," in a PDF, whose note
    is at the foot of its page. A price without tax is told there. A number is a mark only when a note with that number comes soon after and
    the text has several such notes, whose numbers go up: a quantity must not bring a line that is not its own."""
    passage, out = text[start:end], []
    stars = [m for m in STAR_NOTE.finditer(text) if "*" not in m[2]]
    if len(stars) <= STARS:
        for mark in dict.fromkeys(m[1] for m in STAR_MARK.finditer(passage)):
            at = next((m for m in stars if m[1] == mark and m.start() >= end), None)
            if at and not any(m[1] == mark and start <= m.start() < end for m in stars):
                out.append((at.start(), min(at.end(), at.start() + NOTE), mark))
    marks = {m[1]: start + m.start() for m in NUMBER_MARK.finditer(passage)}
    if marks:
        placed, lines = [(m[1], m.start()) for m in NUMBER_MARK.finditer(text)], list(NUMBER_NOTE.finditer(text))
        often = Counter(m[1] for m in lines)                                               # a court numbers the lines of each page
        notes = [m for m in lines if often[m[1]] < 4 and text.count(m[2]) < 3              # a line that comes back is the head of the page
                 and any(n == m[1] and m.start() - FOOT <= at < m.start() for n, at in placed)]
        numbers, last = 0, 0
        for m in notes:                        # in a text with notes their numbers go up from its beginning to its end
            numbers, last = (numbers + 1, int(m[1])) if int(m[1]) > last else (numbers, last)
        for mark, place in marks.items():
            at = next((m for m in notes if m[1] == mark and place < m.start() <= place + FOOT), None)
            if at and at.start() >= end and numbers >= NOTES:
                out.append((at.start(), min(at.end(), at.start() + NOTE), mark))
    return sorted(set(out))


def missing(start, end, had):
    """[(from, to, whether it was given before)] of a passage. What was given before is cut out when it is long enough to matter."""
    given = [(max(start, a), min(end, b)) for a, b in merged(had) if min(end, b) - max(start, a) >= AGAIN]
    out, at = [], start
    for a, b in given:
        out += [(at, a, False)] if a > at else []
        out.append((a, b, True))
        at = b
    return out + ([(at, end, False)] if end > at else [])


def percent(run, by, doc, size):
    """How much of a page a session has been given so far."""
    seen = merged([part for row in rows(run) if row.get("by") == by and row.get("doc") == doc for part in row.get("parts") or []])
    return 100 * sum(end - start for start, end in seen) // size if size else 100         # 100 only when it is all of it


def unread(run, pages, urls, key, by=AUTHOR):
    """Those of the addresses that a session was not given, neither as a page nor as a file of data. key: answer.key."""
    had = set()
    for row in rows(run):
        if row.get("by") == by:
            page, asked = pages.by_doc.get(row.get("doc")) or {}, str(row.get("asked") or "")
            found = [page]
            for address in re.findall(r"https?://\S+", asked) if asked.startswith("table") else []:
                found += [{"address": address}, pages.get(address) or {}]           # the file may be cited by the address where it ended
            had.update(key(address) for of in found for address in (of.get("address"), of.get("final_address")) if address)
    return [url for url in dict.fromkeys(urls) if key(url) not in had]


def counted(run, by=AUTHOR):
    """The numbers (T-...) of the operations on tables whose results a session was given."""
    return {name for row in rows(run) if row.get("by") == by and str(row.get("asked") or "").startswith("table")
            for name in re.findall(r"\bT-[0-9a-f]{8}\b", str(row.get("text") or ""))}


def events(paths):
    """[(tool, input, text, whether a helper asked)] of the web searches and the helpers' reports in the events of some calls. A helper
    works in the background, as a rule: its result says only that it was launched, and its report comes later, as an event of the system."""
    out, asked, helpers = [], {}, ("Agent", "Task")
    for path in paths:
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"tool_' not in line:
                    continue
                try:
                    event = json.loads(line)
                    if event.get("subtype") == "task_notification":
                        name, given, helper = asked.get(event.get("tool_use_id"), (None, {}, False))
                        text = event.get("summary")
                        if name in helpers and event.get("summary_is_report") and isinstance(text, str) and text.strip():
                            out.append((name, given, text.strip(), helper))
                        continue
                    blocks = event["message"]["content"]
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                for block in blocks if isinstance(blocks, list) else []:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "tool_use":
                        asked[block.get("id")] = (block.get("name"), block.get("input") or {}, bool(event.get("parent_tool_use_id")))
                    elif block.get("type") == "tool_result" and not block.get("is_error"):
                        name, given, helper = asked.get(block.get("tool_use_id"), (None, {}, False))
                        body = block.get("content")
                        text = body if isinstance(body, str) else "\n".join(
                            part["text"] for part in body if isinstance(part, dict) and isinstance(part.get("text"), str)) if isinstance(body, list) else ""
                        if text.strip() and (name == "WebSearch" or name in helpers and not text.startswith("Async agent launched")):
                            out.append((name, given, text.strip(), helper))
    return out


def page_text(page, parts, cited):
    """A page as the author had it: what it is, and only the pieces that were shown."""
    text = page["text"]
    seen = merged([[max(0, a), min(len(text), b)] for a, b in parts], JOIN)
    size = sum(b - a for a, b in seen)
    head = ["=== PAGE " + str(page.get("address") or ""), "title: %s | date: %s | %s | shown to the author: %d%% of its %d characters" % (
        page.get("title") or "-", page.get("published") or "not stated", "THE ANSWER CITES IT" if cited else "the answer does not cite it",
        100 * size // len(text) if text else 100, len(text))]
    if page.get("final_address") and page["final_address"] != page.get("address"):
        head.append("ended at: " + page["final_address"])
    if page.get("archived_at"):
        head.append("a copy of %s, not the page of today" % page["archived_at"])
    if page.get("refused_with"):
        head.append("NOT THE PAGE, which refuses programs: only the extracts of it that a search engine gave")
    return "\n".join(head + ["[from %d]\n%s" % (a, text[a:b].strip("\n")) for a, b in seen])


def texts(run, pages, cited, streams, sweep="", by=AUTHOR):
    """All that a session had before it, the most useful first, as (what it is, text). pages: answer.Pages; cited: the pages that the answer
    links to, in its order; streams: the files with the events of the session; sweep: the list of the program's own search."""
    held, order, others = {}, [], []
    by_doc = pages.by_doc
    for row in rows(run):
        if row.get("by") != by:
            continue
        if row.get("doc") in by_doc:
            if row["doc"] not in held:
                order.append(row["doc"])
            held.setdefault(row["doc"], []).extend(part for part in row.get("parts") or [] if isinstance(part, list) and len(part) == 2)
        elif isinstance(row.get("text"), str):
            others.append((str(row.get("asked") or ""), row["text"]))

    def place(doc):
        """Where the answer cites a page, or None. One read by two addresses is two documents, and only one of them answers to both."""
        same = {doc, *(pages.get(a)["doc"] for a in (by_doc[doc].get("address"), by_doc[doc].get("final_address")) if a and pages.get(a))}
        return next((n for n, page in enumerate(cited) if page["doc"] in same), None)

    first = sorted((doc for doc in order if place(doc) is not None), key=place)
    out = [("page", page_text(by_doc[doc], held[doc], doc in first)) for doc in dict.fromkeys(first + order)]
    out += [("table", "=== COUNTED IN A DATA FILE, %s\n%s" % (asked, text)) for asked, text in others if asked.startswith("table")]
    told = events(streams)
    out += [("report", "=== REPORT OF A HELPER\n" + text) for name, _given, text, helper in told if name != "WebSearch" and not helper]
    seen = "seen only in a search, not opened there"
    out += [("search", "=== RESULTS OF %s (%s)\n%s" % (asked, seen, text)) for asked, text in others if not asked.startswith("table")]
    out += [("search", "=== RESULTS OF THE PROGRAM'S OWN SEARCH (%s)\n%s" % (seen, sweep))] if sweep.strip() else []
    out += [("search", "=== RESULTS OF A SEARCH OF THE WEB%s (%s)\n%s" % (" BY A HELPER" if helper else "", seen, text))
            for name, _given, text, helper in sorted(told, key=lambda row: row[3]) if name == "WebSearch"]
    return list(dict.fromkeys(out))


def packed(found):
    """(the parts to read, what did not fit) of the texts, in their order. A long text goes on in the next part, under its own head. What two
    pages of a site have in common is given once in each part, because no reader sees the part of another."""
    total = sum(len(text) for _kind, text in found)
    size = min(MOST, max(PART, total // PARTS + 1))
    parts, room, left, known = [], 0, [], {}
    for kind, text in found:
        head, whole = text.split("\n", 1)[0], text
        if kind == "page":
            shorter = without_menus(text, known.get(site(head.removeprefix("=== PAGE ")), ()))
            text = shorter if len(shorter) <= room else text                   # it stays in the part where the other page is
        while text:
            if room < min(len(text), SPLIT):
                if len(parts) == PARTS:
                    left.append((kind, len(text), head))
                    break
                parts.append([])
                room, known = size, {}
            if len(text) <= room:
                parts[-1].append(text)
                room -= len(text)
                if kind == "page" and text.startswith(head + "\n"):
                    known.setdefault(site(head.removeprefix("=== PAGE ")), set()).update(runs(whole))
                break
            at = text.rfind("\n", len(head) + 1, room)
            at = at if at > room // 2 else room
            parts[-1].append(text[:at])
            text, room = head + " (it goes on)\n" + text[at:].lstrip("\n"), 0
    return ["\n\n".join(part) for part in parts], left


def told(found, parts, left):
    """One line for checks.md: how much was given to be read again, and what was left out for lack of room; empty when there was nothing."""
    if not found:
        return ""
    names = {"page": "pages", "table": "results of tables", "report": "reports of helpers", "search": "lists of results"}
    counts = {}
    for kind, _text in found:
        counts[kind] = counts.get(kind, 0) + 1
    line = "%d characters in %s, in %d parts" % (sum(len(text) for _kind, text in found), ", ".join(
        "%d %s" % (n, names[kind]) for kind, n in counts.items()), len(parts))
    return line + (". Not given, for lack of room: %d characters of %d of them" % (sum(size for _k, size, _h in left), len(left)) if left else "")
