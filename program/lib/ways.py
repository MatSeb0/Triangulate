"""Two of the three other ways to a page that may be closed to programs (the third, the extract of a search engine, is in web.py):

- the official interface that its site opens for programs, without an account. It is asked first, in place of the page: what a person
  opens, and an answer links, is the page; its words come from the interface;
- of a study, the free copies that its author, its journal or an official archive publish. Here is only what names the study in an
  address; apis.py asks the open index OpenAlex for them.

Neither passes a block: no login, payment, refusal or check for people is gone round, and no mirror, cache or archive of a closed page is
asked for. An interface is three things: the form of the addresses that it serves, its entry in reach-registry.json (hosts, calls, pace,
terms) and a function that gives a Found, CLOSED when who wrote it shows it only to people with an account, or None when the interface does
not have it: then the page is opened as any other.

An interface of WITH_KEY is asked only when its key is there, and then it is the only way: the terms of its service forbid who uses the key to
read the page by program. So what it does not have, and its failures, are told as the reason for which the page is closed, and neither the page
nor a copy of an archive is asked for. Without the key the page is opened as any other."""

from __future__ import annotations

import contextlib
import html
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import parse_qs, unquote, urlsplit

import apis
import connect
import datafiles
import source_europe_pmc
import source_eurlex
import source_pubmed
import source_stackexchange
import source_youtube
import urls

# Of the interface of Stack Exchange: a question with its words, its answers and the comments of all, in one call. It was made with
# its /filters/create, and does not expire.
STACK_FILTER = "!fuWTbB.sfI8ehW3LDK7mVM*-iQu.GQtdMX9"
# Of the interface of YouTube: what is asked of each comment, which is not who wrote it.
COMMENTS = "items/snippet(totalReplyCount,topLevelComment/snippet(textDisplay,likeCount,publishedAt,authorChannelId))"
CLOSED = "login-wall"
NOT_PUBLIC = "not-public"
YOUTUBE = frozenset(("youtube.com", "youtu.be", "yt.be", "youtube-nocookie.com", "youtubekids.com", "youtubeeducation.com"))
BY_KEY = "read-only-by-its-interface"         # a page that is no video, as a channel, when there is a key
UNANSWERED = "interface-"                        # and the outcome: why an interface of WITH_KEY did not answer
# Those with a key, which the key_env of the entry names, and the module that says how it travels.
WITH_KEY = {"youtube-videos": source_youtube}
# Of these a 401 or 403 is, as a rule, about the post that was asked for, as one that its author protects, and not about who asks.
ONE_BY_ONE = frozenset(("x-oembed",))
ONLY_ACCOUNTS = "!no-unauthenticated"            # the mark of who asks Bluesky not to be shown to readers without an account
# The languages of EUR-Lex: the code of its addresses and the one of its repository.
LANGUAGES = dict(pair.split(":") for pair in (
    "BG:BUL CS:CES DA:DAN DE:DEU EL:ELL EN:ENG ES:SPA ET:EST FI:FIN FR:FRA GA:GLE HR:HRV HU:HUN IT:ITA LT:LIT LV:LAV MT:MLT NL:NLD "
    "PL:POL PT:POR RO:RON SK:SLK SL:SLV SV:SWE").split())
_ELI = re.compile(r"/eli/(reg|dir|dec)[a-z_]*/([0-9]{4})/([0-9]{1,5})(?:/(?:oj|([0-9]{4})-([0-9]{2})-([0-9]{2})))?(?:/([a-z]{3}))?/?\Z")

_ADDRESS = re.compile(r"https?://[^\s<>\"]+")
_ACCOUNT = re.compile(r"https?://(?:www\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/?\Z")
_CARRIED = re.compile(r"(?:https?:/+|/[0-9]{14}(?:[a-z]{2}_)?/(?!https?:))([\w.-]+)", re.IGNORECASE)     # the host of an address inside another one
_ENDS = re.compile(r"\A(?:https?://)?(?:www\.)?|/\Z")        # what an address may lack when it is shown

