"""The answer as text: its statements, links and quotes, the objections and the final check.

Nothing here writes a file, asks a model or opens a page by itself. The final check returns a list of small changes, each
in the place of one quote or just after one link, and whatever goes wrong inside it gives back the text it received.
"""
import bisect
import difflib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
PASSAGE_CHARS = 700
FACTS = ("holds", "incomplete", "old", "unproved", "wrong")      # what is said of each fact that decides
SERIOUS = "Serious. "

# How an author may have said already that a page was read through a search engine, besides the words of NOTICES.
NAMED = re.compile(r"(?i:keenable|motor de búsqueda)|(?i:through|via|vía|través de|através d[eo]|à travers) Parallel\b")
# The only words that this program can add to an answer.
NOTICES = {
    "en": ("(quote withdrawn: not on the page)", "(I could not open this page)",
           "(quote withdrawn: not in what a search engine gave of the page)", "(read through a search engine, not on the page)", "(via a search engine)",
           "search engine"),
    "es": ("(cita retirada: no está en la página)", "(no pude abrir esta página)",
           "(cita retirada: no está en lo que un buscador dio de la página)", "(leído a través de un buscador, no en la página)", "(vía buscador)", "buscador"),
    "pt": ("(citação retirada: não está na página)", "(não consegui abrir esta página)",
           "(citação retirada: não está no que um buscador deu da página)", "(lido através de um buscador, não na página)", "(via buscador)", "buscador"),
    "fr": ("(citation retirée : absente de la page)", "(je n'ai pas pu ouvrir cette page)",
           "(citation retirée : absente de ce qu'un moteur de recherche a donné de la page)",
           "(lu à travers un moteur de recherche, pas sur la page)", "(via un moteur de recherche)", "moteur de recherche"),
}


def library(name):
    """A module of lib/, imported at its first use."""
    folder = os.path.join(HERE, "lib")
    if folder not in sys.path:
        sys.path.append(folder)
    return __import__(name)


def constants(group):
    with open(os.path.join(HERE, "data", "mode-constants.json"), encoding="utf-8") as fh:
        found = [json.load(fh)]
    while found:                     # wherever the group stands in the file
        value = found.pop()
        if isinstance(value.get(group), dict):
            return value[group]
        found += [v for v in value.values() if isinstance(v, dict)]
    raise KeyError(group)


# ---------------------------------------------------------------- reading the text

LINK = re.compile(r"(?<!!)\[((?:[^\[\]\n]|\[[^\[\]\n]*\]){0,400})\]\(\s*<?"
                  r"(https?://[^\s()<>]*(?:\([^\s()<>]*\)[^\s()<>]*)*)>?(?:[ \t]+\"[^\"\n]*\")?\s*\)", re.I)
LEAD = re.compile(r"\((?:" + LINK.pattern + r"[,;\s]*)+\)[.\s]*", re.I)
BARE = re.compile(r"https?://[^\s<>\]\"'|`]+", re.I)
HEADING = re.compile(r"^ {0,3}(?:(#{1,6})\s+(.+?)\s*#*|\*\*([^*]{2,80})\*\*:?)\s*$")
BULLET = re.compile(r"^\s*(?:>\s*)*(?:[-*•+]\s+|\d{1,3}[.)]\s+)?")
SHORT = re.compile(r"\b(?:short answer|in short|in brief|summary|respuesta (?:corta|breve)|en pocas palabras|en breve|"
                   r"resumen|s[ií]ntesis|resposta curta|resumo|r[ée]ponse courte|r[ée]sum[ée])\b", re.I)
SOURCES = re.compile(r"^\W*(?:\d+[.)]\s*)?(?:(?:lista|listado|list|full list|liste) (?:de |of |des )(?:las |the )?)?"
                     r"(?:fuentes|sources|referencias|references|bibliograf[ií]a|bibliography|fontes|refer[êe]ncias|"
                     r"r[ée]f[ée]rences|bibliographie)\b", re.I)
OPEN, CLOSE = "\"“«„「", "\"”»“」"
TWO_QUOTES = re.compile(r"[\"”»」]\s*(?:[;,/|·…]|\.{3}|\[(?:…|\.{3})\]|\b(?:y|e|and|et)\b|\s)*\s*[\"“«„「](?=\S)")
OUR_FAULTS = ("program-error", "host-busy")      # reasons of web.py that say nothing of the page
FOLDED = "it stands only in a folded part of the page"
NOT_GIVEN = "not in what a search engine gave of the page"
TABLE = re.compile(r"\bT-[0-9a-f]{8}\b")          # what an operation of `table` gave, R/tables/results/
DEFINITION = re.compile(r"^ {0,3}\[([^\[\]\n]+)\]:[ \t]*<?(https?://[^\s<>]+)>?[^\n]*(?:\n|\Z)", re.M)
REFERENCE = re.compile(r"\[([^\[\]\n]+)\]\[([^\[\]\n]*)\]")
QUOTE_MIN = 12           # characters; a shorter one is a word between quotation marks, not a quote
BRIEF = "it has less than 60% of the draft's words"


def clean_url(url):
    url = url.rstrip(".,;:!?*_")
    while url.endswith(")") and url.count(")") > url.count("("):
        url = url[:-1].rstrip(".,;:!?*_")
    return url


def links(text):
    """[(start, end, address)] of every link, also those written without a name, in order."""
    found = [(m.start(), m.end(), m.group(2)) for m in LINK.finditer(text)]
    masked = LINK.sub(lambda m: " " * len(m.group(0)), text)
    for m in BARE.finditer(masked):
        url = clean_url(m.group(0))
        end = m.start() + len(url)
        if m.start() and text[m.start() - 1] == "<" and text[end:end + 1] == ">":
            end += 1
        found.append((m.start(), end, url))
    return sorted(found)


def listed_links(line):
    """links() of a line of the list of sources, without the bare addresses that are words of the quote with which it begins."""
    mark, found = BULLET.match(line).end(), links(line)
    if not line[mark:] or line[mark] not in OPEN:
        return found
    close = next((i for i in range(mark + 1, len(line)) if line[i] in CLOSE), len(line))
    return [(a, z, url) for a, z, url in found if a > close or line[a] == "["]


def lines_of(text):
    """[(start, line without its break)]."""
    out, at = [], 0
    for line in text.split("\n"):
        out.append((at, line))
        at += len(line) + 1
    return out


def heading(line):
    """(level, words) or None; a whole line in bold is a heading of the lowest level."""
    m = HEADING.match(line)
    return m and ((len(m.group(1)), m.group(2)) if m.group(1) else (7, m.group(3)))


def section(lines, first):
    """The numbers of the lines from a heading to the next one of its level or a higher one."""
    level, end = (heading(lines[first][1]) or (7, ""))[0], first + 1
    while end < len(lines) and not ((heading(lines[end][1]) or (8, ""))[0] <= level):
        end += 1
    return range(first, end)


def is_entry(line):
    """A line of the list of sources that opens one: a bullet or number and then its link."""
    rest = line[BULLET.match(line).end():].lstrip("*_ ")
    return bool(LINK.match(rest) or BARE.match(rest.lstrip("<")))


def opens_entry(line):
    """The same under the heading of the list, where a bullet or number may put a name before the link: "- Study A: [A](address)"."""
    mark = BULLET.match(line).end()
    return is_entry(line) or bool(mark and not line[0].isspace() and line[mark:mark + 1] not in OPEN and links(line[mark:]))


def short_lines(lines):
    for i, (_at, line) in enumerate(lines):
        if heading(line) and SHORT.search(heading(line)[1]):
            return set(section(lines, i))
    return set()


