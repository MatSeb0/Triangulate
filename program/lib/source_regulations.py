"""Regulations.gov: what companies, associations and people answered to the agencies of the United States about a rule, in its public comments. The
rules themselves are in the source of the Federal Register. The site refuses programs, and so do its files; its interface, made for them, gives the
text of a comment, which is kept as the extract of its page. Of what came in an attached file it gives only passages. A search is one request, and one
more for each comment. Only the name of an organization is told: that of a person is taken out, with the addresses and telephones,
wherever a rule can tell it."""

from __future__ import annotations

import html
import re

import apis
import connect

KEY = ("header", "X-Api-Key")
KEY_ENV = "DATA_GOV_API_KEY"
PAGE = "https://www.regulations.gov/comment/"
# Comments whose whole text is asked for in one search.
OPENED = 8
WORDS = 4
# Letters of a text that tell that two comments are the same: campaigns send one by the thousand.
SAME = 80
# Words that say that a comment is wanted, and the country, which all of them are of.
_ASKING = re.compile(r"\bU\.S\.(?:A\.)?|\bUSA?\b|(?i:\b(?:United States(?: of America)?|public|comments?|proposed|rule|rules|rulemaking|docket|"
                     r"compan(?:y|ies)|industry)\b)")
_ID = re.compile(r"([A-Z][A-Za-z0-9_-]{2,60})-[0-9]{4,7}\Z")
_SIGNED = re.compile(r"^Comment (?:submitted by|from|of|by)\s+(.+)", re.IGNORECASE)
# Words of the name of an organization, for the agencies that do not say which signers are one.
_ORGANIZATION = re.compile(r"\b(?:inc|llc|llp|ltd|corp(?:oration)?|company|co|gmbh|association|society|council|institute|foundation|federation|coalition|"
                           r"alliance|union|university|college|center|centre|department|group|health|network|committee|chamber|board|trust|agency|partners|industries|services|state of|city of)\b",
                           re.IGNORECASE)
_NO_ORGANIZATION = re.compile(r"(?:n/?a|none|self|individual|private|citizen|myself|mr|mrs|ms)\b", re.IGNORECASE)
_CLOSING = re.compile(r"(?:^|\n)\s*(?:sincerely|(?:best |kind |warm )?regards|respectfully(?: submitted| yours)?|yours truly)\b.{0,300}\Z",
                      re.IGNORECASE | re.DOTALL)
_NAMED = re.compile(r"(\b(?:[Mm]y name is|I am|I'm) )(?=[A-Z][\w.'-]* [A-Z])[A-Z][\w.'-]*(?: [A-Z][\w.'-]*){0,3}")
# Addresses of mail, streets and telephones.
_CONTACT = re.compile(r"\S+@\S+"
                      r"|\b(?i:P\.? ?O\.? box) [0-9]+"
                      r"|\b[0-9]{1,6} (?:[A-Z][\w.]* ){1,4}(?:Street|St|Road|Rd|Avenue|Ave|Drive|Dr|Lane|Ln|Boulevard|Blvd|Court|Ct|Way)\b"
                      r"|(?<![\w-])(?:\+?1[ .-]?)?\(?[0-9]{3}\)?[ .-]?[0-9]{3}[ .-]?[0-9]{4}(?![\w-])")
# The last short lines, of words with a capital.
_SIGNATURE = re.compile(r"(?:\n[-\u2013\u2014 ]*(?:[A-Z0-9][\w'.-]*,?(?: |(?=\n|\Z))){1,6}){1,4}\Z")
_LIKE_A_PERSON = re.compile(r"(?:[A-Z][\w.'-]*,? ){1,3}[A-Z][\w.'-]*\Z")


def search(ask, query: str, n: int):
    if not ask.client.env.has_env(KEY_ENV):
        raise connect.Stop(apis._result("no-key"))
    words = connect.subject(_ASKING.sub(" ", query))[:WORDS]
    # The service finds the forms of a word; here a plural is compared as its singular.
    asked = [word[:-1] if len(word) > 4 and word.endswith("s") else word for word in map(str.casefold, words)]
    if not asked:
        return
    answer = ask("comments", {"filter[searchTerm]": " ".join(words), "page[size]": 50})
    seen: set = set()
    for row in connect.rows(answer, "data"):
        shown = _shown(row, asked)
        if shown is None or shown[1][:SAME] in seen or len(seen) >= min(n, OPENED):
            continue
        seen.add(shown[1][:SAME])
        try:
            yield _comment(ask("comment", tail=shown[0])["data"]["attributes"], *shown, asked)
        except (AttributeError, KeyError, TypeError):
            continue
        except connect.Stop as stop:
            if stop.result.outcome != "not-found":
                raise


