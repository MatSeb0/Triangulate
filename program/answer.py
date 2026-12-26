"""The answer as text: its statements, links and quotes, the packets for the checkers, the objections and the final check.

Nothing here writes a file, asks a model or opens a page by itself. The final check returns a list of small changes, each
in the place of one quote or just after one link, and whatever goes wrong inside it gives back the text it received.
"""
import difflib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
PACKET = 40              # sentences in a packet
PACKETS = 4
PASSAGES, PASSAGE_CHARS = 2, 700
TABLE_CHARS = 2000
VERDICTS = ("supported", "partly", "not-supported", "contradicted", "unreadable", "needs-source", "no-source-needed")
AGAINST_A_SOURCE = VERDICTS[:4]

# The only words that this program can add to an answer.
NOTICES = {
    "en": ("(quote withdrawn: not on the page)", "(I could not open this page)"),
    "es": ("(cita retirada: no está en la página)", "(no pude abrir esta página)"),
    "pt": ("(citação retirada: não está na página)", "(não consegui abrir esta página)"),
    "fr": ("(citation retirée : absente de la page)", "(je n'ai pas pu ouvrir cette page)"),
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
TABLE = re.compile(r"\bT-[0-9a-f]{8}\b")          # what an operation of `table` gave, R/tables/results/
DEFINITION = re.compile(r"^ {0,3}\[([^\[\]\n]+)\]:[ \t]*<?(https?://[^\s<>]+)>?[^\n]*(?:\n|\Z)", re.M)
REFERENCE = re.compile(r"\[([^\[\]\n]+)\]\[([^\[\]\n]*)\]")
QUOTE_MIN = 12           # characters; a shorter one is a word between quotation marks, not a quote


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
    """What the last check could compare: {links: addresses, quotes: how many of the list, without: the sources of the list that have
    no such quote nor a result of `table`, listed: whether a list of sources was recognised}."""
    lines = lines_of(text)
    listed, quotes = source_lines(lines), [q for q in source_quotes(text) if pages.state(q["url"]) == "ok" and not pages.counted(q)]
    held = {key(q["url"]) for q in quotes} | {key(url) for url, name in source_tables(text) if pages.table(url, name)}
    entries = [links(lines[i][1])[0][2] for i in sorted(listed) if links(lines[i][1]) and (opens_entry(lines[i][1]) or "|" in lines[i][1])]
    return {"links": len({key(u) for _a, _z, u in links(text)}), "quotes": len(quotes), "listed": bool(listed),
            "without": [url for url in dict.fromkeys(entries) if key(url) not in held]}


def said_of_tables(text):
    """{T-id: the line of the list of sources that names it}."""
    lines = lines_of(text)
    return {name: " ".join(lines[i][1].split())[:300] for i in sorted(source_lines(lines)) for name in TABLE.findall(lines[i][1])}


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
        self.by_key, self.tables, folder = {}, {}, os.path.join(run, "pages")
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
        for address in (page.get("address"), page.get("final_address")):
            if address and (self.by_key.get(key(address)) or {}).get("state") != "ok":
                self.by_key[key(address)] = page

    def get(self, url):
        return self.by_key.get(key(url))

    def state(self, url):
        return (self.get(url) or {}).get("state") or "not-opened"


# ---------------------------------------------------------------- statements and packets

def plain(text):
    """The words of a sentence: no links, marks or doubled spaces, in lower case."""
    text = LINK.sub(lambda m: m.group(1), text)
    return " ".join(re.sub(r"[*_`#>|()\[\]]", " ", BARE.sub(" ", text)).casefold().split())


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


def judged(rows):
    """The statements that go to the checkers, at most 160: the short answer, then those with a source, then the rest."""
    order = sorted(rows, key=lambda s: (s["part"] != "short", not s["urls"]))[:PACKET * PACKETS]
    return sorted(order, key=lambda s: s["id"].zfill(9))


def packets(rows, text, pages):
    chosen, quotes, named, said = judged(rows), {}, {}, said_of_tables(text)
    for q in source_quotes(text):
        if not pages.counted(q):
            quotes.setdefault(key(q["url"]), []).append(q["quote"])
    for url, name in source_tables(text):
        named.setdefault(key(url), []).append(name)
    return ["\n\n".join(packet_entry(s, pages, quotes, named, said) for s in chosen[i:i + PACKET])
            for i in range(0, len(chosen), PACKET)]


def nearest_tables(text, held, most=2):
    """Of the results of a file, those that share most figures and words with the sentence."""
    def shared(row):
        return len(set(re.findall(r"\w{4,}|\d+", plain(text))) & set(re.findall(r"\w{4,}|\d+", (row["command"] + row["text"]).casefold())))
    return sorted(held, key=shared, reverse=True)[:most]


def packet_entry(s, pages, quotes, named=None, said=None):
    out = [f"### {s['id']}" + (" (short answer)" if s["part"] == "short" else "")]
    if s["columns"]:
        out.append("Columns of its table: " + s["columns"])
    out.append("Sentence: " + s["text"])
    if not s["urls"]:
        out.append("Source: none")
    for url in s["urls"]:
        page = pages.get(url)
        out.append(f"Source: {url} (page: {pages.state(url)})")
        given = quotes.get(key(url), [])
        out += [f'Quote given: "{q}"' for q in nearest_quotes(s["text"], given)]
        held = pages.tables.get(key(url))
        if held:
            own = [held[name] for name in (named or {}).get(key(url), []) if name in held]
            for row in nearest_tables(s["text"], own or list(held.values())):
                out.append(f"Counted by the program in that file, {row['id']}. Repeat it, and see that it counts what the sentence says "
                           f"(columns, filters, units, rows with totals), with: {row['command']}")
                out += [f"What it gave: <<<{row['text'][:TABLE_CHARS]}>>>", f"({'; '.join([row['counts'], *row['assumed'], *row['notes']])})"]
                if row["id"] in (said or {}):
                    out.append("The list of sources says of it: " + said[row["id"]])
            if page and page.get("table"):
                continue
        if page and page["state"] == "ok":
            count = PASSAGES if len(s["urls"]) < 3 else 1
            found = library("quotes").windows(plain(s["text"]), page["text"], count=count, max_chars=PASSAGE_CHARS)
            out += [f"Passage of the page: <<<{page['text'][a:z].strip()}>>>" for a, z, _score in sorted(found)]
    return "\n".join(out)


def nearest_quotes(text, given, most=3):
    """A source may hold ten quotes: those that share most words with the sentence, in the order of the list."""
    words = set(re.findall(r"\w{4,}|\d+", plain(text)))
    best = sorted(given, key=lambda q: -len(words & set(re.findall(r"\w{4,}|\d+", q.casefold()))))[:most]
    return [q for q in given if q in best]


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


def program_objections(text, rows, pages, groups):
    out = []
    cited = list(dict.fromkeys(u for s in rows for u in s["urls"]))
    wording = {"not-opened": "This page is cited, and it was not opened with the program.",
               "dead": "This page is cited, and it does not exist any more.",
               "blocked": "This page is cited, and it refused to be read."}
    for url in cited:
        if pages.state(url) != "ok":
            out.append(objection("program", citing(rows, url), wording.get(pages.state(url), "This page is cited, and it could "
                                 "not be read."), str((pages.get(url) or {}).get("reason") or ""), url))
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
    """The object of a checker's reply that holds the list `name`, whatever stands around it; ValueError if there is none."""
    reader, at, text = json.JSONDecoder(strict=False), 0, text or ""
    while (at := text.find("{", at)) >= 0:
        try:
            value, _end = reader.raw_decode(text, at)
        except (ValueError, RecursionError):
            at += 1
            continue
        if isinstance(value, dict) and isinstance(value.get(name), list):
            value[name] = [x for x in value[name] if isinstance(x, dict)]
            return value
        at += 1
    raise ValueError(f'no JSON object with the list "{name}" could be read')


def word(row, name):
    value = row.get(name)
    return value.strip() if isinstance(value, str) else ""


def sentence_ids(sentence, rows):
    """The statement that a refuter copied, exactly or nearly."""
    wanted = plain(sentence)
    if len(wanted) < 8:
        return []
    texts = [(s["id"], plain(s["text"])) for s in rows]
    held = [i for i, t in texts if wanted in t or (len(t) > 30 and t in wanted)]
    if held:
        return held[:4]
    score, best = max(((difflib.SequenceMatcher(None, wanted, t, autojunk=False).ratio(), i) for i, t in texts), default=(0, ""))
    return [best] if score >= 0.6 else []


FINDS = 8               # of each scout, new and confirming


def scout_objections(rows, pages, scouts):
    """What the scouts found that the draft lacks or that goes against it."""
    out = []
    for reply in scouts:
        for f in [f for f in reply["new"] if word(f, "point") and word(f, "url")][:FINDS]:
            against, sentence = f.get("against") is True, word(f, "sentence")
            ids = sentence_ids(sentence, rows) if against else []
            problem = ("This goes against the answer: " if against else "The answer lacks this: ") + word(f, "point")
            if against and sentence and not ids:
                problem += f' About: "{sentence}"'
            for name, said in (("why", "Why it matters"), ("kind", "Kind of source"), ("who_gains", "Who gains from it")):
                problem += f" {said}: {word(f, name).rstrip('.')}." if word(f, name) else ""
            note = quote_note(word(f, "url"), word(f, "quote"), pages) if pages.state(word(f, "url")) == "ok" else (
                "(the program has not read that page)")
            out.append(objection("scouts", ids, problem, note, word(f, "url"), word(f, "quote")))
    return out


def confirmations(rows, pages, scouts):
    """[{statements, sentence, url, origin, against_it}] of the finds that say the same as the draft. against_it: why the
    program does not count one as another origin, or empty."""
    given = [c for reply in scouts for c in [
        c for c in reply.get("confirms") or [] if isinstance(c, dict) and word(c, "sentence") and word(c, "url")][:FINDS]]
    if not given:
        return []
    cited = {key(u) for s in rows for u in s["urls"]}
    groups = [{key(u) for u in g["urls"]} for g in origins(rows + [{"id": "", "urls": [word(c, "url")]} for c in given], pages)]
    out, seen = [], set()
    for c in given:
        url, ids = word(c, "url"), sentence_ids(word(c, "sentence"), rows)
        if (key(url), tuple(ids)) in seen:
            continue
        seen.add((key(url), tuple(ids)))
        reason = ("its sentence is not in the draft" if not ids else "the draft cites that page" if key(url) in cited
                  else "the program has not read that page" if pages.state(url) != "ok"
                  else "its quote is not on that page" if not word(c, "quote") or quote_note(url, word(c, "quote"), pages)
                  else "it shares text with a page that the draft cites" if any(key(url) in g and g & cited for g in groups) else "")
        out.append({"statements": ids, "sentence": word(c, "sentence"), "url": url, "origin": word(c, "origin"), "against_it": reason})
    return out


def confirmations_text(found):
    """What the lead is told of them, which asks for no reply; empty when none counts."""
    good = [c for c in found if not c["against_it"]]
    return "\n".join(["FOR YOUR INFORMATION, WITHOUT A REPLY", "Readers who did not know your draft found the same in another origin. Use "
                      "it to judge how firm each sentence is; do not lengthen the answer for it."] + [
        f'- "{" ".join(c["sentence"].split())}" Also in {c["url"]} ({" ".join(c["origin"].split()) or "origin not told"})' for c in good]
    ) if good else ""


def quote_note(url, quote, pages):
    """What the program knows of a checker's own quote, so that an invented one is seen."""
    page = pages.get(url) if url and quote else None
    if not page or page["state"] != "ok":
        return ""
    finder = library("quotes")
    got = finder.find(quote, page["text"], repair_ratio=constants("quotes")["repair_ratio"])
    return "(the program did not find the reviewer's quote on that page)" if got.state == finder.NOT_FOUND else ""


def checker_objections(rows, pages, citations=(), refutation=None, gaps=None, known=()):
    """The objections of the three kinds of checker. known: the program's, so that an unreadable page is told once."""
    out, texts = [], {s["id"]: s for s in rows}
    told = {(i, key(o["url"])) for o in known if o["url"] for i in o["statements"]}
    wording = {"partly": "The source says something weaker, narrower or different.",
               "not-supported": "The source does not say it.", "contradicted": "The source says the opposite.",
               "unreadable": "Its page could not be read.", "needs-source": "It states a fact and has no source."}
    for r in (r for reply in citations for r in reply["results"]):
        verdict, sid, url, quote = (word(r, k) for k in ("verdict", "id", "url", "quote"))
        second = r.get("second_hand") is True and verdict in ("supported", "partly")
        if sid not in texts or (verdict not in wording and not second):
            continue
        if verdict == "unreadable" and any((sid, key(u)) in told for u in texts[sid]["urls"]):
            continue
        said = [wording[verdict]] if verdict in wording else []
        said += ["The page only reports what another document found, and that document could be cited."] if second else []
        out.append(objection("citations", [sid], " ".join(said + [word(r, "problem")]).strip(), quote_note(url, quote, pages), url,
                             quote))
    data = refutation or {}
    for o in sorted(data.get("objections") or [], key=lambda o: o.get("serious") is not True):
        ids, sentence = sentence_ids(word(o, "sentence"), rows), word(o, "sentence")
        problem = ("Serious. " if o.get("serious") is True else "") + word(o, "problem")
        if word(o, "change"):
            problem += " Proposed change: " + word(o, "change")
        if not ids and sentence:
            problem += f' About: "{sentence}"'
        if word(o, "problem") or word(o, "change"):
            out.append(objection("refuter", ids, problem, quote_note(word(o, "url"), word(o, "quote"), pages), word(o, "url"),
                                 word(o, "quote")))
    for o in data.get("interests") or []:
        if isinstance(o, dict) and word(o, "url") and word(o, "who_gains") and citing(rows, word(o, "url")):
            out.append(objection("refuter", citing(rows, word(o, "url")), "This source gains something from what it says; the reader "
                                 "should know it where the source is used. " + word(o, "who_gains"), "", word(o, "url")))
    for g in sorted((gaps or {}).get("gaps") or [], key=lambda g: g.get("serious") is not True):
        if word(g, "missing"):
            problem = ("Serious. " if g.get("serious") is True else "") + "Missing: " + word(g, "missing")
            out.append(objection("gaps", [], problem + (" Why it matters: " + word(g, "why_it_matters") if word(
                g, "why_it_matters") else ""), quote_note(word(g, "url"), word(g, "quote"), pages), word(g, "url"), word(g, "quote")))
    return out


def numbered(items):
    return [{"id": f"O-{n:02d}", **o} for n, o in enumerate(items, 1)]


def objections_text(items, rows):
    """The objections as the lead reads them: with the sentences, whose numbers it does not know."""
    texts, out = {s["id"]: s["text"] for s in rows}, []
    for o in items:
        out.append(o["id"])
        out += [f"Sentence: {texts[i]}" for i in o["statements"][:4] if i in texts]
        if len(o["statements"]) > 4:
            out.append(f"(and {len(o['statements']) - 4} sentences more)")
        out.append("Problem: " + o["problem"])
        out += [o["evidence"]] if o["evidence"] else []
        out += ["Page: " + o["url"]] if o["url"] else []
        out += [f'Quote of the reviewer: "{o["quote"]}"'] if o["quote"] else []
        out.append("")
    return "\n".join(out).rstrip()


# ---------------------------------------------------------------- the corrected answer

MARK = re.compile(r"^[ \t*#>`]*={3,}\s*OBJECTIONS\s*={3,}[ \t*`]*\r?$", re.M)
REPLY = re.compile(r"^[\s|*`-]*(O-\d+)[\s*`]*\|[\s*`]*(corrected|kept)[\s*`]*(?:\|\s*(.*?)\s*\|?)?\s*$", re.I)


def split_correction(reply):
    """(the answer, [{id, reply, reason}]) of the correction turn."""
    mark = MARK.search(reply)
    if mark:
        return reply[:mark.start()].strip("\r\n"), read_replies(reply[mark.end():])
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


def correction_fault(corrected, draft):
    """Why this text cannot take the place of the draft, or None."""
    if not corrected.strip():
        return "it is empty"
    if short_lines(lines_of(draft)) and not short_lines(lines_of(corrected)):
        return "it has lost the short answer"
    if source_lines(lines_of(draft)) and not source_lines(lines_of(corrected)):
        return "it has lost the list of sources"
    if len(corrected.split()) < 0.6 * len(draft.split()):
        return "it has less than 60% of the draft's words"
    return None


# ---------------------------------------------------------------- the final check

def places(text):
    """Where the program may write: {(start, end)} of the quotes of the list of sources, {end} of the links."""
    return ({(q["start"], q["end"]) for q in source_quotes(text)}, {end for _a, end, _u in links(text)})


class Stopped(Exception):
    """Raised by an opener when the person stops the program: the one fault that ends a check."""


def find_changes(text, pages, opener, language):
    """(changes, notes). opener(url) opens a page that is not in the store yet, or returns None when it may not."""
    withdrawn, unopened = NOTICES.get((language or "").lower()[:2], NOTICES["en"])
    changes, notes, tried = [], [], {}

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
                            "old": text[q["start"]:q["end"]], "new": withdrawn, "url": q["url"],
                            "why": FOLDED if folded else "not on the page"})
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
            where = "stands only in a folded part of its page, which the program does not show" if c["why"] == FOLDED else "is not on its page"
            out.append((c["url"], f"This quote {where}: {c['old']}", "The nearest passage of the page: " + " ".join(
                nearest(c["old"][1:-1], pages.get(c["url"])).split())))
        elif c.get("differs"):
            out.append((c["url"], f"The page says something else than this quote, in a figure or a negation: {c['old']}",
                        "The page's words, which will take its place: " + c["new"]))
    out += [(url, f"The program did no operation {name} on the file of this address.", "")
            for url, name in source_tables(text) if not pages.table(url, name)]
    out += [(url, "This link leads to the front page, a search or a category of a shop, not to one item. Put in its place the item's own "
             "page, opened with the program, with what that page says; or say there that it could not be opened. Leave it only where "
             "the list itself is the source of the fact.", "") for url in shop_lists if url not in [u for u, _problem, _evidence in out]]
    return [{"id": f"F-{n:02d}", "url": url, "problem": problem, "evidence": evidence}
            for n, (url, problem, evidence) in enumerate(dict.fromkeys(out), 1)]


