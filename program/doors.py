"""Which short pages are doors that a site puts before programs, though they come with status 200 and no mark in their code.

fetch_page.py knows the challenges that carry such a mark. Here only the words are left, so they count only when the
whole page is short and they are its title or open one of its first lines: a text about CAPTCHAs, or a short note, is no door.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

MOST_CHARS, FIRST_LINES, BARE_CHARS = 1_200, 4, 200
# A door that explains itself at length, known by its whole title.
_LONG_DOOR, LONG_CHARS = re.compile(r"\W*making sure you(?:'re| are) not a bot\W*"), 2_000

_YOU = r"you(?:'re| are) (?:a |an |not a |not an )?(?:human|person|robot|bot)\b"
# What a line of a door begins with.
_BEGINS = re.compile(r"\W*(?:(?:sorry|please|to continue|before you continue|lo sentimos|por favor)\W+)*(?:" + "|".join((
    r"click the button below to continue shopping", r"robot or human", r"(?:activate|press|tap|click) (?:and|&) hold\b",
    r"(?:verify|confirm|prove|show us|verifying|checking if)(?: that)? " + _YOU,
    r"we (?:need|want|have) to (?:make sure|verify|confirm|check)(?: that)? " + _YOU,
    r"checking (?:your browser|if the site connection)", r"pardon our interruption", r"you(?:'ve| have) been blocked",
    r"your (?:access|request|ip(?: address)?)\b[^.]{0,60} (?:has been|is|was) (?:temporarily )?(?:blocked|denied|restricted)\b",
    r"access to this (?:page|site|website) (?:has been|is|was) (?:blocked|denied)", r"you don't have permission to access",
    r"(?:(?:our systems have|we(?:'ve| have)) detected )?unusual (?:traffic|activity) (?:from|on|in) your",
    r"request unsuccessful\W+incapsula", r"due to aggressive automated scraping of",
    r"enable (?:js|javascript) and disable any ad", r"enter the characters you see",
    r"(?:confirma|verifica|demuestra|comprueba|confirmá|verificá|demostrá|comprobá) que (?:no )?(?:eres|sos|es) (?:un |una )?(?:humano|persona|robot)\b",
    r"(?:has|ha) sido bloquead[oa]\b", r"(?:confirme|verifique|prove) que (?:você )?(?:não )?é (?:um )?(?:humano|robô)\b",
    r"você foi bloquead[oa]\b", r"(?:vérifiez|confirmez|prouvez) que vous (?:êtes (?:un )?humain|n'êtes pas un robot)",
    r"vous avez été bloqué", r"bestätigen sie,? dass sie (?:ein mensch|kein roboter)", r"sie wurden (?:blockiert|gesperrt)")) + ")")
# What must be a whole line, or the title before the name of the site.
_WHOLE = re.compile(r"\W*(?:access denied|just a moment|are you (?:a robot|human)|(?:human|bot) verification|robot check|attention required|"
                    r"acceso denegado|acesso negado|accès refusé|zugriff verweigert)\W*")
_PATH = re.compile(r"/(?:blocked|captcha|robot-?check|bot-?check|human-verification)(?:[./]|$)", re.I)


def is_door(title: object, lines: list, chars: int, asked: str, final: str) -> bool:
    """title, the lines of the text, its length, the address that was asked for and the one where it ended."""
    said = [" ".join(str(text or "").replace("\u2019", "'").casefold().split()) for text in [title, *lines[:FIRST_LINES]]]
    if chars <= LONG_CHARS and _LONG_DOOR.fullmatch(said[0]):
        return True
    if chars > MOST_CHARS:
        return False
    try:
        ended, sent = urlsplit(final), urlsplit(asked)
    except ValueError:
        return False
    if _PATH.search(ended.path) and not _PATH.search(sent.path):
        return True
    name = re.split(r" [|\u2013\u2014-] ", said[0])[0]
    if any(_BEGINS.match(text) for text in said) or any(_WHOLE.fullmatch(text) for text in [name, *said]):
        return True
    return chars <= BARE_CHARS and bool(ended.hostname) and said[0] == ended.hostname      # a page with no name and nothing in it