def source_lines(lines):
    """The lines of the list of sources: under the last heading that names it, or the entries that end the text."""
    for i in range(len(lines) - 1, -1, -1):
        line = lines[i][1]
        named = heading(line)[1] if heading(line) else line.strip(" *_") if line.rstrip(" *_").endswith(":") else ""
        if len(named) < 80 and SOURCES.match(named):
            got = section(lines, i)
            if any(opens_entry(lines[j][1]) or "|" in lines[j][1] and links(lines[j][1]) for j in got):
                return set(got)
    first, entries = len(lines), 0
    for i in range(len(lines) - 1, -1, -1):
        line = lines[i][1]
        if is_entry(line) and BULLET.match(line).end():
            first, entries = i, entries + 1
        elif line.strip() and not re.match(r"^\s+(?:[-*•>]\s*)?[" + OPEN + "]", line) and not TABLE.search(line):
            break
    return set(range(first, len(lines))) if entries > 1 else set()


def quotes_in(line, start=0):
    """[(start, end)] of what stands between quotation marks, marks included: from the first one to the last one of the
    line, parted where one quote closes and another opens. A mark inside a quote does not end it."""
    first = next((i for i in range(start, len(line)) if line[i] in OPEN), None)
    last = next((i for i in range(len(line) - 1, -1, -1) if line[i] in CLOSE), None)
    if first is None or last is None or last <= first:
        return []
    out = []
    for m in TWO_QUOTES.finditer(line, first + 1, last + 1):
        if m.end() - 1 < last:
            out.append((first, m.start() + 1))
            first = m.end() - 1
    return out + [(first, last + 1)]


REMARK = re.compile(rf"([^{OPEN}{CLOSE}]{{{QUOTE_MIN},}})[{CLOSE}](?=[\s,;:(.])[^{OPEN}{CLOSE}]*[{OPEN}]\s*\S+(?:\s+\S+){{0,3}}\s*")


def before_remark(quote):
    """The first quote alone, when what follows it on its line is a remark with at most four words between quotation marks; else None."""
    m = REMARK.fullmatch(quote)
    return m and m.group(1)


def source_quotes(text):
    """[{start, end, url, quote, tables}] of the list of sources; start and end hold the quotation marks too. tables: the
    results of `table` that its line names."""
    lines, out, url = lines_of(text), [], None
    for i in sorted(source_lines(lines)):
        at, line = lines[i]
        own = listed_links(line)
        if own and (opens_entry(line) or heading(line) or "|" in line or not url):
            url = own[0][2]
        elif heading(line):
            url = None
        if url:
            out += [{"start": at + a, "end": at + z, "url": url, "quote": line[a + 1:z - 1], "tables": TABLE.findall(line)}
                    for a, z in quotes_in(line, own[-1][1] if own else 0) if z - a - 2 >= QUOTE_MIN]
    return out


def source_tables(text):
    """[(address, T-id)] that the list of sources gives in place of a quote."""
    lines, out, url = lines_of(text), [], None
    for i in sorted(source_lines(lines)):
        own = links(lines[i][1])
        url = own[0][2] if own else None if heading(lines[i][1]) else url
        out += [(url, name) for name in TABLE.findall(lines[i][1]) if url]
    return list(dict.fromkeys(out))


def compared(text, pages):
    """What the last check could compare: {links: addresses, quotes: how many of the list, given: how many more, of
    pages of which only the extract of a search engine was read, without: the sources of the list that have
    no such quote nor a result of `table`, listed: whether a list of sources was recognised}."""
    lines = lines_of(text)
    listed, quotes = source_lines(lines), [q for q in source_quotes(text) if pages.state(q["url"]) == "ok" and not pages.counted(q)]
    held = {key(q["url"]) for q in quotes} | {key(url) for url, name in source_tables(text) if pages.table(url, name)}
    entries = [links(lines[i][1])[0][2] for i in sorted(listed) if links(lines[i][1]) and (opens_entry(lines[i][1]) or "|" in lines[i][1])]
    given = sum(bool(pages.get(q["url"]).get("refused_with")) for q in quotes)
    return {"links": len({key(u) for _a, _z, u in links(text)}), "quotes": len(quotes) - given, "given": given, "listed": bool(listed),
            "without": [url for url in dict.fromkeys(entries) if key(url) not in held]}


def said_of_tables(text):
    """{T-id: the line of the list of sources that names it}."""
    lines = lines_of(text)
    return {name: " ".join(lines[i][1].split())[:300] for i in sorted(source_lines(lines)) for name in TABLE.findall(lines[i][1])}


def counted_text(text, pages, most=3000):
    """What the program counted in the data files that the answer cites: the command of the author and what it gave."""
    out = []
    for url, name in dict.fromkeys(source_tables(text)):
        row = pages.table(url, name)
        if row:
            out.append(f"{name}, in {url}\nCommand: {row['command']}\nIt gave: {row['text'][:most]}\n"
                       f"({'; '.join([row['counts'], *row['assumed'], *row['notes']])})")
    return "\n\n".join(out) or "None."


def inline(text):
    """The same text with the address inside each link that named it apart ("[name][ref]", and "[ref]: address" at the end):
    the checks and the reader look for the address beside the fact."""
    known = {m.group(1).casefold(): m.group(2) for m in DEFINITION.finditer(text)}
    used = set()

    def whole(m):
        ref = (m.group(2) or m.group(1)).casefold()
        if ref not in known:
            return m.group(0)
        used.add(ref)
        return f"[{m.group(1)}]({known[ref]})"

    text = REFERENCE.sub(whole, text)
    return DEFINITION.sub(lambda m: "" if m.group(1).casefold() in used else m.group(0), text)


IMAGE = re.compile(r"(?<!\\)!\[((?:[^\[\]]|\[[^\[\]]*\]){0,400})\](?:\((?:[^()]|\([^()]*\)){0,2000}\)|\[([^\[\]\n]*)\])?")
LOADS = r"</?(?:img|image|iframe|frame|script|video|audio|source|picture|svg|object|embed|link|style)(?=[\s/>])"
TAG = re.compile(LOADS + r"(?:\"[^\"]*\"|'[^']*'|[^<>\"'])*>", re.I)
CODE = re.compile(r"(```.*?```|`[^`\n]+`)", re.S)


INERT = re.compile(r"!(?=\[)|<(?=[a-z/!?])(?!https?://|/?(?:br|sub|sup|b|i|em|strong|details|summary)\s*/?>)", re.I)


def inert(text):
    """The text with a space after each mark that could open an image or a tag, in code too. It reads no Markdown, so no odd form
    of them is left: a backslash could be undone by another before it."""
    return INERT.sub(r"\g<0> ", text)


def still(text):
    """(the text without what a viewer would load by itself, what was taken out). An image leaves its name; a tag that names an
    address leaves nothing, and another tag that loads something is shown as text. Code is left to `inert`."""
    known, gone, taken = {m.group(1).casefold() for m in DEFINITION.finditer(text)}, set(), []

    def image(m):
        if m.group(0).endswith("]"):         # its address stands apart, or it is no image
            ref = (m.group(2) or m.group(1)).casefold()
            if ref not in known:
                return m.group(0)
            gone.add(ref)
        taken.append(m.group(0))
        return m.group(1)

    def tag(m):
        taken.append(m.group(0))
        return "" if "//" in m.group(0) else "&lt;" + m.group(0)[1:]

    parts = CODE.split(text)
    for i in range(0, len(parts), 2):
        parts[i] = re.sub(LOADS, lambda m: "&lt;" + m.group(0)[1:], TAG.sub(tag, IMAGE.sub(image, parts[i])), flags=re.I)
    new = "".join(parts)
    used = {(m.group(2) or m.group(1)).casefold() for m in REFERENCE.finditer(new)}

    def definition(m):
        ref = m.group(1).casefold()
        if ref not in gone - used:
            return m.group(0)
        taken.append(m.group(0).strip())
        return ""

    return DEFINITION.sub(definition, new) if gone else new, taken


