"""Which cited pages may be copies of one another, by the text that they share.

- Heading lines and lines of fewer than five words are left out. So is a template line: one that stands in two or more pages of
  the same site that are not copies of each other. Two pages of one site are copies when more than half of the lines of each one,
  and more than half of their words, stand in the other.
- A licence, copyright, cookie or privacy notice is no shared passage: unrelated sites print the same one.
- What links two pages: the same quoted passage, the same sentence with a figure, or long runs of the same words. Linked pages
  form one group.
"""

from __future__ import annotations

import hashlib
import re

import facts
import quotes
import textcache

# A line of fewer words is not content (boilerplate rule of this step).
MIN_LINE_WORDS = 5
_QUOTED = re.compile('["“„«‹「『]'
                     '([^"“”„«»‹›「」『』\\n]{1,2000})'
                     '["”“»›」』]')
_SENTENCE_BREAK = re.compile("(?<=[.!?…])\\s+|(?<=[。！？])")
# A sentence in the voice of a legal notice: licence, copyright, cookies, privacy. Unrelated sites print the
# same one, so it shows no common origin. Each form starts as a page speaks of itself or to its reader; news and rules
# about such matters do not. In doubt a sentence is no notice: a false second origin is worse than a missed one.
_LICENCE = r"(?:creative commons|cc[ -]by|cc0|open government licen|gnu |apache licen|mit licen)"
_NOTICE = re.compile("|".join((
    r"^(?:(?:unless|except)\b[^,]{0,60}, )?(?:this|the|all) (?:[\w-]+ ){0,3}?(?:article|work|content|contents|document"
    r"|documentation|page|site|website|text|material|publication|chapter|book|paper|program|software)"
    r" (?:is|are) (?:[\w-]+ ){0,3}under (?:[\w-]+ ){0,5}?" + _LICENCE,
    r"^licen[sc]ed under the (?:[\w-]+ ){0,3}?" + _LICENCE,
    r"^to view a copy of this licen[cs]e\b",
    r"^(?:los contenidos|(?:todo )?el contenido|est[ea] (?:art[ií]culo|trabajo|sitio|obra|p[aá]gina)) (?:se publican?|est[aá]n?)"
    r" .{0,30}\blicencia (?:de )?" + _LICENCE,
    r"^(?:cet article|cette [oœ]uvre|ce document) est .{0,40}\blicence " + _LICENCE,
    r"^(?:este artigo|este trabalho|esta obra) est[aá] .{0,40}\blicen[cç]a " + _LICENCE,
    r"^(?:dieser artikel|dieses werk) ist .{0,40}" + _LICENCE,
    r"^(?:questo articolo|quest['’]opera) [eè] .{0,50}\blicenza " + _LICENCE,
    r"^(?:copyright )?(?:©|\(c\)) ?[12][0-9]{3}\b", r"^copyright [12][0-9]{3} (?:by|the authors?)\b",
    r"\b(?:all rights reserved|todos los derechos reservados|todos os direitos reservados|tous droits r[eé]serv[eé]s"
    r"|alle rechte vorbehalten|tutti i diritti riservati)\W*$",
    r"^permission to make digital or hard copies\b", r"^permission is hereby granted\b",
    r"^(?:we|this (?:web)?site|our (?:web)?site) uses? (?:\w+ ){0,3}cookies\b",
    r"^by (?:clicking|continuing|using)\b.{0,80}\byou (?:agree|consent|accept)\b.{0,60}\bcookies\b",
    r"^(?:(?:este sitio(?: web)?|esta (?:web|p[aá]gina)) )?(?:usamos|utilizamos|utiliza|usa) cookies\b",
    r"^al (?:continuar|seguir) navegando\b.{0,40}\bacepta\b.{0,30}\bcookies\b",
    r"^(?:nous utilisons|ce site utilise) des cookies\b", r"^este site (?:usa|utiliza) cookies\b",
    r"^(?:wir|diese (?:webseite|website|seite)) (?:verwenden|verwendet|nutzen|nutzt) cookies\b",
    r"^(?:utilizziamo|questo sito (?:web )?(?:utilizza|usa)) (?:i )?cookie\b",
    r"^we (?:process|collect|store|keep|use|handle) your personal (?:data|information)\b",
    r"^the information you (?:give|provide)(?: to)? us is (?:handled|processed|stored|kept)\b")))