# What names a study in the address of a publisher, and what is added to it there.
_DOI = re.compile(r"[/=](10\.[0-9]{4,9}/[^?&#\s]+)")
_FORM = re.compile(r"(?:/(?:full|abstract|abs|pdf|epdf|ampdf|pdfdirect|epub|xml|html|fulltext|summary|meta|metrics|references|figures|tables"
                   r"|media|suppinfo|suppl_file|attachment|peer-review)(?:/.*)?|(?:_reference)?\.(?:full-text|full|e?pdf(?:\+html)?|html|abstract))+\Z")
_ADDED = (
    (_FORM, ""),
    (re.compile(r"\A(10\.(?:1101|64898)/[0-9.]*[0-9]).*"), r"\1"),              # bioRxiv and medRxiv: the version, and what is shown of it
    (re.compile(r"\A(10\.1371/.+)\.[egst][0-9]{3}\Z"), r"\1"),                 # PLOS: a formula, a figure, a table or a file
)
# Oxford and the other journals of its platform: the number of the page, and its title or its file.
_NUMBERED = re.compile(r"/(?:[a-z]+-)?article(?:-[a-z]+)?/doi/10\.")
_NUMBER = re.compile(r"\A(10\.[0-9]{4,9}/.+)/[0-9]{5,9}(?:/[^/]*)?\Z")
_PII = re.compile(r"(?:/(?:PII)?|[?&]pii=)(S[0-9]{4}-?[0-9]{3}[0-9X]\(?[0-9]{2}\)?[0-9]{5}-?[0-9X])(?![0-9A-Za-z])")
_BY_FORM = (
    (re.compile(r"https?://(?:www\.)?nature\.com/articles/([a-z0-9][\w.-]+)"), "doi", "10.1038/%s"),
    (re.compile(r"https?://(?:papers\.|www\.)?ssrn\.com/.*?abstract(?:_?id)?=([0-9]{1,9})", re.IGNORECASE), "doi", "10.2139/ssrn.%s"),
    (re.compile(r"https?://(?:pubmed\.ncbi\.nlm\.nih\.gov|www\.ncbi\.nlm\.nih\.gov/pubmed|europepmc\.org/(?:article|abstract)/med)/"
                r"([0-9]{1,9})(?:[/?]|\Z)", re.IGNORECASE), "pmid", "%s"),
    (re.compile(r"https?://europepmc\.org/(?:articles?|abstract)/(?:PMC/)?PMC([0-9]{1,9})(?:[/?]|\Z)", re.IGNORECASE), "pmcid", "PMC%s"),
)


@dataclass(frozen=True)
class Found:
    """What an interface has of an address: its words as HTML, or the address where they stand."""

    note: str                                    # what of the page this is, for who reads it
    body: str = ""
    title: str = ""
    day: str | None = None
    address: str | None = None


def interface(address: str) -> tuple | None:
    """(name of its entry, question) of the official interface for an address, or None. question(client, calls) gives an ApiResult
    whose only item, if any, is a Found, or the reason for which the page is closed."""
    for form, name, read in INTERFACES:
        match = form.match(address)
        if match is not None:
            return name, lambda client, calls: _asked(client, calls, name, read, match)
    return None


def closed_by_key(env, address: str, copies: bool = True) -> bool:
    """True for a page of YouTube, or a copy of one in any archive, when there is a key of its interface: whoever uses it may not read the
    pages by program. copies: False for the request of a source, whose address holds the words that are searched."""
    if not env.has_env(source_youtube.KEY_ENV):
        return False
    hosts = [urls.host((urls.archived_original(address) or (address,))[0]) or ""]
    if copies:
        parts = urlsplit(address)
        carried = [parts.path, *parse_qs(parts.query).get("url", ())]
        hosts += [host.lower() for text in carried for host in _CARRIED.findall(unquote(unquote(text)))]
    return any(urls.site(host) in YOUTUBE or host == "youtube.googleapis.com" for host in hosts)