def length(text):
    """Words of the answer without its list of sources, as whoever reads it would count them."""
    lines = lines_of(text)
    listed = source_lines(lines)
    return sum(len(line.split()) for i, (_at, line) in enumerate(lines) if i not in listed)


# ---------------------------------------------------------------- pages

def key(url):
    """One key for the forms of an address: without scheme, www, fragment, tracking and final bar. A DOI and an arXiv paper
    are one document whatever their address, as in the store of web.py."""
    found = library("urls").locator(url)
    if found and found[0] != "url":
        return ":".join(found)
    plain = library("urls").canonical(url) or url
    return re.sub(r"^https?://(?:www\.)?", "", plain.split("#")[0], flags=re.I).rstrip("/")


class Pages:
    """The pages of a run, R/pages/<doc id>.json and .txt, found by any address they answered to; and its files of tables,
    whose text is what the operations on them gave."""

    def __init__(self, run):
        self.by_key, self.by_doc, self.tables, folder = {}, {}, {}, os.path.join(run, "pages")
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if name.endswith(".json"):
                try:
                    with open(os.path.join(folder, name), encoding="utf-8") as fh:
                        page = json.load(fh)
                    body = os.path.join(folder, name[:-5] + ".txt")
                    text = ""
                    if os.path.isfile(body):
                        with open(body, encoding="utf-8", errors="replace", newline="") as fh:
                            text = fh.read()
                    self.add(dict(page, text=text), name[:-5])
                except (OSError, ValueError, TypeError, AttributeError):
                    continue             # a page cut while it was being written counts as not opened
        self.read_tables(os.path.join(run, "tables"))

    def read_tables(self, folder):
        results = {}
        for name in sorted(os.listdir(os.path.join(folder, "results"))) if os.path.isdir(os.path.join(folder, "results")) else []:
            try:
                with open(os.path.join(folder, "results", name), encoding="utf-8") as fh:
                    row = json.load(fh)
                results.setdefault(row["doc"], {})[row["id"]] = {k: row[k] for k in ("id", "command", "counts", "assumed", "notes", "text")}
            except (OSError, ValueError, TypeError, KeyError):
                continue
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(folder, name), encoding="utf-8") as fh:
                    record = json.load(fh)
                held = results.get(record["doc"], {})
                if record["state"] == "ok" and held:
                    for address in filter(None, (record["address"], record.get("final_address"))):
                        self.tables[key(address)] = held
                    self.add(dict(record, text="\n\n".join(r["text"] for r in held.values()), table=True), record["doc"])
                elif record["state"] == "blocked":
                    self.add(dict(record, text=""), record["doc"])      # any other fault: `read` may still open it
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                continue

    def table(self, url, name):
        """What an operation on the file of this address gave, or None."""
        return self.tables.get(key(url), {}).get(name)

    def counted(self, q):
        """Whether what stands between quotation marks is the wording of an operation that was done, and not a quote."""
        return any(self.table(q["url"], name) for name in q["tables"])

    def add(self, page, doc):
        page["doc"] = doc
        if page.get("state") == "ok" and not (page.get("text") or "").strip():
            page.update(state="error", reason="no text could be read")
        if (self.by_doc.get(doc) or {}).get("state") != "ok":        # a file that was read and also counted has one number: its text stays
            self.by_doc[doc] = page      # all of them: of two that answer to one address, by_key holds one
        for address in (page.get("address"), page.get("final_address")):
            if address and (self.by_key.get(key(address)) or {}).get("state") != "ok":
                self.by_key[key(address)] = page

    def get(self, url):
        return self.by_key.get(key(url))

    def state(self, url):
        return (self.get(url) or {}).get("state") or "not-opened"


# ---------------------------------------------------------------- statements

def plain(text):
    """The words of a sentence: no links, marks or doubled spaces, in lower case."""
    text = LINK.sub(lambda m: m.group(1), text)
    return " ".join(re.sub(r"[*_`#>|()\[\]]", " ", BARE.sub(" ", text)).casefold().split())


def sense(s):
    """What a sentence tells who checks it: its words, its sources and the names of its columns. With another of them it is another sentence."""
    return plain(s["text"]), tuple(sorted({key(u) for u in s["urls"]})), plain(s["columns"])


def opening(text, most=60):
    """The first words of a sentence, without its links, to tell which one it is."""
    words = " ".join(re.sub(r"\(\W*\)|[*_`#>|\[\]]", " ", BARE.sub(" ", LINK.sub(" ", text))).split()).rstrip(" .,:;")
    return words if len(words) <= most else words[:most].rsplit(" ", 1)[0] + "…"


def statements(text, pages):
    """Every sentence and table row of the answer, without headings and without the list of sources."""
    split = library("validate_checks").split_sentences
    lines, out, fenced = lines_of(text), [], False
    short, listed = short_lines(lines), source_lines(lines)
    quotes = {}
    for q in source_quotes(text):
        quotes.setdefault(key(q["url"]), []).append(q["quote"])
    head = ""
    for i, (_at, line) in enumerate(lines):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced or i in listed or heading(line) or not re.search(r"\w", line):
            continue
        if line.lstrip().startswith("|"):
            if i + 1 < len(lines) and re.match(r"^[\s|:-]*-[\s|:-]*$", lines[i + 1][1]):
                head = line.strip()      # the names of the columns
                continue
            pieces = [line.strip()]
        else:
            head, pieces = "", []
            for piece in split(line[BULLET.match(line).end():]):
                lead = LEAD.match(piece)
                if lead and pieces and not links(pieces[-1]):    # "... said so. ([name](address)) Another"
                    pieces[-1] += " " + lead.group(0).strip()
                    piece = piece[lead.end():]
                    if not piece:
                        continue
                if pieces and not re.search(r"\w", plain(LINK.sub(" ", piece))):
                    pieces[-1] += " " + piece          # a link alone, after the stop of its sentence
                else:
                    pieces.append(piece)
        for piece in pieces:
            urls = list(dict.fromkeys(u for _a, _z, u in links(piece)))
            out.append({"id": f"S-{len(out) + 1:03d}", "part": "short" if i in short else "body", "text": piece,
                        "columns": head, "urls": urls, "quotes": [q for u in urls for q in quotes.get(key(u), [])],
                        "pages": [{"url": u, "state": pages.state(u)} for u in urls]})
    return out


# ---------------------------------------------------------------- objections

def origins(rows, pages):
    """[{urls, signals}] of the cited pages that share text, by the rules of analyze_origin.py."""
    lib, urls = library("analyze_origin"), library("urls")
    docs = {}
    for s in rows:
        for url in s["urls"]:
            page = pages.get(url)
            if page and page["state"] == "ok" and not page.get("table"):      # figures side by side are not a copied text
                docs.setdefault(page["doc"], (url, page))
    if len(docs) < 2:
        return []
    content = lib.boilerplate_free({d: (urls.site(urls.host(u) or "") or None, p["text"].split("\n"))
                                    for d, (u, p) in docs.items()})
    found = lib.text_links(content, **{k: v for k, v in constants("origin").items()
                                       if k in ("ngram_k", "ngram_similarity", "quote_min_chars")})
    return [{"urls": [docs[d][0] for d in g["doc_ids"]], "signals": g["signals"]}
            for g in lib.cluster(docs, found) if len(g["doc_ids"]) > 1]


def objection(source, ids, problem, evidence="", url="", quote=""):
    return {"from": source, "statements": ids, "problem": problem, "evidence": evidence, "url": url, "quote": quote}