def faults_text(found):
    return "\n\n".join("\n".join(filter(None, (f["id"], "Page: " + f["url"], f["problem"], f["evidence"]))) for f in found)


def repaired(text, edits, urls):
    """(the text with the author's edits, [{old, new, refused}]). An edit is taken only inside the lines that link to one of
    these addresses or belong to its entry in the list of sources; refused says why, or is None."""
    lines, wanted, own, allowed = lines_of(text), {key(u) for u in urls}, False, set()
    listed = source_lines(lines)
    for i, (_at, line) in enumerate(lines):
        here = {key(u) for _a, _z, u in (listed_links if i in listed else links)(line)}
        own = bool(here & wanted) if here or i not in listed or heading(line) else own
        if own:
            allowed.add(i)
    rows, taken = [], []
    for e in edits:
        old, new = (e.get(k) if isinstance(e.get(k), str) else "" for k in ("old", "new"))
        start = text.find(old)
        end = start + len(old)
        touched = {i for i, (at, line) in enumerate(lines) if at < end and start <= at + len(line)}
        refused = ("its words are not in the answer exactly once" if not old.strip() or text.count(old) != 1
                   else "it is outside the places that fail" if not touched <= allowed
                   else "it takes out or breaks a line of the text" if not touched <= listed and (not new.strip() or "\n" in new + old)
                   else "it overlaps another" if any(start < z and a < end for a, z, _new in taken) else None)
        rows.append({"old": old, "new": new, "refused": refused})
        if not refused:
            taken.append((start, end, new))
    for start, end, new in sorted(taken, reverse=True):
        text = text[:start] + new + text[end:]
    return text, rows


def apply(text, changes):
    """The text with the changes; ValueError if one is outside its place, overlaps another or misreads the text."""
    quotes, ends = places(text)
    out, at = [], 0
    for c in changes:
        start, end = c["start"], c["end"]
        right = {"page": start == end and end in ends, "quote-withdrawn": (start, end) in quotes,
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