def _asked(client, calls: apis.Budget, name: str, read, match: re.Match) -> apis.ApiResult:
    entry = next(entry for entry in datafiles.load("reach-registry", home=client.env.home)["entries"] if entry["id"] == name)
    module = WITH_KEY.get(name)
    if module is not None and not client.env.has_env(entry["key_env"]):
        return apis._result("ok")
    try:
        found = read(connect._Ask(client, calls, connect.Source(name, entry, module, (entry["layer"],)), None), match)
    except connect.Stop as stop:
        failed = stop.result
    except (AttributeError, LookupError, TypeError, ValueError):     # an answer of another form
        failed = apis._result("invalid-body")
    else:
        return apis._result("ok", [found] if found is not None else [])
    if module is None:
        return failed
    if failed.outcome in ("refused", "rate-limited"):
        calls.close()
    return apis._result("ok", [UNANSWERED + failed.outcome])


def paragraphs(text: str) -> str:
    """Plain text as HTML, with its lines and its addresses."""
    whole = ""
    for line in filter(None, map(str.strip, text.splitlines())):
        parts, at = [], 0
        for one in _ADDRESS.finditer(line):
            parts += [html.escape(line[at:one.start()]), '<a href="{0}">{0}</a>'.format(html.escape(one.group(0)))]
            at = one.end()
        whole += "<p>%s</p>" % "".join([*parts, html.escape(line[at:])])
    return whole


# ---------------------------------------------------------------- one function for each interface


def _record(ask, match: re.Match) -> Found | None:
    number = match.group(1)
    text = ask("record", {"db": "pubmed", "id": number, "rettype": "abstract", "retmode": "text"}, form="text")
    if re.search(r"^PMID: %s\b" % number, text, re.MULTILINE) is None:
        return None
    blocks = [" ".join(block.split()) for block in re.split(r"\n[ \t]*\n", text.strip())]
    body = "".join("<p>%s</p>" % html.escape(block) for block in blocks)
    free = re.search(r"^PMCID: PMC([0-9]+)", text, re.MULTILINE)
    if free is not None:
        body += '<p>The whole study, free: <a href="{0}">{0}</a></p>'.format(apis.CENTRAL % free.group(1))
    return Found("the record of the study in PubMed, with its abstract, not the study", body, blocks[1] if len(blocks) > 1 else "",
                 _stated(blocks[0]))


def _stated(citation: str) -> str | None:
    """The day, month or year in "1. J Appl Physiol (1985). 2012 Jun 4;112(6):2205-12.", as the journal states it."""
    found = re.search(r"\. ([0-9]{4}(?: [^;:.]*)?)[;:.]", citation)
    return source_pubmed._day(found.group(1)) if found is not None else None


def _preprint(ask, match: re.Match) -> Found | None:
    """The record of a preprint, or of a paper, in Europe PMC, whose pages ask for a check for people."""
    kind, number = (part.upper() for part in match.groups())
    answer = ask("search", {"query": "EXT_ID:%s AND SRC:%s" % (number, kind), "format": "json", "resultType": "core"})
    row = next((row for row in connect.rows(answer, "resultList", "result") if row.get("id") == number and row.get("source") == kind), None)
    if row is None:
        return None
    where = row.get("bookOrReportDetails") if isinstance(row.get("bookOrReportDetails"), dict) else {}
    facts = [row.get("title"), row.get("authorString"), where.get("publisher"), row.get("firstPublicationDate"), row.get("license")]
    marks = _marks(row)
    said = "<p>MARKED IN EUROPE PMC: %s</p>" % html.escape(marks) if marks else ""
    said += "".join("<p>%s</p>" % html.escape(source_europe_pmc.plain(fact)) for fact in facts if isinstance(fact, str))
    if isinstance(row.get("abstractText"), str):
        said += "<h2>Abstract</h2><p>%s</p>" % html.escape(source_europe_pmc.plain(row["abstractText"]))
    copies = row.get("fullTextUrlList") if isinstance(row.get("fullTextUrlList"), dict) else {}
    free = [one["url"] for one in copies.get("fullTextUrl") or [] if isinstance(one, dict) and one.get("availability") in ("Free", "Open access") and str(
        one.get("url")).startswith(("http://", "https://"))]
    said += "".join('<p>The whole study, free: <a href="{0}">{0}</a></p>'.format(html.escape(url)) for url in dict.fromkeys(free[:5]))
    return Found("the record of the study in Europe PMC, with its abstract, not the study" + (". MARKED: " + marks if marks else ""), said, source_europe_pmc.plain(row.get("title")) or "",
                 connect._day(row.get("firstPublicationDate")))