def citing(rows, url):
    return [s["id"] for s in rows if key(url) in {key(u) for u in s["urls"]}]


def nearest(quote, page):
    return " ... ".join(page["text"][a:z].strip() for a, z, _s in library("quotes").windows(
        quote, page["text"], count=1, max_chars=PASSAGE_CHARS))


def program_objections(text, rows, pages, groups, unread=()):
    """What the program sees by itself. unread: the cited addresses that the author was not given, also when a reviewer has opened them."""
    out, unread = [], {key(url) for url in unread}
    cited = list(dict.fromkeys(u for s in rows for u in s["urls"]))
    wording = {"not-opened": "This page is cited, and the program gave no text of it to the author or to a helper.",
               "dead": "This page is cited, and it does not exist any more.",
               "blocked": "This page is cited, and it refused to be read."}
    for url in cited:
        state = "not-opened" if pages.state(url) == "ok" and key(url) in unread else pages.state(url)
        if state != "ok":
            out.append(objection("program", citing(rows, url), wording.get(state, "This page is cited, and it could not be read."),
                                 str((pages.get(url) or {}).get("reason") or ""), url))
    finder = library("quotes")
    for q in source_quotes(text):
        page = pages.get(q["url"])
        if not page or page["state"] != "ok" or pages.counted(q):
            continue
        page = dict(page, text=inert(page["text"]))      # as the answer was made
        got = finder.find(q["quote"], page["text"], repair_ratio=constants("quotes")["repair_ratio"])
        if got.state in (finder.EXACT, finder.NORMALIZED):
            continue
        if got.state == finder.REPAIRED:
            near, problem = page["text"][got.start:got.end], "This quote is not exact."
            if finder.note_joined(q["quote"], near):
                continue                                 # the last check tells it
        else:
            near, problem = nearest(q["quote"], page), "This quote of the list of sources is not on its page."
        out.append(objection("program", citing(rows, q["url"]), f'{problem} The quote: "{q["quote"]}"',
                             "The nearest passage of the page: " + " ".join(near.split()), q["url"]))
    for url, name in source_tables(text):
        if not pages.table(url, name):
            out.append(objection("program", citing(rows, url), f"The list of sources names the result {name} of a table, and the "
                                 "program did no such operation on the file of that address.", "", url))
    listed = source_lines(lines_of(text))
    in_list = {key(u) for i, (_at, line) in enumerate(lines_of(text)) if i in listed for _a, _z, u in links(line)}
    for url in cited:
        if key(url) not in in_list:
            out.append(objection("program", citing(rows, url), "This address is cited in the text and is missing from the list of "
                                 "sources.", "", url))
    for g in groups:
        ids = list(dict.fromkeys(i for u in g["urls"] for i in citing(rows, u)))
        out.append(objection("program", ids, "These cited pages share text. If one copies another, or both copy a third, they are "
                             "one source and not several.", "Pages: " + " ; ".join(g["urls"]), g["urls"][0]))
    return out


def read_json(text, name):
    """The object of a checker's reply that holds the list `name`, whatever stands around it; ValueError if there is none. A list whose items
    are none of them an object is not an empty list: it cannot be read."""
    reader, at, text = json.JSONDecoder(strict=False), 0, text or ""
    while (at := text.find("{", at)) >= 0:
        try:
            value, _end = reader.raw_decode(text, at)
        except (ValueError, RecursionError):
            at += 1
            continue
        if isinstance(value, dict) and isinstance(value.get(name), list):
            rows = [x for x in value[name] if isinstance(x, dict)]
            if rows or not value[name]:
                return dict(value, **{name: rows})
        at += 1
    raise ValueError(f'no JSON object with the list "{name}" could be read')


def word(row, name):
    """A text of a reply, also when it came as a number or as a list; of a list of addresses, the first."""
    value = row.get(name)
    parts = [str(v).strip() for v in (value if isinstance(value, list) else [value]) if isinstance(v, (str, int, float)) and not isinstance(
        v, bool)]
    return "; ".join(filter(None, parts[:1] if name == "url" else parts))


def yes(row, name):
    return str(row.get(name)).strip().lower() == "true"


def verdict_of(row):
    return re.sub(r"[\W_]+", "-", word(row, "verdict").lower()).strip("-")


def points(value, name, field):
    """[{point, why, url, must}] of a list of what an answer has to hold, whoever made it. must: it would mislead without that one."""
    rows = value.get(name) if isinstance(value, dict) else None
    return [{"point": word(r, field), "why": word(r, "why"), "url": word(r, "url"), "must": yes(r, "must")} for r in rows if isinstance(
        r, dict) and word(r, field)] if isinstance(rows, list) else []


def points_text(title, found):
    """Such a list as an agent reads it; empty when it holds nothing."""
    lines = [" ".join(f"{n}. {'(essential) ' if p.get('must') else ''}{p['point']}{' Why: ' + p['why'] if p['why'] else ''}"
                      f"{' See: ' + p['url'] if p['url'] else ''}".split()) for n, p in enumerate(found, 1)]
    return "\n".join([title + ":"] * bool(title) + lines) if lines else ""


def sentence_ids(sentence, rows):
    """The statement that a reviewer copied, exactly or nearly."""
    wanted = plain(sentence)
    if len(wanted) < 8:
        return []
    texts = [(s["id"], plain(s["text"])) for s in rows]
    held = [i for i, t in texts if wanted in t or (len(t) > 30 and t in wanted)]
    if held:
        return held[:4]
    score, best = max(((difflib.SequenceMatcher(None, wanted, t, autojunk=False).ratio(), i) for i, t in texts), default=(0, ""))
    return [best] if score >= 0.6 else []


def notes_text(notes):
    """What the author is told of [(who, note)], which asks for no reply; empty when there is none."""
    return "\n".join(["NOTES OF THE REVIEWERS, apart from their objections"] + [
        f"- {who}: {' '.join(note.split())}" for who, note in notes]) if notes else ""


def quote_note(url, quote, pages):
    """What the program knows of a checker's own quote, so that an invented one is seen."""
    page = pages.get(url) if url and quote else None
    if not page or page["state"] != "ok":
        return ""
    finder = library("quotes")
    got = finder.find(quote, page["text"], repair_ratio=constants("quotes")["repair_ratio"])
    return "(the program did not find the reviewer's quote on that page)" if got.state == finder.NOT_FOUND else ""


def about(sentence, ids, rows):
    """The words that a reviewer names, when the sentences found for them do not hold them: the author has to know what was meant."""
    held = plain(" ".join(s["text"] for s in rows if s["id"] in ids))
    return f' About: "{sentence}"' if sentence and plain(sentence) not in held else ""


def fact_objections(rows, pages, facts):
    """The facts and the sums that decide and do not hold as they are written."""
    wording = {"wrong": "This is wrong.", "old": "This is no longer so.", "unproved": "No page that was opened shows this.",
               "incomplete": "This is true, and without what follows it misleads."}
    out = []
    for f in sorted(facts, key=lambda f: not yes(f, "serious")):
        verdict, sentence = verdict_of(f), word(f, "sentence")
        if verdict not in wording or verdict != "unproved" and not any(word(f, k) for k in ("problem", "change", "quote")):
            continue
        ids = sentence_ids(sentence, rows)
        problem = " ".join(filter(None, (wording[verdict], word(f, "problem"), word(f, "change") and "Proposed change: " + word(f, "change"))))
        out.append(objection("facts", ids, SERIOUS * yes(f, "serious") + problem + about(sentence, ids, rows),
                             quote_note(word(f, "url"), word(f, "quote"), pages), word(f, "url"), word(f, "quote")))
    return out