# Words of a sentence that reports what others say or did: news, whatever its opening.
_REPORTED = re.compile(r"\b(?:said|says|told|ruled|fined|found|reported|according to|dijo|seg[uú]n (?:el|la|los|las)"
                       r" (?:informe|estudio|agencia|tribunal|auditor[ií]a))\b")


# ---------------------------------------------------------------- pure helpers

def _norm(text: object) -> str:
    # Normalized, case-folded text with single spaces (the quote normalization of the quotes module).
    if not isinstance(text, str) or not text:
        return ""
    return " ".join(quotes.normalize(text)[0].casefold().split())


def _digest(text: str) -> bytes:
    return hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=12).digest()


def line_key(line: object) -> str:
    """The key under which a line is compared for boilerplate: single spaces, case folded ("" for no text)."""
    return " ".join(line.split()).casefold() if isinstance(line, str) else ""


def boilerplate_free(pages: dict, *, min_words: int = MIN_LINE_WORDS, keep: frozenset | set = frozenset()) -> dict:
    """doc_id -> content lines, from doc_id -> (site, lines): heading lines, lines of fewer than min_words
    words and template lines are removed. A template line occurs in two or more documents of one site that
    are not copies of each other (more than half of the content lines of each, and of their words, stand in
    the other); it is
    removed from every document, on every site. Line keys in keep (line_key) are never template lines."""
    keyed: dict = {}
    candidates: dict = {}
    size: dict = {}         # line key -> words of the line
    for doc_id, (_site, lines) in pages.items():
        own = [line_key(line) for line in lines]
        keyed[doc_id] = own
        candidates[doc_id] = {key for line, key in zip(lines, own)
                              if key and textcache.heading_level(line) == 0 and len(quotes.words(line)) >= min_words}
        for line, key in zip(lines, own):
            if key in candidates[doc_id] and key not in size:
                size[key] = len(quotes.words(line))
    total = {doc_id: sum(size[key] for key in keys) for doc_id, keys in candidates.items()}
    holders: dict = {}
    for doc_id in sorted(pages):
        site = pages[doc_id][0]
        for key in candidates[doc_id]:
            holders.setdefault((site, key), []).append(doc_id)
    # Copies of one document on one site count as one document (union-find over the copy pairs).
    unit = {doc_id: doc_id for doc_id in pages}

    def root(doc_id: str) -> str:
        while unit[doc_id] != doc_id:
            unit[doc_id] = unit[unit[doc_id]]
            doc_id = unit[doc_id]
        return doc_id

    shared: dict = {}
    for (_site, key), members in holders.items():
        for i, a in enumerate(members):
            for b in members[i + 1:]:
                lines_, words_ = shared.get((a, b), (0, 0))
                shared[(a, b)] = (lines_ + 1, words_ + size[key])
    for (a, b), (common, words) in shared.items():
        if (2 * common > max(len(candidates[a]), len(candidates[b]))
                and 2 * words > max(total[a], total[b])):
            ra, rb = root(a), root(b)
            if ra != rb:
                unit[max(ra, rb)] = min(ra, rb)
    template = {key for (_site, key), members in holders.items()
                if key not in keep and len({root(doc_id) for doc_id in members}) > 1}
    content: dict = {}
    for doc_id, (_site, lines) in pages.items():
        content[doc_id] = [line for line, key in zip(lines, keyed[doc_id])
                           if key in candidates[doc_id] and key not in template]
    return content


def _is_notice(key: str) -> bool:
    """True when a normalized sentence or quoted passage reads as a legal notice."""
    return _NOTICE.search(key) is not None and _REPORTED.search(key) is None


def _quote_keys(lines: list, min_chars: int, keep: frozenset | set = frozenset()) -> set:
    keys = set()
    for line in lines:
        for found in _QUOTED.finditer(line):
            key = _norm(found.group(1))
            if len(key) >= min_chars and (key in keep or not _is_notice(key)):
                keys.add(_digest(key))
    return keys