def _marks(row: dict) -> str:
    """That the study was retracted, withdrawn or put in doubt, in the words of the record."""
    kinds, notes = ((row.get(name) if isinstance(row.get(name), dict) else {}).get(inside) for name, inside in (
        ("pubTypeList", "pubType"), ("commentCorrectionList", "commentCorrection")))
    said = [kind for kind in (kinds if isinstance(kinds, list) else [kinds]) if isinstance(kind, str)]
    said += [": ".join(str(note[part]) for part in ("type", "reference") if note.get(part)) for note in (notes if isinstance(notes, list) else [])
             if isinstance(note, dict)]
    return "; ".join(connect._line(one, 300) or "" for one in said if re.match(r"(?i)(partial )?(retract|withdraw|removal|expression of concern)", one))


def _question(ask, match: re.Match) -> Found | None:
    site, number = match.groups()
    answer, _stop = source_stackexchange.paced(ask, "question", {"site": site, "filter": STACK_FILTER}, number)
    rows = connect.rows(answer, "items")
    if not rows:
        return None
    replies = sorted((row for row in rows[0].get("answers") or [] if isinstance(row, dict)),
                     key=lambda row: (row.get("is_accepted") is not True, -_votes(row)))
    posts = [_post("Question", rows[0])] + [
        _post("Answer accepted by who asked," if row.get("is_accepted") is True else "Answer", row) for row in replies]
    return Found("the question with its answers and comments", "".join(posts), html.unescape(rows[0]["title"]),
                 source_stackexchange._day(rows[0].get("creation_date")))


def _votes(row: dict) -> int:
    return row["score"] if type(row.get("score")) is int else 0


def _post(what: str, row: dict) -> str:
    """The words of one post after who wrote them, when and how they were voted; then its comments."""
    said = "<h2>%s</h2>%s" % (_by(what, row), _words(row))
    for note in row.get("comments") or []:
        if isinstance(note, dict):
            said += "<p>%s: %s</p>" % (_by("Comment", note), _words(note))
    return said


def _by(what: str, row: dict) -> str:
    owner = row.get("owner") if isinstance(row.get("owner"), dict) else {}
    parts = ["%s by %s" % (what, html.unescape(str(owner.get("display_name") or "somebody"))),
             source_stackexchange._day(row.get("creation_date")), "score %d" % _votes(row), row.get("content_license")]
    return html.escape(", ".join(str(part) for part in parts if part))


def _words(row: dict) -> str:
    return row["body"] if isinstance(row.get("body"), str) else ""


def _post_of_x(ask, match: re.Match) -> Found | None:
    user, number = match.groups()
    answer = ask("post", {"url": "https://x.com/%s/status/%s" % (user or "i", number), "omit_script": "true"})
    days = re.findall(r">([A-Z][a-z]+ [0-9]{1,2}, [0-9]{4})</a>", answer["html"])
    account = _ACCOUNT.match(str(answer.get("author_url")))      # X finds a post by its number: the address may name another account, or none
    return Found("this post alone, neither its thread nor its replies nor what it quotes; a long one is cut", answer["html"],
                 "%s%s on X" % (html.unescape(answer["author_name"]), " (@%s)" % account.group(1) if account is not None else ""),
                 datetime.strptime(days[-1], "%B %d, %Y").date().isoformat() if days else None)


def _post_of_bluesky(ask, match: re.Match) -> Found | str | None:
    """A post, those that it answers and those that answer it."""
    thread = ask("thread", {"uri": "at://%s/app.bsky.feed.post/%s" % match.groups(), "depth": 4, "parentHeight": 20})["thread"]
    if not _for_all(thread["post"]):
        return CLOSED
    before, one = [], thread.get("parent")
    while isinstance(one, dict) and "post" in one:
        before.insert(0, _said("Before it in its thread", one, one.get("parent")))
        one = one.get("parent")
    answers, left = [], [(one, thread) for one in thread.get("replies") or []]
    while left:
        one, answered = left.pop(0)
        if isinstance(one, dict) and "post" in one:
            answers.append(_said("Answer", one, answered))
            left[:0] = [(reply, one) for reply in one.get("replies") or []]
    return Found("the post with its thread and its answers; the thread may go deeper than what is given",
                 "".join([*before, _said("The post", thread, thread.get("parent")), *answers]), "%s on Bluesky" % _who(thread["post"]),
                 _day_of(thread["post"]["record"]))