def left_objections(rows, pages, found):
    """What the author had before them, and the answer leaves out or uses badly."""
    out = []
    for f in sorted(found, key=lambda f: not yes(f, "serious")):
        sentence, url = word(f, "sentence"), word(f, "url")
        if not word(f, "what"):
            continue
        ids = sentence_ids(sentence, rows)
        problem = ("You had this before you, and it goes against the answer: " if yes(f, "against") else
                   "You had this before you, and the answer does not say it: ") + word(f, "what")
        problem += " Why it matters: " + word(f, "why") if word(f, "why") else ""
        note = quote_note(url, word(f, "quote"), pages) if not url or pages.state(url) == "ok" else (
            "(that page was not opened: it was seen only in a search or in the report of a helper)")
        out.append(objection("left out", ids, SERIOUS * yes(f, "serious") + problem + about(sentence, ids, rows), note, url, word(f, "quote")))
    return out


def with_replies(items, replies):
    """The objections, each one with what the author replied to it."""
    said = {r["id"]: f'Reply of the author: {r["reply"]}. {r["reason"]}'.rstrip() for r in replies}
    return [dict(o, evidence="\n".join(filter(None, (o["evidence"], said.get(o["id"], "The author gave no reply."))))) for o in items]


def lost_objections(rows, found):
    """What the draft told and the corrected answer does not, with the words and the links of the draft. rows: the sentences of the draft; their
    numbers are not those of the corrected answer, so none is given."""
    texts, out = {s["id"]: s["text"] for s in rows}, []
    for f in sorted(found, key=lambda f: not yes(f, "serious")):
        if word(f, "what") and word(f, "kind").startswith("half"):
            problem = "An objection was mended only in part. What is left: " + word(f, "what")
            problem += " Why it matters: " + word(f, "why") if word(f, "why") else ""
            out.append(objection("half mended", [], SERIOUS * yes(f, "serious") + problem,
                                 "The words of the answer: " + word(f, "sentence") if word(f, "sentence") else ""))
        elif word(f, "what"):
            problem = "Your draft told this, and the corrected answer does not: " + word(f, "what")
            problem += " Why it matters: " + word(f, "why") if word(f, "why") else ""
            held = [texts[i] for i in sentence_ids(word(f, "sentence"), rows)[:2]] or list(filter(None, [word(f, "sentence")]))
            out.append(objection("lost", [], SERIOUS * yes(f, "serious") + problem, "The words of the draft: " + " ".join(held) if held else ""))
    return out


def reader_objections(who, found):
    """What a reader of the whole answer says of it, with the words that it names. They are not looked for in the sentences of the draft: the
    answer that it read is a later one."""
    out = []
    for f in sorted(found, key=lambda f: not yes(f, "serious")):
        if word(f, "problem"):
            problem = word(f, "problem") + (" What this reader would have there: " + word(f, "better") if word(f, "better") else "")
            held = " And: ".join(f'"{word(f, k)}"' for k in ("where", "other") if word(f, k))
            out.append(objection(who, [], SERIOUS * yes(f, "serious") + problem, "The words of the answer: " + held if held else ""))
    return out


def checker_objections(rows, pages, gaps=None, facts=None, left_out=()):
    """The objections of each kind of reviewer."""
    out = []
    for g in sorted((gaps or {}).get("gaps") or [], key=lambda g: not yes(g, "serious")):
        if word(g, "missing"):
            problem = SERIOUS * yes(g, "serious") + "Missing: " + word(g, "missing")
            out.append(objection("gaps", [], problem + (" Why it matters: " + word(g, "why_it_matters") if word(
                g, "why_it_matters") else ""), quote_note(word(g, "url"), word(g, "quote"), pages), word(g, "url"), word(g, "quote")))
    out += fact_objections(rows, pages, (facts or {}).get("facts") or [])
    return out + left_objections(rows, pages, [f for reply in left_out for f in reply["left_out"]])


BETWEEN = "\u00a0\u2009\u202f '\u2019"                                       # what stands between thousands, besides a point and a comma
FIGURE = re.compile(r"(?<![\w.,])\d+(?:[.,%s]\d{3}(?!\d)){0,4}(?:[.,]\d+)?(?![.,]?\d)" % BETWEEN)
THOUSANDS = re.compile(r"\d{1,3}(?:([.,%s])\d{3})(?:\1\d{3})*" % BETWEEN)
DATE = re.compile(r"\b\d{1,2}(?:\.|º|st|nd|rd|th)?\s+(?:de\s+)?[^\W\d]{3,}\.?,?\s+(?:del?\s+)?(?:19|20)\d\d\b|\b[^\W\d]{3,}\.?\s+\d{1,2},?\s+(?:19|20)\d\d\b"
                  r"|\b\d{1,2}([/.-])\d{1,2}\1(?:19|20)?\d\d\b|\b(?:19|20)\d\d([/.-])\d{1,2}\2\d{1,2}\b")
SMALL, LOOSE = 13, 40        # a whole number under SMALL says little: it stands on any page; how many sentences are told


def amounts(token, said=False):
    """Every number that these figures may be: 1.200 is 1200 or 1.2, by the language of the page. said: they are of the answer, and one reading
    is enough when it has few figures: with the other, 12.000 would stand on every page that has a 12. (82.600 millions may be 82.6 billions.)"""
    plain, out = re.sub("[%s]" % BETWEEN, "", token), set()
    if len(re.sub(r"\D", "", plain)) > 15:                                     # a row of figures, or a number of a document
        return out
    if said and THOUSANDS.fullmatch(token) and token[0] != "0" and len(re.sub(r"\D", "", plain).strip("0")) < 3:
        return {float(re.sub(r"\D", "", token))}
    token = plain
    for thousands, point in ((".", ","), (",", ".")):
        body = token.replace(thousands, "")
        if body.count(point) <= 1:
            out.add(round(float(body.replace(point, ".")), 6))
    return out


def figures(text):
    out = set()
    for m in FIGURE.finditer(text):
        out |= amounts(m.group(0))
    for m in re.finditer(r"\d+(?:[.,]\d+)?", text):      # and those glued to a word or a unit
        out |= amounts(m.group(0))
    return out


def stands(wanted, held):
    """Whether one of these numbers, or one of which it is the rounding, is among those held: [(a set, the same in order)]."""
    def rounded(x, ordered):
        near = max(0.5, 0.0061 * abs(x))
        return any(x in (round(h), round(h, 1), round(h, 2)) or x == float("%.3g" % h)
                   for h in ordered[bisect.bisect_left(ordered, x - near):bisect.bisect_right(ordered, x + near)])
    return any(wanted & found for found, _ordered in held) or any(rounded(x, ordered) for x in wanted for _found, ordered in held)


def worked_out(sums):
    """The results in what `calc` gave: not what was only given to it, nor the examples of its errors."""
    out = set()
    for line in "\n".join(sums).split("\n"):
        if " = " in line and not line.startswith("error") and not re.fullmatch(r"\s*\w+ = -?[\d.]+\s*", line):
            out |= figures(line.rsplit(" = ", 1)[1])
    return out


def by_address(searches):
    """{key of an address: the figures that the results of searches told beside it}. A shop shows there prices that its page does not give."""
    out = {}
    for text in searches:
        for item in re.split(r"\n(?=\d+\. )", text):
            found = {key(url) for url in re.findall(r"https?://[^\s<>\")\]]+", item)}
            if len(found) == 1:
                out.setdefault(found.pop(), set()).update(figures(item))
    return out


