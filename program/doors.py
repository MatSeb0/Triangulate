"""Which short pages are doors that a site puts before programs, though they come with status 200: checks and refusals.

fetch_page.py knows the challenges that carry a mark of their own in what they show. Here they are known by their words, which count only when
the whole page is short and they are its title or open one of its first lines (a text about CAPTCHAs, or a short note, is no door); or by the
code of the product that checks, when the page shows next to nothing.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

MOST_CHARS, FIRST_LINES, BARE_CHARS = 1_200, 4, 200
# A door that explains itself at length, known by its whole title or by the address to which the way led.
_LONG_DOOR, LONG_CHARS = re.compile(r"\W*making sure you(?:'re| are) not a bot\W*"), 2_000

# The whole title of some doors. As a line, or beside the name of a site, those words may be of any page.
_TITLE = re.compile(r"\W*(?:request rejected|client challenge|vercel security checkpoint|crowdsec captcha)\W*")
# What only the page of a check has in its code; and what is in every page of a site with that product, so it tells a door only in one that has
# no title and shows nothing.
_CODE = re.compile(rb"<(?:script|iframe|meta)\b[^>]{0,2000}/(?:_sec/cp_challenge|\.well-known/sgcaptcha)/|\bsucuri_cloudproxy_js\s*="
                   rb"|\bgokuProps\s*=|\bAwsWafIntegration\.checkForceRefresh\b|/_sec/verify\?provider=interstitial|\bTEOJsChallengeSdk\b", re.I)
_EVERYWHERE = b"/_Incapsula_Resource?"

_YOU = r"you(?:'re| are) (?:a |an |not a |not an )?(?:human|person|robot|bot)\b"
# What a line of a door begins with.
_BEGINS = re.compile(r"\W*(?:(?:sorry|please|to continue|before you continue|lo sentimos|por favor)\W+)*(?:" + "|".join((
    r"click the button below to continue shopping", r"robot or human", r"(?:activate|press|tap|click) (?:and|&) hold\b",
    r"(?:verify|confirm|prove|show us|verifying|checking if)(?: that)? " + _YOU,
    r"we (?:need|want|have) to (?:make sure|verify|confirm|check)(?: that)? " + _YOU,
    r"checking (?:your browser|if the site connection)", r"we're verifying your browser", r"to ensure we keep this website safe",
    r"(?:this )?security check (?:has been )?powered by crowdsec", r"the requested url was rejected\b.{0,80} support id\b",
    r"(?:451\W+)?unavailable (?:due to|for) legal reasons", r"pardon our interruption", r"you(?:'ve| have) been blocked",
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
_PATH = re.compile(r"/(?:blocked|(?:show)?captcha|robot-?check|bot-?check)(?:[./]|$)", re.I)
_LONG_PATH = re.compile(r"/(?:verify[-_]?(?:you[-_]?are[-_]?)?human|human[-_]?(?:check|verify|verification))(?:[./]|$)", re.I)


_LEGAL = re.compile(r"\W*(?:(?:error )?451\W+)?(?:unavailable|not available|blocked) (?:due to|for) legal reasons")


_LAWS = re.compile(r"\b451\b.{0,20}legal reasons|(?:due to|for) legal reasons|\bgdpr\b|general data protection regulation|"
                   r"(?:not available|unavailable|cannot (?:be )?access(?:ed)?|access\w* .{0,60}cannot be granted).{0,80}(?:european (?:union|economic area)|your (?:country|region))")


def says_legal(text: str) -> bool:
    """True for a short text, in small letters, that gives the law or the country of the reader as the reason."""
    return _LAWS.search(text[:2_000]) is not None


def is_legal(title: object, lines: list) -> bool:
    """True for a page that says, in its title or first lines, that the law closes it: to people too."""
    said = [" ".join(str(text or "").casefold().split()) for text in [title, *lines[:FIRST_LINES]]]
    return any(map(_LEGAL.match, said))


def is_door(title: object, lines: list, chars: int, asked: str, final: str, body: bytes = b"") -> bool:
    """title, the lines of the text, its length, the address that was asked for, the one where it ended and the page as it came."""
    said = [" ".join(str(text or "").replace("\u2019", "'").casefold().split()) for text in [title, *lines[:FIRST_LINES]]]
    try:
        ended, sent = urlsplit(final), urlsplit(asked)
    except ValueError:
        return False
    if chars <= LONG_CHARS and (_LONG_DOOR.fullmatch(said[0]) or _LONG_PATH.search(ended.path) and not _LONG_PATH.search(sent.path)):
        return True
    if chars > MOST_CHARS:
        return False
    if _PATH.search(ended.path) and not _PATH.search(sent.path):
        return True
    name = re.split(r" [|\u2013\u2014-] ", said[0])[0]
    if _TITLE.fullmatch(said[0]) or chars <= BARE_CHARS and (_CODE.search(body) or not said[0] and not chars and _EVERYWHERE in body):
        return True
    if any(_BEGINS.match(text) for text in said) or any(_WHOLE.fullmatch(text) for text in [name, *said]):
        return True
    return chars <= BARE_CHARS and bool(ended.hostname) and said[0] == ended.hostname      # a page with no name and nothing in it