def _for_all(post: dict) -> bool:
    """False too for a post whose marks cannot be read."""
    try:
        return ONLY_ACCOUNTS not in {mark["val"] for of in (post, post["author"]) for mark in of.get("labels") or []}
    except (AttributeError, KeyError, TypeError):
        return False


def _who(post: dict) -> str:
    return ("%s (@%s)" % (post["author"].get("displayName") or "", post["author"]["handle"])).strip()


def _day_of(record: dict) -> str:
    return str(record.get("createdAt"))[:10]


def _said(what: str, place: dict, answered: object) -> str:
    """The post of a place in the thread, after who wrote it and whom it answers; nothing when it is not for all. answered: the place of the
    post that it answers, if there is one."""
    post = place["post"]
    if not _for_all(post):
        return ""
    to = ""
    if answered or post["record"].get("reply"):
        shown = isinstance(answered, dict) and "post" in answered and _for_all(answered["post"])
        to = ", in answer to " + (_who(answered["post"]) if shown else "a post that is not shown")
    return "<h2>%s</h2>%s" % (html.escape("%s, by %s%s, %s, likes: %s" % (
        what, _who(post), to, _day_of(post["record"]), post.get("likeCount") or 0)), _told(post))


def _told(post: dict) -> str:
    """The words of a post, what its images are said to show, the page that it links and, at the end, the post that it quotes."""
    embed = post["record"].get("embed") or {}
    media, quoted = embed.get("media") or embed, embed.get("record") or {}
    parts = [_with_links(post["record"])]
    parts += ["Image: " + html.escape(image["alt"]) for image in media.get("images") or media.get("items") or [] if image.get("alt")]
    if media.get("video") and media.get("alt"):
        parts.append("Video: " + html.escape(media["alt"]))
    page = media.get("external") or {}
    if page.get("uri"):
        parts.append('It links to: {0} <a href="{1}">{1}</a>'.format(html.escape(page.get("title") or ""), html.escape(page["uri"])))
    # Beside images, the address of the quoted post and its view stand one level deeper.
    address, view = str((quoted.get("record") or quoted).get("uri") or ""), (post.get("embed") or {}).get("record") or {}
    view, more = view if "author" in view else view.get("record") or {}, ""
    if address and "/app.bsky.feed.post/" not in address:
        parts.append("It shows a list, a feed or the like, which is not given here.")
    elif address and _for_all(view) and isinstance(view.get("value"), dict):
        whole = dict(view, record=view["value"], embed=next(iter(view.get("embeds") or []), None))
        parts.append(html.escape("It quotes a post by %s, %s:" % (_who(whole), _day_of(whole["record"]))))
        more = _told(whole)
    elif address:
        parts.append("It quotes a post that is not shown.")
    return "".join("<p>%s</p>" % part.replace("\n", "</p><p>") for part in parts if part) + more


def _with_links(record: dict) -> str:
    """The words of a post as HTML. Bluesky cuts the addresses that it shows: the whole one goes beside."""
    raw, said, at, links = str(record.get("text") or "").encode("utf-8", "replace"), "", 0, []
    with contextlib.suppress(AttributeError, LookupError, TypeError):         # each application writes its own
        links = sorted((mark["index"]["byteStart"], mark["index"]["byteEnd"], what["uri"]) for mark in record.get("facets") or []
                       for what in mark["features"] if str(what.get("uri")).startswith(("http://", "https://")))
    for start, end, address in links:
        try:
            before, words = raw[at:start].decode(), raw[start:end].decode()
        except UnicodeDecodeError:                                            # its places are not those of this text
            continue
        if at <= start < end <= len(raw):
            link = '<a href="%s">' % html.escape(address)
            whole = _ENDS.sub("", words) == _ENDS.sub("", address)
            said += html.escape(before) + (link + html.escape(words) + "</a>" if whole else "%s (%s</a>)" % (
                html.escape(words), link + html.escape(address)))
            at = end
    return said + html.escape(raw[at:].decode())