def loose_figures(rows, pages, sums, searches=()):
    """The figures of sentences with a link that neither the linked pages, nor a search beside their address, nor a sum of `calc` show, in one
    objection, or none. A page that was not read says nothing here. It is said where else in the run the figure stands, when it has figures
    enough to be known."""
    pair = lambda found: (found, sorted(found))  # noqa: E731
    held, worked, told, beside = {}, pair(worked_out(sums)), [], by_address(searches)

    def on(page):
        if page["doc"] not in held:
            held[page["doc"]] = pair(figures(page["text"]))
        return held[page["doc"]]

    for s in rows:
        cited = [pages.get(url) for url in s["urls"]]
        if not cited or not all(page and page["state"] == "ok" for page in cited):
            continue
        near, missing = [*map(on, cited), *(pair(beside.get(key(url), set())) for url in s["urls"]), worked], []
        for m in FIGURE.finditer(DATE.sub(" ", BARE.sub(" ", LINK.sub(lambda k: k.group(1), s["text"])))):
            token = m.group(0)
            wanted = amounts(token, said=True)
            if not wanted or re.fullmatch(r"\d{1,2}|(?:19|20)\d\d", token) and (max(wanted) < SMALL or len(token) == 4) or stands(wanted, near):
                continue
            digits = len(re.sub(r"\D", "", token).strip("0"))
            where = [page["address"] for page in pages.by_doc.values() if page.get("state") == "ok" and wanted & on(page)[0]] if digits > 2 else []
            missing.append(token + (f" (it stands on {' and '.join(where)})" if 0 < len(where) < 3 else ""))
        if missing:
            told.append((s["id"], f'- "{opening(s["text"], 110)}": {"; ".join(dict.fromkeys(missing))}'))
    if not told:
        return []
    more = [f"- and {len(told) - LOOSE} sentences more"] * (len(told) > LOOSE)
    return [objection("program", [], "The figures named here stand in a sentence with a link, and neither the linked page nor a sum of `calc` shows "
                      "them. The program only compares numbers: a page may tell one in words or in an image, and an assumption or a limit that the "
                      "sentence tells as yours is right as it is.", "\n".join([t for _id, t in told[:LOOSE]] + more))]


def in_order(items, rows):
    """The objections in the order of the answer: all those of a sentence together, the serious first, and last those of the whole answer."""
    place = {s["id"]: n for n, s in enumerate(rows)}
    held = [sorted(place[i] for i in o["statements"] if i in place) or [len(place)] for o in items]
    order = sorted(range(len(items)), key=lambda n: (held[n], not items[n]["problem"].startswith(SERIOUS)))
    return [dict(items[n], statements=sorted(items[n]["statements"], key=lambda i: place.get(i, len(place)))) for n in order]


def numbered(items, letter="O"):
    return [{"id": f"{letter}-{n:02d}", **o} for n, o in enumerate(items, 1)]


def objections_text(items, rows):
    """The objections as the author reads them. Those of the same sentences stand under them, which are written once."""
    texts, out, last = {s["id"]: s["text"] for s in rows}, [], None
    for o in items:
        held = [i for i in o["statements"] if i in texts]
        if held != last:
            out += ["## On this sentence" if len(held) == 1 else "## On these sentences" if held else "## On the whole answer"]
            out += [texts[i] for i in held[:4]] + [f"(and {len(held) - 4} sentences more)"] * (len(held) > 4) + [""]
            last = held
        out.append(f"{o['id']} ({o['from']}) {o['problem']}")
        out += [o["evidence"]] if o["evidence"] else []
        out += ["Page: " + o["url"]] if o["url"] else []
        out += [f'Quote of the reviewer: "{o["quote"]}"'] if o["quote"] else []
        out.append("")
    return "\n".join(out).rstrip()


# ---------------------------------------------------------------- the corrected answer

MARK = re.compile(r"^[ \t*#>`]*={3,}\s*OBJECTIONS\s*={3,}[ \t*`]*\r?$", re.M)
REPLY = re.compile(r"^[\s|*`-]*(O-\d+)[\s*`]*\|[\s*`]*(corrected|kept)[\s*`]*(?:\|\s*(.*?)\s*\|?)?\s*$", re.I)


FENCE = re.compile(r"^\s*(?:(?:[-*+]|\d+[.)]|>)\s+)*(`{3,}|~{3,})([^`\r]*)\r?$")               # also on the line of an item


def outside_code(text):
    """(the text without its blocks of code, whether its last block is still open)."""
    out, opened = [], ""
    for line in text.split("\n"):
        m = FENCE.match(line)
        if m and not opened:
            opened = m.group(1)
        elif m and m.group(1).startswith(opened) and not m.group(2).strip():
            opened = ""
        elif not opened:
            out.append(line)
    return "\n".join(out), bool(opened)


def unfenced(text):
    """The text without the fence of code in which the whole of it came. An answer that begins and ends with blocks of its own has its short
    answer, or its list of sources, outside them."""
    m = re.fullmatch(r"\s*(`{3,}|~{3,})(?:markdown|md)?[ \t]*\r?\n(.*?)\r?\n[ \t]*\1\s*", text, re.S | re.I)
    known = next((f for f in (short_lines, source_lines) if m and f(lines_of(m.group(2)))), None)
    return m.group(2) if known and not known(lines_of(outside_code(text)[0])) else text


def split_correction(reply):
    """(the answer, [{id, reply, reason}]) of the correction turn."""
    mark = MARK.search(reply)
    if mark:
        answer, after = reply[:mark.start()].rstrip(), read_replies(reply[mark.end():])
        # The line may stand in a fence of its own, outside that of the answer or inside it.
        alone, fence = re.sub(r"\n[ \t]*(?:`{3,}|~{3,})\w*$", "", answer).rstrip(), FENCE.match(answer.lstrip().split("\n")[0])
        forms = [alone, answer] + ([answer + "\n" + fence.group(1)] if fence else [])
        answer = next((unfenced(form) for form in forms if unfenced(form) != form),
                      alone if outside_code(answer)[1] else answer)
        return answer.strip("\r\n"), after
    reply = unfenced(reply)
    lines = reply.rstrip().split("\n")
    last = len(lines)                    # the line was forgotten: the replies are the lines that end the text
    while last and (REPLY.match(lines[last - 1]) or not lines[last - 1].strip()):
        last -= 1
    return "\n".join(lines[:last]).strip("\r\n"), read_replies("\n".join(lines[last:]))


def read_replies(text):
    found = {}
    for m in filter(None, map(REPLY.match, text.split("\n"))):
        found[m.group(1).upper()] = {"id": m.group(1).upper(), "reply": m.group(2).lower(), "reason": m.group(3) or ""}
    return list(found.values())


def correction_fault(corrected, draft, shorter=False):
    """Why this text cannot take the place of the draft, or None. shorter: the author was asked whether it is whole, and gave it again. Of a
    draft with neither a short answer nor a list of sources nothing tells it: one sentence on the changes would be taken for the answer."""
    marked = short_lines(lines_of(draft)) or source_lines(lines_of(draft))         # the two lines below see that it keeps what the draft has
    if not corrected.strip():
        return "it is empty"
    if short_lines(lines_of(draft)) and not short_lines(lines_of(corrected)):
        return "it has lost the short answer"
    if source_lines(lines_of(draft)) and not source_lines(lines_of(corrected)):
        return "it has lost the list of sources"
    if len(corrected.split()) < 0.6 * len(draft.split()) and not (shorter and marked):
        return BRIEF
    return None


# ---------------------------------------------------------------- the final check

def places(text):
    """Where the program may write: {(start, end)} of the quotes of the list of sources, {end} of the links."""
    return ({(q["start"], q["end"]) for q in source_quotes(text)}, {end for _a, end, _u in links(text)})


class Stopped(Exception):
    """Raised by an opener when the person stops the program: the one fault that ends a check."""