def _figure_keys(lines: list, min_chars: int, keep: frozenset | set = frozenset()) -> set:
    keys = set()
    for line in lines:
        for sentence in _SENTENCE_BREAK.split(line):
            if len(sentence) < min_chars or not any(c.isdigit() for c in sentence):
                continue
            key = _norm(sentence)
            if (len(key) >= min_chars and facts.numbers(sentence)
                    and (key in keep or not _is_notice(key))):
                keys.add(_digest(key))
    return keys


def _shared_key_links(signal: str, keys_of: dict) -> list:
    # Documents sharing a key are linked in doc_id order (a chain is enough for single link).
    holders: dict = {}
    for doc_id in sorted(keys_of):
        for key in keys_of[doc_id]:
            holders.setdefault(key, []).append(doc_id)
    links = set()
    for members in holders.values():
        for a, b in zip(members, members[1:]):
            links.add((signal, a, b))
    return sorted(links)


def _ngram_links(content: dict, k: int, threshold: float) -> list:
    # Pairs whose word-run shingle sets have a Jaccard similarity of at least threshold. Documents with
    # identical sets are grouped first, and shared shingles are counted through an inverted index, so the
    # work grows with the shingles documents share, not with every pair of documents.
    groups: dict = {}
    for doc_id in sorted(content):
        lines = content[doc_id]
        if not lines:
            continue
        found = quotes.shingles("\n".join(lines), k)
        if len(found) < 2:
            continue
        groups.setdefault(found, []).append(doc_id)
    links = set()
    reps = []
    for found, members in groups.items():
        for a, b in zip(members, members[1:]):
            links.add(("ngram", a, b))
        reps.append((members[0], found))
    reps.sort()
    postings: dict = {}
    for index, (_doc_id, found) in enumerate(reps):
        for shingle in found:
            postings.setdefault(shingle, []).append(index)
    shared: dict = {}
    for holders in postings.values():
        if len(holders) < 2:
            continue
        for i, a in enumerate(holders):
            for b in holders[i + 1:]:
                pair = (a, b)
                shared[pair] = shared.get(pair, 0) + 1
    for (a, b), common in shared.items():
        size_a, size_b = len(reps[a][1]), len(reps[b][1])
        if common / (size_a + size_b - common) >= threshold:
            links.add(("ngram", reps[a][0], reps[b][0]))
    return sorted(links)


def text_links(content: dict, *, ngram_k: int, ngram_similarity: float, quote_min_chars: int,
               keep: frozenset | set = frozenset()) -> list:
    """(signal, doc_a, doc_b) links from content lines (after boilerplate removal): shared quoted passages,
    shared sentences holding a figure, and shingle similarity at or above the threshold. A legal notice is no
    shared passage or sentence, unless keep holds it (claim_sentences)."""
    quotes_of = {doc_id: _quote_keys(lines, quote_min_chars, keep) for doc_id, lines in content.items()}
    figures_of = {doc_id: _figure_keys(lines, quote_min_chars, keep) for doc_id, lines in content.items()}
    return (_shared_key_links("shared-quote", quotes_of) + _shared_key_links("shared-figure", figures_of)
            + _ngram_links(content, ngram_k, ngram_similarity))


def cluster(doc_ids, links: list) -> list:
    """Groups of documents (single link over the links): [{doc_ids, signals}], in the order of their lowest doc_id."""
    parent = {doc_id: doc_id for doc_id in doc_ids}

    def root(doc_id: str) -> str:
        while parent[doc_id] != doc_id:
            parent[doc_id] = parent[parent[doc_id]]
            doc_id = parent[doc_id]
        return doc_id

    for _signal, a, b in links:
        ra, rb = root(a), root(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    groups: dict = {}
    for doc_id in sorted(parent):
        groups.setdefault(root(doc_id), {"doc_ids": [], "signals": set()})["doc_ids"].append(doc_id)
    for signal, a, _b in links:
        groups[root(a)]["signals"].add(signal)
    return [{"doc_ids": group["doc_ids"], "signals": sorted(group["signals"])} for group in groups.values()]