def _law(ask, match: re.Match) -> Found | None:
    named = _law_of(match.string)
    if named is None:
        return None
    text = source_eurlex.NUMBER % (source_eurlex.TEXT % named[0])
    asked = source_eurlex.ENGLISH.replace("/ENG>", "/%s>" % named[1])
    for language in dict.fromkeys((asked, source_eurlex.ENGLISH)):
        found = source_eurlex._documents(ask, text, language, "[0-9]")
        if found:
            what, day = _which_text(named[0], found[0]["date"])
            return Found("%s, from the open repository of the same office%s" % (
                what, "" if language == asked else ", in English: the language of that page is not there"), day=day or None, address=found[0]["url"])
    return None


def _which_text(number: str, day: str) -> tuple[str, str]:
    """What the text of a document is, by its CELEX number and its day, and the day of that text. The page of EUR-Lex tells what became of an
    act; its text does not."""
    act, _, version = number.partition("-")
    if version:
        day = "%s-%s-%s" % (version[:4], version[4:6], version[6:])
        what = "the consolidated text of " + day
    else:
        what = "the text of the %s%s" % ("act as first published" if act[0] == "3" else "document", ", of " + day if day else "")
    return what + (" (it does not tell whether it is in force or was changed later)" if act[0] in "01234" else ""), day


def _law_of(address: str) -> tuple[str, str] | None:
    """(CELEX number, language) of the document whose text a page of EUR-Lex shows, or None."""
    parts = urlsplit(address)
    page = re.match(r"/legal-content/([A-Za-z]{2})/(?:TXT|ALL|AUTO)(?:/|\Z)", parts.path)
    if page is not None:
        kind, _, number = (parse_qs(parts.query).get("uri") or [""])[0].partition(":")
        number, language = number.upper() if kind.upper() == "CELEX" else "", LANGUAGES.get(page.group(1).upper(), "ENG")
    else:
        eli = _ELI.match(parts.path)
        if eli is None:
            return None
        kind, year, serial, *day, language = eli.groups()
        number = "%s%s%s%04d%s" % ("0" if day[0] else "3", year, {"reg": "R", "dir": "L", "dec": "D"}[kind], int(serial),
                                   "-" + "".join(day) if day[0] else "")
        language = language.upper() if language and language.upper() in LANGUAGES.values() else "ENG"
    return (number, language) if source_eurlex._CELEX.match(number) else None


def _video(ask, match: re.Match) -> Found | str:
    """A video of YouTube: its facts, its description and its first comments. What is said in it, the interface gives only to its author."""
    number = match.group(1)
    row = next((row for row in connect.rows(ask("video", {"part": source_youtube.PARTS, "id": number}), "items") if row.get("id") == number), None)
    if row is None:
        return NOT_PUBLIC
    if source_youtube.for_accounts(row):
        return CLOSED
    about, told = row["snippet"], source_youtube.facts(row)
    note, comments = _comments(ask, number, row)
    return Found("the facts and the description of the video, not what is said in it; " + note,
                 paragraphs(told[0].upper() + told[1:]) + paragraphs(about["description"]) + comments, about["title"], about["publishedAt"][:10])


def _comments(ask, number: str, row: dict) -> tuple[str, str]:
    """What is said of the comments of a video, and those that YouTube puts first. The names of who wrote them are not even asked for, only
    whether it was the channel of the video. When they are closed YouTube counts 0, as when there are none, and refuses to give them: a
    refusal about that video and not about who asks."""
    count, most = int((row.get("statistics") or {}).get("commentCount") or 0), ask.calls.max_calls
    try:
        threads = connect.rows(ask("comments", {"part": "snippet", "videoId": number, "order": "relevance", "maxResults": 100,
                                                "textFormat": "plainText", "fields": COMMENTS}), "items")
    except connect.Stop as stop:
        if ask.answered is not None and b'"commentsDisabled"' in ask.answered.body:
            ask.calls.max_calls = most
            return "its comments are closed", "<p>Its comments are closed.</p>"
        if stop.result.outcome == "rate-limited":
            ask.calls.close()
        return "its comments did not come (%s)" % stop.result.outcome, ""
    except (AttributeError, LookupError, TypeError):
        return "its comments did not come (invalid-body)", ""
    told = list(filter(None, (_comment(one, row["snippet"].get("channelId")) for one in threads)))
    if not told:
        return "no comment came, and YouTube counts {:,}".format(count), "" if count else "<p>It has no comments.</p>"
    return "%d of its %s comments, those that YouTube puts first (it counts the answers to them too, which are not here)" % (
        len(told), "{:,}".format(count)), "".join(told)