def find_changes(text, pages, opener, language):
    """(changes, notes). opener(url) opens a page that is not in the store yet, or returns None when it may not."""
    withdrawn, unopened, not_given, by_engine, briefly, engine = NOTICES.get((language or "").lower()[:2], NOTICES["en"])
    changes, notes, tried, told = [], [], {}, set()

    def page_of(url):
        """The page, or None when nothing can be said of it: a fault of this program marks nothing."""
        if pages.get(url) is None and key(url) not in tried:
            tried[key(url)] = True
            try:
                page = opener(url)
                if page:
                    pages.add(dict(page), "opened-" + str(len(tried)))
                    if pages.get(url) is None:
                        pages.by_key[key(url)] = dict(page)
                else:
                    notes.append({"url": url, "note": "not opened: the time of the check was over"})
            except Stopped:
                raise
            except Exception as err:  # noqa: BLE001 - one page never costs the others
                notes.append({"url": url, "note": f"not checked: {type(err).__name__}: {err}"[:300]})
        return pages.get(url)

    quotes, lines = source_quotes(text), lines_of(text)
    listed, code = [lines[i][0] for i in source_lines(lines)], [m.span() for m in CODE.finditer(text)]
    for start, end, url in links(text):
        if any(q["start"] < start and end < q["end"] for q in quotes):
            continue                         # words of the page, and not a link of the answer
        if text[start] != "[" and any(a < start and end < z for a, z in code) and text.rfind("\n", 0, start) + 1 not in listed:
            said = {"url": url, "note": "it stands inside code"}      # part of a command or an example: a notice would break it
            notes += [said] if pages.state(url) != "ok" and said not in notes else []
            continue
        page = page_of(url)
        if page and str(page.get("reason") or "").startswith(OUR_FAULTS):
            notes.append({"url": url, "note": f"not checked: {page['reason']}"})
        elif page and page.get("state") in ("dead", "blocked", "error") and not text.startswith(unopened, end + 1):
            changes.append({"kind": "page", "start": end, "end": end, "old": "", "new": " " + unopened, "url": url,
                            "why": f"{page['state']}: {page.get('reason') or ''}"})
        elif (page and page.get("refused_with") and key(url) not in told and not any(a < start and end < z for a, z in code)
              and not heading(text[text.rfind("\n", 0, start) + 1:(text.find("\n", end) + 1 or len(text) + 1) - 1])):
            told.add(key(url))                   # once, at its first link, unless the author says it where the page is cited
            around = [text[text.rfind("\n", 0, a) + 1:(text.find("\n", z) + 1 or len(text) + 1) - 1] for a, z, u in links(text) if key(u) == key(url)]
            if not any(engine in said.casefold() or NAMED.search(said) for said in around):
                whole = by_engine not in text and not any(c["kind"] == "extract" for c in changes)       # in full only the first time
                changes.append({"kind": "extract", "start": end, "end": end, "old": "", "new": " " + (by_engine if whole else briefly), "url": url,
                                "why": "the site refuses programs: only what a search engine gave of the page was read"})
    finder, ratio = library("quotes"), constants("quotes")["repair_ratio"]
    for q in quotes:
        page = page_of(q["url"])
        if not page or page.get("state") != "ok" or pages.counted(q):
            continue
        try:
            body = inert(page["text"])                       # as the answer was made, or a quote of code would differ
            got = finder.find(q["quote"], body, repair_ratio=ratio)
            alone = None if got.state in (finder.EXACT, finder.NORMALIZED) else before_remark(q["quote"])
            if alone and finder.find(alone, body, repair_ratio=ratio).state in (finder.EXACT, finder.NORMALIZED):
                continue
        except Exception as err:  # noqa: BLE001 - one quote never costs the others
            notes.append({"url": q["url"], "note": f"a quote was not checked: {type(err).__name__}"})
            continue
        if got.state == finder.REPAIRED:
            passage = inert(" ".join(body[got.start:got.end].split()))
            if finder.note_joined(q["quote"], passage):
                notes.append({"url": q["url"], "note": f'left as it is, look at the page: the quote "{q["quote"]}" has a year which there '
                                                       "goes on with other digits, perhaps the number of a note"})
            elif passage and passage != q["quote"]:
                differs = finder.other_sense(q["quote"], passage)
                changes.append({"kind": "quote-repaired", "start": q["start"] + 1, "end": q["end"] - 1, "old": q["quote"],
                                "new": passage, "url": q["url"], "why": "a figure or a negation differs, " * differs + f"score {got.score:.2f}",
                                "differs": differs})
        elif got.state == finder.NOT_FOUND:
            folded = finder.find(q["quote"], inert(page.get("folded_text") or ""), repair_ratio=ratio).state != finder.NOT_FOUND
            changes.append({"kind": "quote-withdrawn", "start": q["start"], "end": q["end"],
                            "old": text[q["start"]:q["end"]], "new": not_given if page.get("refused_with") else withdrawn, "url": q["url"],
                            "why": NOT_GIVEN if page.get("refused_with") else FOLDED if folded else "not on the page"})
    notes += [{"url": url, "note": f"the result {name} that the list of sources names is not one of the program's"}
              for url, name in source_tables(text) if not pages.table(url, name)]
    return sorted(changes, key=lambda c: (c["start"], c["end"])), notes


def faults(text, pages, opener, language, shop_lists=()):
    """[{id, url, problem, evidence}] of what the final check would mark, of the results of `table` that do not exist, and of the
    links to a list of a shop, for the author to repair first. A quote that the page's own words can take the place of needs no
    author, unless a figure or a negation differs: then the sentence may be false too."""
    out = []
    for c in find_changes(text, pages, opener, language)[0]:
        if c["kind"] == "page":
            out.append((c["url"], f"This page could not be read ({c['why'].rstrip(': ')}).", ""))
        elif c["kind"] == "quote-withdrawn":
            where = {FOLDED: "stands only in a folded part of its page, which the program does not show",
                     NOT_GIVEN: "is not in what the search engine gave of its page, which was not opened"}.get(c["why"], "is not on its page")
            out.append((c["url"], f"This quote {where}: {c['old']}", "The nearest passage of the page: " + " ".join(
                nearest(c["old"][1:-1], pages.get(c["url"])).split())))
        elif c.get("differs"):
            out.append((c["url"], f"The page says something else than this quote, in a figure or a negation: {c['old']}",
                        "The page's words, which will take its place: " + c["new"]))
    out += [(url, f"The program did no operation {name} on the file of this address.", "")
            for url, name in source_tables(text) if not pages.table(url, name)]
    out += [(url, "This link leads to the front page, a search or a category of a shop, not to one item.", "")
            for url in shop_lists if url not in [u for u, _problem, _evidence in out]]
    return [{"id": f"F-{n:02d}", "url": url, "problem": problem, "evidence": evidence}
            for n, (url, problem, evidence) in enumerate(dict.fromkeys(out), 1)]


def faults_text(found):
    return "\n\n".join("\n".join(filter(None, (f["id"], "Page: " + f["url"], f["problem"], f["evidence"]))) for f in found)


ITEM = re.compile(r"[ \t]*(?:[-*+]|\d{1,3}[.)])[ \t]+\S")


def whole_items(lines, touched, old, new):
    """Whether an edit takes whole items of a list and leaves whole items, or nothing: then it breaks no line of the text. An item with others
    under it is not taken out without them."""
    first, last = min(touched), max(touched)
    if old.strip() != "\n".join(line for _at, line in lines[first:last + 1]).strip() or not all(
            ITEM.match(line) for _at, line in lines[first:last + 1]) or new.strip() and not all(map(ITEM.match, new.strip("\n").split("\n"))):
        return False
    margin = lambda line: len(line) - len(line.lstrip())  # noqa: E731
    after = lines[last + 1][1] if last + 1 < len(lines) else ""
    return bool(new.strip()) or not after.strip() or margin(after) <= margin(lines[first][1])