def _on_subject(asked: list, text: str) -> bool:
    """The first two words, which name the subject, and one more: the service finds what holds any of the words."""
    return connect.shared(asked[:2], text) == len(asked[:2]) and connect.shared(asked, text) >= min(3, len(asked))


def _shown(row: dict, asked: list) -> tuple | None:
    """The ID of a comment and the passages that the service found in it; None for one that is not on the subject."""
    name, facts = row.get("id"), row.get("attributes")
    if not (isinstance(name, str) and _ID.match(name) and isinstance(facts, dict)) or facts.get("withdrawn"):
        return None
    passages = _text(facts.get("highlightedContent"))
    return (name, passages) if _on_subject(asked, passages) else None


def _comment(facts: dict, name: str, passages: str, asked: list) -> dict:
    who, person = _who(facts)
    text = _text(facts.get("comment"))
    # What says little more than that a file is attached is not the whole comment: the passages are of the file.
    parts = [text] if _on_subject(asked, text) else [text, passages]
    told = "\n".join(_CONTACT.sub("[contact]", part if who else _unnamed(part, person)) for part in parts)
    said = ["public comment to %s" % facts.get("agencyId"), _kind(facts) or ("signed by an organization" if who else "one opinion"),
            "with passages of its attached file" if len(parts) > 1 else ""]
    return connect.item(url=PAGE + name, day=facts.get("postedDate"), extract=told,
                        title="Comment %s on %s" % ("of " + who if who else "that names no organization", _ID.match(name).group(1)),
                        description=", ".join(filter(None, said)) + ". " + connect.passage(told, asked))


def _unnamed(text: str, person: list) -> str:
    """A text without the name of the person who signs it."""
    text = _NAMED.sub(r"\1[name]", _SIGNATURE.sub("", _CLOSING.sub("", text)))
    if person:
        text = re.sub(r"\b%s\b" % r"\W+(?:\w+\W+)?".join(map(re.escape, person)), "[name]", text, flags=re.IGNORECASE)
        for part in {part[:1].upper() + part[1:] for one in person for part in re.findall(r"\w{2,}", one)}:       # and each part of it alone
            text = re.sub(r"\b%s\b" % re.escape(part), "[name]", text)
    return text


def _who(facts: dict) -> tuple:
    """The organization that signs, or None, and the first and last name of a person who does, which are only taken out."""
    signed = _SIGNED.match(facts.get("title") or "")
    signed, given = signed.group(1).strip() if signed else "", facts.get("organization")
    person = [facts.get("firstName"), facts.get("lastName")]
    if (isinstance(given, str) and given.strip() and not _NO_ORGANIZATION.match(given.strip())
            and not (isinstance(person[1], str) and person[1].casefold() in given.casefold())
            and ("organization" in (facts.get("subtype") or "").casefold() or _ORGANIZATION.search(given) or not _LIKE_A_PERSON.match(given.strip()))):
        return given.strip(), []
    if signed and ("organization" in (facts.get("subtype") or "").casefold() or not any(person) and _ORGANIZATION.search(signed)):
        return signed, []
    if not all(isinstance(part, str) and part.strip() for part in person):
        parts = (signed or (given if isinstance(given, str) and _LIKE_A_PERSON.match(given.strip()) else "")).replace(",", " ").split()
        person = [parts[0], parts[-1]] if len(parts) > 1 else []
    return None, person


def _kind(facts: dict) -> str:
    """What some agencies say of who signs, as Device Industry, without its code."""
    kind = facts.get("category")
    return "from: " + kind.split(" - ")[0] if isinstance(kind, str) and kind.strip() else ""


def _text(value: object) -> str:
    """A text of the service without its marks, in lines."""
    text = re.sub(r"<br\s*/?>|</p>|&hellip;", "\n", value) if isinstance(value, str) else ""
    text = html.unescape(re.sub(r"<[^>]{0,200}>", "", text)).replace("\u00a0", " ")
    return "\n".join(filter(None, (line.strip() for line in text.splitlines())))