def _comment(thread: dict, channel: object) -> str:
    try:
        one = thread["snippet"]["topLevelComment"]["snippet"]
        by = "Comment by the channel of the video" if channel and (one.get("authorChannelId") or {}).get("value") == channel else "Comment"
        return "<h2>%s, %s, likes: %d, answers: %d</h2>%s" % (by, html.escape(one["publishedAt"][:10]), one.get("likeCount") or 0,
                                                              thread["snippet"].get("totalReplyCount") or 0, paragraphs(one["textDisplay"]))
    except (AttributeError, KeyError, TypeError):
        return ""


INTERFACES = (
    (re.compile(r"https?://(?:pubmed\.ncbi\.nlm\.nih\.gov|www\.ncbi\.nlm\.nih\.gov/pubmed)/([0-9]{1,9})/?(?:\?|\Z)"),
     "ncbi-eutilities", _record),
    (re.compile(r"https?://(?:www\.)?europepmc\.org/(?:article|abstract)/(PPR|MED)/((?:PPR)?[0-9]{1,9})/?(?:\?|\Z)", re.IGNORECASE),
     "europe-pmc", _preprint),
    (re.compile(r"https?://(?:www\.)?(?!(?:api|chat|data|area51)\.)((?:[a-z0-9-]+\.)*(?:stackexchange|stackoverflow|superuser|serverfault"
                r"|askubuntu)\.com|(?:meta\.)?mathoverflow\.net)/q(?:uestions)?/([0-9]{1,10})(?:[/?]|\Z)"),
     "stack-exchange-api", _question),
    (re.compile(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/(?:i/web|([A-Za-z0-9_]{1,15}))/status(?:es)?/([0-9]{1,20})(?:[/?]|\Z)"),
     "x-oembed", _post_of_x),
    (re.compile(r"https?://bsky\.app/profile/([A-Za-z0-9._:-]{3,250})/post/([A-Za-z0-9._~:-]{1,512})/?(?:\?|\Z)"), "bluesky-public", _post_of_bluesky),
    (re.compile(r"https?://(?:eur-lex\.europa\.eu/legal-content/[A-Za-z]{2}/(?:TXT|ALL|AUTO)|(?:eur-lex|data)\.europa\.eu/eli/(?:reg|dir|dec)[a-z_]*)"
                r"(?:/|\Z|\?)"),
     "eur-lex", _law),
    # The form that urls.doc_url gives to every address of a video.
    (re.compile(r"https://www\.youtube\.com/watch\?v=([A-Za-z0-9_-]{11})\Z"), "youtube-videos", _video),
)


# ---------------------------------------------------------------- what names a study


def study(address: str | None) -> tuple[str, str] | None:
    """What names the study of an address: ("doi", DOI), ("pmid" or "pmcid", its number in PubMed or PubMed Central) or ("pii", the
    number that Elsevier gives it), or None."""
    if not address:
        return None
    parts = urlsplit(address)
    whole = unquote(parts.path + ("?" + parts.query if parts.query else ""))
    found = _DOI.search(whole)
    if found is not None:
        number = found.group(1).rstrip("/")
        for added, kept in _ADDED + (((_NUMBER, r"\1"),) if parts.hostname == "academic.oup.com" or _NUMBERED.search(whole) else ()):
            number = added.sub(kept, number)
        number = urls.doi(number)
        return ("doi", number) if number is not None else None
    for form, kind, name in _BY_FORM:
        found = form.match(address)
        if found is not None:
            return kind, name % _FORM.sub("", found.group(1))
    found = _PII.search(whole)
    return ("pii", re.sub(r"[()-]", "", found.group(1))) if found is not None else None