def tables_of(lines):
    """{line of a table: (its line of bars, whether it is a row of the body)}."""
    out, bars = {}, re.compile(r"^(?=.*\|)(?=.*-)[\s|:-]+$")
    for n in range(1, len(lines)):
        if bars.match(lines[n][1]) and "|" in lines[n - 1][1]:
            out[n - 1] = out[n] = (n, False)
            row = n + 1
            while row < len(lines) and "|" in lines[row][1]:
                out[row] = (n, True)
                row += 1
    return out


def whole_block(lines, touched, old, new, gone):
    """Whether an edit takes out a whole paragraph, or rows of a table that keeps others, and leaves no heading without text under it. gone: the
    lines that other edits take out."""
    first, last = min(touched), max(touched)
    block = [line for _at, line in lines[first:last + 1]]
    fences = sum(line.lstrip().startswith("```") for _at, line in lines[:first])
    if new.strip() or fences % 2 or old.strip() != "\n".join(block).strip() or any(
            heading(line) or ITEM.match(line) or "```" in line or line.rstrip().endswith(":") for line in block):      # what brings in a list stays
        return False
    tables, out = tables_of(lines), touched | gone
    if touched & set(tables):
        bars = {tables[n][0] for n in touched if n in tables}
        return all(n in tables and tables[n][1] for n in touched) and all(
            any(of == bar and body and n not in out for n, (of, body) in tables.items()) for bar in bars)
    text = lambda n: 0 <= n < len(lines) and lines[n][1].strip()  # noqa: E731
    before = next((n for n in range(first - 1, -1, -1) if text(n) and n not in out), None)
    after = next((n for n in range(last + 1, len(lines)) if text(n) and n not in out), None)
    return not text(first - 1) and not text(last + 1) and not (
        before is not None and heading(lines[before][1]) and (after is None or heading(lines[after][1])))


def leaves_its_quote(text, lines, touched, listed, start, end, others):
    """Whether taking text[start:end] out of the list of sources takes a source and leaves under it a line, as its quote, that would pass to
    the source before it. others: what the other edits of the same reply take out."""
    linked = [i for i in touched if i in listed and listed_links(lines[i][1])]
    if not linked:
        return False
    own = max(linked)
    at, line = lines[own]
    if listed_links(line[:max(0, start - at)] + line[max(0, end - at):]):           # it keeps a link
        return False
    margin = lambda line: len(line) - len(line.lstrip())  # noqa: E731
    out = "\n".join(old for old in others if text.count(old) == 1)
    for i in range(own + 1, len(lines)):
        below = lines[i][1]
        if below.strip() and (i not in listed or margin(below) <= margin(line) or opens_entry(below)):
            break
        mark = BULLET.match(below)
        if below.strip() and i not in touched and below[mark.end() if mark else 0:].strip() not in out:
            return True
    return False


def repaired(text, edits, urls):
    """(the text with the author's edits, [{old, new, refused}]). An edit is taken only inside the lines that link to one of
    these addresses or belong to its entry in the list of sources, or inside any line when urls is None, which may also take out or add
    whole items of a list, and take out whole paragraphs and rows of a table; refused says why, or is None."""
    lines, wanted, own, allowed = lines_of(text), {key(u) for u in urls or ()}, False, set()
    listed = source_lines(lines)
    for i, (_at, line) in enumerate(lines):
        here = {key(u) for _a, _z, u in (listed_links if i in listed else links)(line)}
        own = bool(here & wanted) if here or i not in listed or heading(line) else own
        if own or urls is None:
            allowed.add(i)
    rows, taken, gone = [], [], set()
    words = lambda e, k: str(e[k]) if isinstance(e.get(k), (str, int, float)) and not isinstance(e[k], bool) else ""  # noqa: E731
    for e in edits:
        old, new = words(e, "old"), words(e, "new")
        start = text.find(old)
        end = start + len(old)
        touched = {i for i, (at, line) in enumerate(lines) if at < end and start <= at + len(line)}
        items = urls is None and start >= 0 and bool(old.strip()) and (
            whole_items(lines, touched, old, new) or not touched & listed and whole_block(lines, touched, old, new, gone))
        if items and not new.strip():                                  # with the end of its line, or an empty one would cut a list or a table
            start, end = lines[min(touched)][0], min(len(text), lines[max(touched)][0] + len(lines[max(touched)][1]) + 1)
        elif start >= 0 and old.strip() and new.strip():               # the break of a line that was copied with it stays, or two lines become one
            end -= 0 if new.endswith("\n") else len(old) - len(old.rstrip("\n"))
            start += 0 if new.startswith("\n") else len(old) - len(old.lstrip("\n"))
        refused = ("its words are not in the answer exactly once" if not old.strip() or text.count(old) != 1
                   else "it does not say what takes their place" if not isinstance(e.get("new"), (str, int, float)) or isinstance(e["new"], bool)
                   else "it is outside the places that fail" if not touched <= allowed
                   else "it takes out or breaks a line of the text" if not items and not touched <= listed and (not new.strip() or "\n" in new + old)
                   else "it takes out a source and leaves its quote" if not new.strip() and leaves_its_quote(
                       text, lines, touched, listed, start, end, [words(o, "old") for o in edits if o is not e and o.get("new") is not None and not words(o, "new").strip()])
                   else "it overlaps another" if any(start < z and a < end for a, z, _new in taken) else None)
        rows.append({"old": old, "new": new, "refused": refused})
        if not refused:
            taken.append((start, end, new))
            gone |= touched if items and not new.strip() else set()
    for start, end, new in sorted(taken, reverse=True):
        text = text[:start] + new + text[end:]
    return text, rows


def apply(text, changes):
    """The text with the changes; ValueError if one is outside its place, overlaps another or misreads the text."""
    quotes, ends = places(text)
    out, at = [], 0
    for c in changes:
        start, end = c["start"], c["end"]
        right = {"page": start == end and end in ends, "extract": start == end and end in ends, "quote-withdrawn": (start, end) in quotes,
                 "quote-repaired": (start - 1, end + 1) in quotes}.get(c["kind"], False)
        if not right or start < at or text[start:end] != c["old"] or "\n" in c["new"]:
            raise ValueError(f"a change outside its place at {start}")
        out += [text[at:start], c["new"]]
        at = end
    return "".join(out + [text[at:]])


def undo(text, changes):
    """The text before the changes, from the text after them."""
    out, at, moved = [], 0, 0
    for c in changes:
        start = c["start"] + moved
        end = start + len(c["new"])
        if text[start:end] != c["new"]:
            raise ValueError(f"the change at {c['start']} is not in the text")
        out += [text[at:start], c["old"]]
        at, moved = end, moved + len(c["new"]) - len(c["old"])
    return "".join(out + [text[at:]])


def final_check(text, run, opener, language):
    """{text, ran, changes, notes, error}. The text is the one received, but for the changes; if anything fails, it is it."""
    try:
        changes, notes = find_changes(text, Pages(run), opener, language)
        new = apply(text, changes)
        if undo(new, changes) != text:
            raise ValueError("the changes cannot be undone")
        return {"text": new, "ran": True, "changes": changes, "notes": notes, "error": None}
    except Stopped:
        raise
    except Exception as err:  # noqa: BLE001 - the answer is delivered whatever happens here
        return {"text": text, "ran": False, "changes": [], "notes": [], "error": f"{type(err).__name__}: {err}"[:500]}
